"""Единая точка создания материала: MinIO + БД + Celery.

Используется и пользовательской загрузкой (`routers/materials.py`),
и внутренним ингестом найденных парсером файлов (`routers/ingest.py`),
чтобы не дублировать логику OCR/RAG-пайплайна.
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .. import storage
from ..models import Material, MaterialFile


@dataclass(slots=True)
class SaveResult:
    material_id: int
    files_saved: int
    files_skipped: int


def compute_hashes(data: bytes) -> tuple[str, str]:
    """Возвращает (sha256, md5). SHA-256 — основной стандарт, MD5 — совместимость."""
    return hashlib.sha256(data).hexdigest(), hashlib.md5(data).hexdigest()


async def find_duplicate_file(db: AsyncSession, *hashes: str | None) -> MaterialFile | None:
    """Ищет уже загруженный файл по любому из хэшей (sha256 или legacy md5)."""
    candidates = [h for h in hashes if h]
    if not candidates:
        return None
    stmt = select(MaterialFile).where(MaterialFile.file_hash.in_(candidates)).limit(1)
    return (await db.execute(stmt)).scalar_one_or_none()


async def create_material_record(
    db: AsyncSession,
    *,
    title: str,
    description: str = "",
    discipline: str = "",
    institute: str = "",
    course: int | None = None,
    semester: int | None = None,
    teacher: str = "",
    type_: str = "other",
    tags: list[str] | None = None,
    uploader_hash: str | None = None,
    files: list[tuple[str, bytes, str]] | None = None,
) -> SaveResult:
    """Создаёт материал и складывает файлы в MinIO, ставя PDF в Celery.

    `files` — список троек (filename, data, content_type).
    Дубликаты по sha256/md5 пропускаются (файл не дублируется в хранилище).
    """
    material = Material(
        title=title,
        description=description,
        discipline=discipline,
        institute=institute,
        course=course,
        semester=semester,
        teacher=teacher,
        type=type_,
        tags=tags or [],
        uploader_hash=uploader_hash,
        status="processing",
    )
    db.add(material)
    await db.flush()

    saved = 0
    skipped = 0
    for filename, data, content_type in files or []:
        sha256, md5 = compute_hashes(data)
        existing = await find_duplicate_file(db, sha256, md5)
        if existing:
            print(f"[materials_service] файл {filename} уже есть в базе (дубликат), пропуск")
            skipped += 1
            continue

        key = f"{uuid.uuid4().hex}/{filename}"
        storage.upload(key, data, content_type or "application/octet-stream")
        db.add(
            MaterialFile(
                material_id=material.id,
                filename=filename,
                storage_key=key,
                size=len(data),
                file_hash=sha256,
                mime_type=content_type or "application/octet-stream",
            )
        )
        saved += 1

        if content_type == "application/pdf" or filename.lower().endswith(".pdf"):
            from ..worker import process_pdf_file

            process_pdf_file.delay(material.id, key)

    await db.execute(
        text(
            "UPDATE materials SET search_tsv = to_tsvector('russian', "
            "coalesce(title,'') || ' ' || coalesce(description,'') || ' ' || coalesce(discipline,'')) "
            "WHERE id = :id"
        ),
        {"id": material.id},
    )

    await db.commit()
    return SaveResult(material_id=material.id, files_saved=saved, files_skipped=skipped)

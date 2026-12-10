"""Внутренний эндпоинт приёма файлов от сервиса `scraper`.

Не публикуется наружу: доступен только из docker-сети и защищён X-Ingest-Token.
Переиспользует единый пайплайн MinIO + БД + Celery (OCR/RAG).
"""
from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..deps import require_ingest_token
from ..services.materials_service import compute_hashes, create_material_record, find_duplicate_file

router = APIRouter(prefix="/internal", tags=["internal"])


@router.post("/ingest/material", dependencies=[Depends(require_ingest_token)])
async def ingest_material(
    title: str = Form(...),
    description: str = Form(""),
    discipline: str = Form(""),
    institute: str = Form(""),
    course: int | None = Form(None),
    teacher: str = Form(""),
    type: str = Form("other"),
    source_url: str = Form(""),
    file_sha256: str | None = Form(None),
    institute_id: int | None = Form(None),
    subject_id: int | None = Form(None),
    teacher_id: int | None = Form(None),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """Принимает найденный парсером файл и запускает стандартную обработку.

    Возвращает `duplicate=true` + `material_id`, если файл уже есть в библиотеке.
    """
    data = await file.read()
    sha256, md5 = compute_hashes(data)

    if file_sha256 and file_sha256 != sha256:
        print(f"[ingest] sha256 от scraper не совпал с фактическим для {file.filename}")

    existing = await find_duplicate_file(db, sha256, md5)
    if existing:
        return {
            "material_id": existing.material_id,
            "duplicate": True,
            "files_saved": 0,
        }

    tag_list = ["scraper"]
    if source_url:
        tag_list.append("auto-collected")

    saved = await create_material_record(
        db,
        title=title,
        description=description,
        discipline=discipline,
        institute=institute,
        course=course,
        teacher=teacher,
        type_=type,
        tags=tag_list,
        uploader_hash=None,
        files=[(file.filename or "file.bin", data, file.content_type or "application/octet-stream")],
        institute_id=institute_id,
        subject_id=subject_id,
        teacher_id=teacher_id,
    )

    return {
        "material_id": saved.material_id,
        "duplicate": False,
        "files_saved": saved.files_saved,
        "sha256": sha256,
        "source_url": source_url,
    }

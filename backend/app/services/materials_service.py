"""Единая точка создания материала: MinIO + БД + Celery.

Используется и пользовательской загрузкой (`routers/materials.py`),
и внутренним ингестом найденных парсером файлов (`routers/ingest.py`),
чтобы не дублировать логику OCR/RAG-пайплайна.

Дополнительно здесь живёт `resolve_material_links`: лёгкая привязка материала
к дереву «Институт → Предмет → Преподаватель» по явным ID или по текстовым полям
(справочники кэшируются в процессе, N+1 нет).
"""
from __future__ import annotations

import asyncio
import hashlib
import re
import time
import uuid
from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .. import storage
from ..models import Material, MaterialFile
from .teacher_context import nickname_forms, surname_stems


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


# --- Привязка материала к дереву знаний -------------------------------------

@dataclass(slots=True)
class ResolvedLinks:
    """Итог резолва: ID для FK + канонические тексты для старых колонок."""

    institute_id: int | None = None
    subject_id: int | None = None
    teacher_id: int | None = None
    institute: str = ""
    discipline: str = ""
    teacher: str = ""


@dataclass(slots=True)
class _DirectoryCache:
    """Снапшот справочников для O(1)-матчинга (12 институтов, ~24 предмета, преподаватели)."""

    institutes_by_number: dict[int, int]
    institutes_by_name: dict[str, int | None]
    institute_names: dict[int, str]
    subjects_by_key: dict[str, int | None]
    subject_names: dict[int, str]
    teachers_by_key: dict[str, int | None]
    teacher_names: dict[int, str]


_CACHE: _DirectoryCache | None = None
_CACHE_LOCK = asyncio.Lock()
_CACHE_BUILT_AT = 0.0
_CACHE_TTL = 60.0

_PK_TABLES = frozenset({"institutes", "subjects", "teachers"})
_INSTITUTE_NUMBER_RE = re.compile(r"(\d{1,2})")


def parse_institute_number(value: str | None) -> int | None:
    """«Институт №8» / «И8» / «8» → 8. Некорректные номера → None."""
    if not value:
        return None
    match = _INSTITUTE_NUMBER_RE.search(str(value))
    if not match:
        return None
    number = int(match.group(1))
    return number if 1 <= number <= 12 else None


def normalize_lookup_key(value: str | None) -> str:
    """Ключ сравнения справочников: нижний регистр, ё→е, единичные пробелы."""
    text_value = str(value or "").strip().lower().replace("ё", "е")
    text_value = re.sub(r"[^а-яa-z0-9\- ]", " ", text_value)
    return re.sub(r"\s+", " ", text_value).strip()


def _register(mapping: dict[str, int | None], key: str, value: int) -> None:
    """Регистрирует ключ; при коллизии разных записей помечает ключ неоднозначным."""
    if not key:
        return
    if key not in mapping:
        mapping[key] = value
    elif mapping[key] != value:
        mapping[key] = None


async def _load_directory_cache(db: AsyncSession) -> _DirectoryCache:
    """Три запроса по справочникам — один раз на TTL, без запросов в цикле."""
    institutes = (
        await db.execute(text("SELECT id, number, name, short_name FROM institutes"))
    ).all()
    subjects = (
        await db.execute(text("SELECT id, canonical_name, aliases FROM subjects"))
    ).all()
    teachers = (
        await db.execute(
            text("SELECT id, full_name, surname, normalized_name, aliases FROM teachers")
        )
    ).all()

    institutes_by_name: dict[str, int | None] = {}
    institute_names: dict[int, str] = {}
    for row in institutes:
        institute_names[row.id] = row.name
        _register(institutes_by_name, normalize_lookup_key(row.name), row.id)
        if row.short_name:
            _register(institutes_by_name, normalize_lookup_key(row.short_name), row.id)

    subjects_by_key: dict[str, int | None] = {}
    subject_names: dict[int, str] = {}
    for row in subjects:
        subject_names[row.id] = row.canonical_name
        _register(subjects_by_key, normalize_lookup_key(row.canonical_name), row.id)
        for alias in row.aliases or []:
            _register(subjects_by_key, normalize_lookup_key(alias), row.id)

    teachers_by_key: dict[str, int | None] = {}
    teacher_names: dict[int, str] = {}
    for row in teachers:
        teacher_names[row.id] = row.full_name
        _register(teachers_by_key, normalize_lookup_key(row.full_name), row.id)
        _register(teachers_by_key, normalize_lookup_key(row.normalized_name), row.id)
        _register(teachers_by_key, normalize_lookup_key(row.surname), row.id)
        for alias in row.aliases or []:
            # Прозвища — со всеми падежными формами (как в индексе /search/ai).
            for form in nickname_forms(str(alias)):
                _register(teachers_by_key, form, row.id)
            _register(teachers_by_key, normalize_lookup_key(alias), row.id)

    return _DirectoryCache(
        institutes_by_number={row.number: row.id for row in institutes},
        institutes_by_name=institutes_by_name,
        institute_names=institute_names,
        subjects_by_key=subjects_by_key,
        subject_names=subject_names,
        teachers_by_key=teachers_by_key,
        teacher_names=teacher_names,
    )


async def _get_directory_cache(db: AsyncSession) -> _DirectoryCache:
    """TTL-кэш под `asyncio.Lock` + атомарная подмена ссылки (без `.clear()`)."""
    global _CACHE, _CACHE_BUILT_AT

    cache = _CACHE
    if cache is not None and (time.monotonic() - _CACHE_BUILT_AT) < _CACHE_TTL:
        return cache

    async with _CACHE_LOCK:
        cache = _CACHE
        if cache is not None and (time.monotonic() - _CACHE_BUILT_AT) < _CACHE_TTL:
            return cache
        cache = await _load_directory_cache(db)
        _CACHE = cache
        _CACHE_BUILT_AT = time.monotonic()
        return cache


async def _primary_key_exists(db: AsyncSession, table: str, pk: int) -> bool:
    """Проверка существования id, которого ещё нет в кэше (свежая запись)."""
    if table not in _PK_TABLES:  # защита от подстановки имени таблицы
        return False
    row = (await db.execute(text(f"SELECT 1 FROM {table} WHERE id = :pk"), {"pk": pk})).first()
    return row is not None


def _match_teacher(cache: _DirectoryCache, value: str) -> int | None:
    """Однозначный матч преподавателя по ФИО/фамилии/прозвищу (иначе None)."""
    key = normalize_lookup_key(value)
    if not key:
        return None
    candidate = cache.teachers_by_key.get(key)
    if candidate:
        return candidate
    first = key.split(" ", 1)[0]
    candidate = cache.teachers_by_key.get(first)
    if candidate:
        return candidate
    for stem in surname_stems(first):
        candidate = cache.teachers_by_key.get(stem)
        if candidate:
            return candidate
    return None


async def resolve_material_links(
    db: AsyncSession,
    *,
    institute_id: int | None = None,
    subject_id: int | None = None,
    teacher_id: int | None = None,
    institute: str = "",
    discipline: str = "",
    teacher: str = "",
) -> ResolvedLinks:
    """Привязывает материал к дереву знаний: ID → текст и текст → ID.

    Никогда не бросает исключений: если сущность не найдена или матч
    неоднозначный (однофамильцы), соответствующее поле остаётся `None`.
    """
    cache = await _get_directory_cache(db)
    links = ResolvedLinks(
        institute=institute or "", discipline=discipline or "", teacher=teacher or ""
    )

    # --- институт ---
    inst_id = institute_id
    if inst_id is not None and inst_id not in cache.institute_names:
        inst_id = inst_id if await _primary_key_exists(db, "institutes", inst_id) else None
    if inst_id is None and links.institute.strip():
        number = parse_institute_number(links.institute)
        if number is not None:
            inst_id = cache.institutes_by_number.get(number)
        if inst_id is None:
            inst_id = cache.institutes_by_name.get(normalize_lookup_key(links.institute))
    links.institute_id = inst_id
    if inst_id is not None and not links.institute.strip():
        links.institute = cache.institute_names.get(inst_id, "")

    # --- предмет ---
    subj_id = subject_id
    if subj_id is not None and subj_id not in cache.subject_names:
        subj_id = subj_id if await _primary_key_exists(db, "subjects", subj_id) else None
    if subj_id is None and links.discipline.strip():
        subj_id = cache.subjects_by_key.get(normalize_lookup_key(links.discipline))
    links.subject_id = subj_id
    if subj_id is not None and not links.discipline.strip():
        links.discipline = cache.subject_names.get(subj_id, "")

    # --- преподаватель ---
    tch_id = teacher_id
    if tch_id is not None and tch_id not in cache.teacher_names:
        tch_id = tch_id if await _primary_key_exists(db, "teachers", tch_id) else None
    if tch_id is None and links.teacher.strip():
        tch_id = _match_teacher(cache, links.teacher)
    links.teacher_id = tch_id
    if tch_id is not None and not links.teacher.strip():
        links.teacher = cache.teacher_names.get(tch_id, "")

    return links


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
    institute_id: int | None = None,
    subject_id: int | None = None,
    teacher_id: int | None = None,
) -> SaveResult:
    """Создаёт материал и складывает файлы в MinIO, ставя PDF в Celery.

    `files` — список троек (filename, data, content_type).
    Дубликаты по sha256/md5 пропускаются (файл не дублируется в хранилище).
    Привязка к дереву знаний (`institute_id/subject_id/teacher_id` и текстовые
    поля) резолвится в `resolve_material_links`: можно передать только ID или
    только текст — второе подтянется, если найдено однозначно.
    """
    links = await resolve_material_links(
        db,
        institute_id=institute_id,
        subject_id=subject_id,
        teacher_id=teacher_id,
        institute=institute,
        discipline=discipline,
        teacher=teacher,
    )

    material = Material(
        title=title,
        description=description,
        discipline=links.discipline,
        institute=links.institute,
        course=course,
        semester=semester,
        teacher=links.teacher,
        type=type_,
        tags=tags or [],
        uploader_hash=uploader_hash,
        status="processing",
        institute_id=links.institute_id,
        subject_id=links.subject_id,
        teacher_id=links.teacher_id,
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

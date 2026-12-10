"""Слой доступа к БД для scraper.

Правило проекта: каждая функция открывает короткую сессию и закрывает её.
Сетевой I/O (HTTP, GigaChat) выполняется СТРОГО вне этих сессий.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from .db import session
from .models import (
    crawl_runs,
    crawled_pages,
    knowledge_articles,
    material_files,
    scraped_items_queue,
    teacher_reviews,
    teachers,
    web_sources,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- Источники и запуски ---

def due_sources(limit: int = 5) -> list[dict[str, Any]]:
    stmt = text(
        """
        SELECT id, name, base_url, source_type, adapter_name, crawl_interval_hours,
               max_pages, allowed_domains, config_json, run_requested_at
        FROM web_sources
        WHERE is_active
          AND (run_requested_at IS NOT NULL
               OR last_crawled_at IS NULL
               OR last_crawled_at + (crawl_interval_hours * interval '1 hour') < now())
        ORDER BY (run_requested_at IS NOT NULL) DESC, last_crawled_at NULLS FIRST
        LIMIT :lim
        """
    )
    with session() as db:
        rows = db.execute(stmt, {"lim": limit}).mappings().all()
    return [dict(row) for row in rows]


def get_source(source_id: int) -> dict[str, Any] | None:
    with session() as db:
        row = (
            db.execute(select(web_sources).where(web_sources.c.id == source_id))
            .mappings()
            .first()
        )
    return dict(row) if row else None


def list_sources() -> list[dict[str, Any]]:
    with session() as db:
        rows = db.execute(select(web_sources).order_by(web_sources.c.name)).mappings().all()
    return [dict(row) for row in rows]


def upsert_source(payload: dict[str, Any]) -> int:
    """Идемпотентный сид источника по name (обновляет конфиг, не плодит дубли)."""
    payload = dict(payload)
    payload.setdefault("created_at", _now())
    payload["updated_at"] = _now()
    stmt = pg_insert(web_sources).values(**payload)
    update_cols = {k: stmt.excluded[k] for k in payload if k not in ("name", "created_at")}
    stmt = stmt.on_conflict_do_update(index_elements=["name"], set_=update_cols)
    with session() as db:
        row = db.execute(stmt.returning(web_sources.c.id)).first()
    return int(row[0]) if row else 0


def create_run(source_id: int, trigger: str = "schedule") -> int:
    stmt = (
        pg_insert(crawl_runs)
        .values(source_id=source_id, trigger=trigger, started_at=_now(), status="running")
        .returning(crawl_runs.c.id)
    )
    with session() as db:
        row = db.execute(stmt).first()
    return int(row[0])


def finish_run(
    run_id: int,
    *,
    status: str,
    pages_scanned: int = 0,
    pages_changed: int = 0,
    items_created: int = 0,
    items_skipped: int = 0,
    error_summary: str | None = None,
) -> None:
    with session() as db:
        db.execute(
            crawl_runs.update()
            .where(crawl_runs.c.id == run_id)
            .values(
                status=status,
                finished_at=_now(),
                pages_scanned=pages_scanned,
                pages_changed=pages_changed,
                items_created=items_created,
                items_skipped=items_skipped,
                error_summary=error_summary,
            )
        )


def update_source_state(
    source_id: int,
    *,
    status: str,
    error: str | None = None,
    clear_request: bool = False,
) -> None:
    values: dict[str, Any] = {
        "last_crawled_at": _now(),
        "last_status": status,
        "last_error": (error or "")[:2000] or None,
        "updated_at": _now(),
    }
    if clear_request:
        values["run_requested_at"] = None
    with session() as db:
        db.execute(web_sources.update().where(web_sources.c.id == source_id).values(**values))


# --- Обойдённые страницы ---

def get_page(url: str) -> dict[str, Any] | None:
    with session() as db:
        row = (
            db.execute(select(crawled_pages).where(crawled_pages.c.url == url))
            .mappings()
            .first()
        )
    return dict(row) if row else None


def upsert_page(
    *,
    source_id: int,
    url: str,
    title: str | None,
    content_hash: str | None,
    etag: str | None,
    last_modified: str | None,
    http_status: int | None,
) -> None:
    payload = {
        "source_id": source_id,
        "url": url,
        "title": (title or None) and title[:300],
        "content_hash": content_hash,
        "etag": (etag or None) and etag[:300],
        "last_modified": (last_modified or None) and last_modified[:100],
        "http_status": http_status,
        "last_crawled_at": _now(),
    }
    stmt = pg_insert(crawled_pages).values(**payload)
    stmt = stmt.on_conflict_do_update(
        index_elements=["url"],
        set_={k: stmt.excluded[k] for k in payload if k != "url"},
    )
    with session() as db:
        db.execute(stmt)


# --- Дедупликация файлов и очередь модерации ---

def find_existing_file(sha256: str | None, md5: str | None) -> int | None:
    """Возвращает material_id, если такой файл уже загружен в библиотеку."""
    hashes = [h for h in (sha256, md5) if h]
    if not hashes:
        return None
    with session() as db:
        row = db.execute(
            select(material_files.c.material_id)
            .where(material_files.c.file_hash.in_(hashes))
            .limit(1)
        ).first()
    return int(row[0]) if row else None


def find_queue_by_sha(sha256: str) -> dict[str, Any] | None:
    with session() as db:
        row = (
            db.execute(
                select(scraped_items_queue).where(scraped_items_queue.c.file_sha256 == sha256)
            )
            .mappings()
            .first()
        )
    return dict(row) if row else None


def insert_queue_item(payload: dict[str, Any]) -> int | None:
    """Идемпотентно добавляет элемент в очередь по file_sha256 (частичный unique index)."""
    payload = dict(payload)
    payload.setdefault("created_at", _now())
    payload["updated_at"] = _now()
    stmt = pg_insert(scraped_items_queue).values(**payload)
    if payload.get("file_sha256"):
        # uq_queue_sha — частичный индекс, поэтому повторяем его предикат в index_where.
        stmt = stmt.on_conflict_do_nothing(
            index_elements=["file_sha256"],
            index_where=text("file_sha256 IS NOT NULL"),
        )
    else:
        stmt = stmt.on_conflict_do_nothing()
    with session() as db:
        row = db.execute(stmt.returning(scraped_items_queue.c.id)).first()
    return int(row[0]) if row else None


def approved_items(limit: int = 5) -> list[dict[str, Any]]:
    """Одобренные, но ещё не отправленные в библиотеку элементы."""
    stmt = (
        select(scraped_items_queue)
        .where(
            scraped_items_queue.c.moderation_status == "approved",
            scraped_items_queue.c.material_id.is_(None),
        )
        .order_by(scraped_items_queue.c.id)
        .limit(limit)
    )
    with session() as db:
        rows = db.execute(stmt).mappings().all()
    return [dict(row) for row in rows]


def mark_item_ingested(item_id: int, material_id: int | None, note: str | None = None) -> None:
    with session() as db:
        db.execute(
            scraped_items_queue.update()
            .where(scraped_items_queue.c.id == item_id)
            .values(material_id=material_id, moderation_note=note, updated_at=_now())
        )


# --- Статьи ---

def upsert_article(
    *,
    source_id: int | None,
    url: str,
    title: str,
    category: str,
    content_md: str,
    content_hash: str,
) -> bool:
    """True — статья создана/обновлена, False — контент не изменился."""
    payload = {
        "source_id": source_id,
        "url": url,
        "title": title[:300],
        "category": category[:40],
        "content_md": content_md,
        "content_hash": content_hash,
        "updated_at": _now(),
    }
    stmt = pg_insert(knowledge_articles).values(created_at=_now(), **payload)
    stmt = stmt.on_conflict_do_update(
        index_elements=["url"],
        set_={k: stmt.excluded[k] for k in payload if k != "url"},
        where=knowledge_articles.c.content_hash != stmt.excluded.content_hash,
    ).returning(knowledge_articles.c.id)
    with session() as db:
        row = db.execute(stmt).first()
        if not row:
            return False
        db.execute(
            text(
                "UPDATE knowledge_articles "
                "SET search_tsv = to_tsvector('russian', coalesce(title,'') || ' ' || content_md) "
                "WHERE id = :id"
            ),
            {"id": row[0]},
        )
    return True


# --- Справочники ---

def department_ids_by_code() -> dict[str, int]:
    with session() as db:
        rows = db.execute(text("SELECT code, id FROM departments")).all()
    return {row[0]: row[1] for row in rows}


def institute_ids_by_number() -> dict[int, int]:
    """number (1..12) → id, для явной привязки материалов к институту."""
    with session() as db:
        rows = db.execute(text("SELECT number, id FROM institutes")).all()
    return {int(row[0]): int(row[1]) for row in rows}


def subject_institute_ids() -> dict[str, int]:
    """Каноническое название предмета → institute_id (через кафедру предмета).

    Нужно, когда ИИ определил предмет, но не определил институт: материал всё равно
    попадает в дерево знаний (`materials.institute_id`), а не висит без привязки.
    """
    with session() as db:
        rows = db.execute(
            text(
                "SELECT s.canonical_name, d.institute_id "
                "FROM subjects s JOIN departments d ON d.id = s.department_id "
                "WHERE d.institute_id IS NOT NULL"
            )
        ).all()
    return {str(row[0]): int(row[1]) for row in rows}


def list_subjects() -> list[dict[str, Any]]:
    with session() as db:
        rows = db.execute(
            text("SELECT id, canonical_name, aliases FROM subjects ORDER BY canonical_name")
        ).mappings().all()
    return [dict(row) for row in rows]


# --- Преподаватели и отзывы ---

def teacher_candidates(surname: str, normalized_name: str, limit: int = 25) -> list[dict[str, Any]]:
    """Кандидаты для Entity Resolution. Использует ix_teachers_surname и
    ix_teachers_normalized_pattern (без Seq Scan по `%...%`).
    """
    stmt = text(
        """
        SELECT id, full_name, surname, normalized_name, department_id, academic_degree,
               official_url, subjects_json, bio_raw, reviews_count, reviews_hash
        FROM teachers
        WHERE surname = :surname OR normalized_name LIKE :prefix
        ORDER BY (surname = :surname) DESC, reviews_count DESC
        LIMIT :lim
        """
    )
    with session() as db:
        rows = db.execute(
            stmt, {"surname": surname, "prefix": f"{normalized_name}%", "lim": limit}
        ).mappings().all()
    return [dict(row) for row in rows]


def get_teacher(teacher_id: int) -> dict[str, Any] | None:
    with session() as db:
        row = (
            db.execute(
                text(
                    """
                    SELECT t.*, d.code AS department_code
                    FROM teachers t
                    LEFT JOIN departments d ON d.id = t.department_id
                    WHERE t.id = :id
                    """
                ),
                {"id": teacher_id},
            )
            .mappings()
            .first()
        )
    return dict(row) if row else None


def insert_teacher(payload: dict[str, Any]) -> int:
    payload = dict(payload)
    payload.setdefault("reviews_count", 0)
    payload.setdefault("created_at", _now())
    payload["updated_at"] = _now()
    stmt = pg_insert(teachers).values(**payload).returning(teachers.c.id)
    with session() as db:
        row = db.execute(stmt).first()
    return int(row[0])


def update_teacher_fields(teacher_id: int, payload: dict[str, Any]) -> None:
    if not payload:
        return
    values = dict(payload)
    values["updated_at"] = _now()
    with session() as db:
        db.execute(teachers.update().where(teachers.c.id == teacher_id).values(**values))


def upsert_review(payload: dict[str, Any]) -> bool:
    """Вставляет отзыв; True — новый, False — дубль по review_hash."""
    payload = dict(payload)
    payload.setdefault("created_at", _now())
    stmt = (
        pg_insert(teacher_reviews)
        .values(**payload)
        .on_conflict_do_nothing(index_elements=["review_hash"])
        .returning(teacher_reviews.c.id)
    )
    with session() as db:
        row = db.execute(stmt).first()
    return row is not None


def refresh_review_stats(teacher_id: int) -> tuple[int, str]:
    """Пересчитывает reviews_count и reviews_hash (md5 от набора review_hash).

    Всё считается одним SQL-запросом — без чтения отзывов в Python.
    """
    stmt = text(
        """
        UPDATE teachers t
        SET reviews_count = COALESCE(r.cnt, 0),
            reviews_hash = r.calc,
            updated_at = now()
        FROM (
            SELECT count(*) AS cnt,
                   md5(string_agg(review_hash, '|' ORDER BY review_hash)) AS calc
            FROM teacher_reviews
            WHERE teacher_id = :tid
        ) r
        WHERE t.id = :tid
        RETURNING t.reviews_count, t.reviews_hash
        """
    )
    with session() as db:
        row = db.execute(stmt, {"tid": teacher_id}).first()
    if not row:
        return 0, ""
    return int(row[0] or 0), (row[1] or "")


def teacher_reviews_text(teacher_id: int, limit: int = 25) -> list[dict[str, Any]]:
    with session() as db:
        rows = db.execute(
            text(
                "SELECT raw_text, rating, review_date FROM teacher_reviews "
                "WHERE teacher_id = :tid ORDER BY review_date DESC NULLS LAST, id DESC LIMIT :lim"
            ),
            {"tid": teacher_id, "lim": limit},
        ).mappings().all()
    return [dict(row) for row in rows]


def teachers_needing_profile(min_reviews: int, limit: int = 2) -> list[int]:
    """Преподаватели, у которых отзывов достаточно, а хэш досье устарел (один SQL)."""
    stmt = text(
        """
        SELECT t.id
        FROM teachers t
        LEFT JOIN (
            SELECT teacher_id,
                   count(*) AS cnt,
                   md5(string_agg(review_hash, '|' ORDER BY review_hash)) AS calc
            FROM teacher_reviews
            GROUP BY teacher_id
        ) r ON r.teacher_id = t.id
        WHERE COALESCE(r.cnt, 0) >= :min_reviews
          AND (t.profile_updated_at IS NULL OR t.reviews_hash IS DISTINCT FROM r.calc)
        ORDER BY COALESCE(r.cnt, 0) DESC
        LIMIT :lim
        """
    )
    with session() as db:
        rows = db.execute(stmt, {"min_reviews": min_reviews, "lim": limit}).scalars().all()
    return [int(r) for r in rows]


def save_profile(teacher_id: int, fields: dict[str, Any], reviews_hash: str) -> None:
    """Сохраняет досье; прозвища мёржатся с `aliases` (ручные правки не затираются)."""
    values = dict(fields)
    nicknames = values.pop("nicknames", None)
    values.update(reviews_hash=reviews_hash, profile_updated_at=_now(), updated_at=_now())
    with session() as db:
        db.execute(teachers.update().where(teachers.c.id == teacher_id).values(**values))
        if nicknames:
            # union с существующими алиасами + явный updated_at (сброс кэшей /search/ai).
            db.execute(
                text(
                    """
                    UPDATE teachers
                    SET aliases = (
                            SELECT COALESCE(jsonb_agg(DISTINCT value), '[]'::jsonb)
                            FROM jsonb_array_elements_text(
                                aliases || CAST(:new_aliases AS jsonb)
                            ) AS value
                        ),
                        updated_at = now()
                    WHERE id = :tid
                    """
                ),
                {"tid": teacher_id, "new_aliases": json.dumps(list(nicknames), ensure_ascii=False)},
            )



# --- Диагностика ---

def health_counters() -> dict[str, int]:
    """Счётчики для /health scraper (один запрос)."""
    stmt = text(
        """
        SELECT
            (SELECT count(*) FROM web_sources WHERE is_active) AS sources_active,
            (SELECT count(*) FROM scraped_items_queue WHERE moderation_status = 'pending')
                AS queue_pending,
            (SELECT count(*) FROM teachers) AS teachers
        """
    )
    with session() as db:
        row = db.execute(stmt).mappings().one()
    return dict(row)




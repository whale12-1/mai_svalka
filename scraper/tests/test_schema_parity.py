"""Parity-тест: колонки моделей scraper существуют в реальной БД."""
import pytest
from sqlalchemy import text

from scraper.db import session
from scraper.models import metadata


def _db_columns() -> dict[str, set[str]]:
    with session() as db:
        rows = db.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public'"
            )
        ).all()
    result: dict[str, set[str]] = {}
    for table_name, column_name in rows:
        result.setdefault(table_name, set()).add(column_name)
    return result


def test_model_columns_exist_in_database():
    db_columns = _db_columns()
    problems = []
    for table in metadata.sorted_tables:
        if table.name not in db_columns:
            problems.append(f"таблица {table.name} отсутствует в БД")
            continue
        missing = {column.name for column in table.columns} - db_columns[table.name]
        if missing:
            problems.append(f"{table.name}: нет колонок {sorted(missing)}")
    assert not problems, "; ".join(problems)


def test_file_hash_supports_sha256():
    pytest.importorskip("sqlalchemy")
    with session() as db:
        length = db.execute(
            text(
                "SELECT character_maximum_length FROM information_schema.columns "
                "WHERE table_name = 'material_files' AND column_name = 'file_hash'"
            )
        ).scalar_one()
    assert length is not None and length >= 64


def test_teacher_surname_is_indexed():
    with session() as db:
        indexes = db.execute(
            text("SELECT indexname FROM pg_indexes WHERE tablename = 'teachers'")
        ).scalars().all()
        columns = db.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'teachers'"
            )
        ).scalars().all()
    assert "surname" in columns
    assert any("surname" in name for name in indexes)


def test_materials_have_tree_columns_and_set_null_foreign_keys():
    """Миграция b7d1f4c2a9e3: nullable FK на институт/предмет/преподавателя."""
    with session() as db:
        columns = {
            row[0]
            for row in db.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'materials'"
                )
            ).all()
        }
        fks = db.execute(
            text(
                """
                SELECT kcu.column_name, ccu.table_name, rc.delete_rule
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                  ON kcu.constraint_name = tc.constraint_name
                JOIN information_schema.constraint_column_usage ccu
                  ON ccu.constraint_name = tc.constraint_name
                JOIN information_schema.referential_constraints rc
                  ON rc.constraint_name = tc.constraint_name
                WHERE tc.table_name = 'materials' AND tc.constraint_type = 'FOREIGN KEY'
                """
            )
        ).all()

    expected = {
        "institute_id": ("institutes", "SET NULL"),
        "subject_id": ("subjects", "SET NULL"),
        "teacher_id": ("teachers", "SET NULL"),
    }
    for column in expected:
        assert column in columns, f"materials.{column} отсутствует"

    targets = {row[0]: (row[1], row[2]) for row in fks}
    for column, target in expected.items():
        assert targets.get(column) == target, f"{column} → {targets.get(column)}"


def test_teachers_aliases_is_jsonb_not_null():
    """`teachers.aliases` — JSONB NOT NULL DEFAULT '[]' (прозвища студентов)."""
    with session() as db:
        row = db.execute(
            text(
                "SELECT data_type, is_nullable, column_default FROM information_schema.columns "
                "WHERE table_name = 'teachers' AND column_name = 'aliases'"
            )
        ).first()
    assert row is not None, "teachers.aliases отсутствует"
    assert row[0] == "jsonb"
    assert row[1] == "NO"
    assert row[2] is not None and "[]" in row[2]


def test_telegram_sources_schema():
    """Фаза 3: поля Telegram-источника в web_sources + журнал telegram_messages."""
    expected_sources = {
        "chat_ref",
        "tg_chat_id",
        "default_institute_id",
        "default_subject_id",
        "last_message_id",
        "history_limit",
        "last_sync_at",
    }
    expected_messages = {
        "source_id",
        "chat_id",
        "message_id",
        "grouped_id",
        "kind",
        "status",
        "reason",
        "file_sha256",
        "file_size",
        "queue_item_id",
        "processed_at",
    }

    with session() as db:
        source_columns = {
            row[0]
            for row in db.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'web_sources'"
                )
            ).all()
        }
        queue_columns = {
            row[0]
            for row in db.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'scraped_items_queue'"
                )
            ).all()
        }
        message_columns = {
            row[0]
            for row in db.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'telegram_messages'"
                )
            ).all()
        }
        unique_indexes = set(
            db.execute(
                text("SELECT indexname FROM pg_indexes WHERE tablename = 'telegram_messages'")
            )
            .scalars()
            .all()
        )

    assert expected_sources <= source_columns, expected_sources - source_columns
    assert "notified_at" in queue_columns, "нет scraped_items_queue.notified_at (анти-спам)"
    assert expected_messages <= message_columns, expected_messages - message_columns
    assert "uq_tg_message" in unique_indexes, "нет уникальности (chat_id, message_id)"

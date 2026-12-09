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

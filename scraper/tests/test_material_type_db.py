"""Parity типов материалов: классификатор scraper ↔ допустимые значения `materials.type`."""
from sqlalchemy import text

from scraper.ai.schemas import MATERIAL_TYPE_TO_DB
from scraper.db import session

# Допустимый набор значений колонки (см. комментарий в миграции b7d1f4c2a9e3).
DB_TYPES = {"lecture", "lab", "test", "exam", "report", "homework", "coursework", "other"}


def test_all_mapped_values_are_known_db_types():
    assert set(MATERIAL_TYPE_TO_DB.values()) <= DB_TYPES


def test_homework_and_coursework_have_own_categories():
    assert MATERIAL_TYPE_TO_DB["дз"] == "homework"
    assert MATERIAL_TYPE_TO_DB["курсовая"] == "coursework"


def test_db_column_comment_lists_all_types():
    """Комментарий колонки — документация допустимых значений для БД."""
    with session() as db:
        comment = db.execute(
            text(
                "SELECT col_description('materials'::regclass, attnum) "
                "FROM pg_attribute "
                "WHERE attrelid = 'materials'::regclass AND attname = 'type'"
            )
        ).scalar_one()
    assert comment is not None
    for value in DB_TYPES:
        assert value in comment, f"{value} отсутствует в комментарии materials.type"

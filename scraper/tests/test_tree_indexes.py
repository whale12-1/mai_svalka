"""Составные индексы дерева знаний: наличие, порядок колонок, использование планом.

Проверяет миграцию b7d1f4c2a9e3: без этих индексов `/tree/*` и фильтры `/search/ai`
деградируют до Seq Scan.
"""
import pytest
from sqlalchemy import text

from scraper.db import session

EXPECTED_INDEXES = {
    "ix_materials_teacher_subject_type": ["teacher_id", "subject_id", "type"],
    "ix_materials_subject_teacher": ["subject_id", "teacher_id"],
    "ix_materials_institute_subject": ["institute_id", "subject_id"],
}

PLAN_QUERIES = {
    "tab": "SELECT type, count(*) FROM materials WHERE teacher_id = 1 GROUP BY type",
    "subject": "SELECT teacher_id, count(*) FROM materials WHERE subject_id = 1 GROUP BY teacher_id",
    "institute": "SELECT subject_id, count(*) FROM materials WHERE institute_id = 1 GROUP BY subject_id",
}


def _index_columns(name: str) -> list[str]:
    sql = text(
        """
        SELECT a.attname
        FROM pg_index i
        JOIN pg_class c ON c.oid = i.indexrelid
        JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)
        WHERE c.relname = :name
        ORDER BY array_position(i.indkey, a.attnum)
        """
    )
    with session() as db:
        return [row[0] for row in db.execute(sql, {"name": name}).all()]


def test_composite_indexes_exist_with_expected_column_order():
    for name, columns in EXPECTED_INDEXES.items():
        assert _index_columns(name) == columns, f"{name}: неверный порядок колонок"


@pytest.mark.parametrize("label", sorted(PLAN_QUERIES))
def test_planner_avoids_seq_scan(label: str):
    query = PLAN_QUERIES[label]
    with session() as db:
        db.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(row[0] for row in db.execute(text("EXPLAIN " + query)).all())
    assert "Index" in plan, plan
    assert "Seq Scan on materials" not in plan, plan

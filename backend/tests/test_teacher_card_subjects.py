"""Предметы в карточке преподавателя: `subjects_json` → `/tree/teachers/{id}/card`.

Запуск: `docker compose exec backend python -m tests.test_teacher_card_subjects`

Тест автономен: создаёт временного преподавателя с `subjects_json`
(каноническая «Физика» + реальная дисциплина вне справочника «Конструкция РДТТ»),
проверяет, что карточка их отдаёт, что каскадный фильтр `/tree/subjects/{id}/teachers`
находит преподавателя по `subjects_json`, и удаляет запись в `finally`.
"""
from __future__ import annotations

import asyncio
import json
import os

import httpx
from sqlalchemy import text

from app.db import SessionLocal

BASE_URL = os.environ.get("BACKEND_URL", "http://127.0.0.1:8000")
TEMP_FULL_NAME = "Тестсубъектов Тимур Тестович"
TEMP_SURNAME = "тестсубъектов"
TEMP_NORMALIZED = "тестсубъектов тт"
CANON_SUBJECT = "Физика"
EXTRA_SUBJECT = "Конструкция РДТТ"


async def _create_temp_teacher() -> tuple[int, int | None]:
    async with SessionLocal() as db:
        department_id = (
            await db.execute(text("SELECT id FROM departments WHERE code = '801'"))
        ).scalar()
        subject_id = (
            await db.execute(
                text("SELECT id FROM subjects WHERE canonical_name = :name"),
                {"name": CANON_SUBJECT},
            )
        ).scalar()
        await db.execute(
            text("DELETE FROM teachers WHERE normalized_name = :normalized"),
            {"normalized": TEMP_NORMALIZED},
        )
        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO teachers (full_name, surname, normalized_name, department_id,
                                          reviews_count, subjects_json, aliases)
                    VALUES (:full_name, :surname, :normalized, :dep, 0,
                            CAST(:subjects AS jsonb), '[]'::jsonb)
                    RETURNING id
                    """
                ),
                {
                    "full_name": TEMP_FULL_NAME,
                    "surname": TEMP_SURNAME,
                    "normalized": TEMP_NORMALIZED,
                    "dep": department_id,
                    "subjects": json.dumps([CANON_SUBJECT, EXTRA_SUBJECT], ensure_ascii=False),
                },
            )
        ).first()
        await db.commit()
    return int(row[0]), (int(subject_id) if subject_id is not None else None)


async def _drop_temp_teacher(teacher_id: int) -> None:
    async with SessionLocal() as db:
        await db.execute(
            text("DELETE FROM teachers WHERE id = :id AND surname = :surname"),
            {"id": teacher_id, "surname": TEMP_SURNAME},
        )
        await db.commit()


async def check_live() -> bool:
    ok = True
    teacher_id, subject_id = await _create_temp_teacher()
    try:
        with httpx.Client(base_url=BASE_URL, timeout=30) as client:
            card_response = client.get(f"/tree/teachers/{teacher_id}/card")
            if card_response.status_code != 200:
                print(f"FAIL card: HTTP {card_response.status_code} {card_response.text[:160]}")
                return False
            card = card_response.json()
            subjects = card.get("subjects") or []
            print(f"card.subjects = {subjects}")
            if EXTRA_SUBJECT not in subjects:
                print(f"FAIL: в карточке нет реальной дисциплины «{EXTRA_SUBJECT}»")
                ok = False
            if CANON_SUBJECT not in subjects:
                print(f"FAIL: в карточке нет «{CANON_SUBJECT}» из subjects_json")
                ok = False

            if subject_id is not None:
                tree_response = client.get(
                    f"/tree/subjects/{subject_id}/teachers",
                    params={"limit": 500, "page_size": 500},
                )
                if tree_response.status_code != 200:
                    print(f"FAIL tree: HTTP {tree_response.status_code}")
                    ok = False
                else:
                    ids = {item["id"] for item in tree_response.json()}
                    if teacher_id not in ids:
                        print("FAIL: каскадный фильтр предмета не нашёл преподавателя")
                        ok = False
                    else:
                        print(f"каскад «{CANON_SUBJECT}» → преподаватель найден (id={teacher_id})")
    finally:
        await _drop_temp_teacher(teacher_id)
    return ok


def main() -> int:
    ok = asyncio.run(check_live())
    print("РЕЗУЛЬТАТ:", "OK" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

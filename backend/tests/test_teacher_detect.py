"""Проверка детекта преподавателя в /search/ai: падежи и нижний регистр.

Запуск: docker compose exec backend python -m tests.test_teacher_detect
Не импортирует ai_service (torch) — только SQLAlchemy и teacher_context.

Тест НЕ удаляет чужие записи: если «Чечиков» уже есть в БД (после
`python -m scraper selftest`), он используется как есть, остаётся на месте.
"""
import asyncio

from sqlalchemy import text

from app.db import SessionLocal
from app.services.teacher_context import detect_teachers, surname_stems

SURNAME = "чечиков"
FULL_NAME = "Чечиков Александр Борисович"

POSITIVE_CASES = [
    "как сдать лабу чечикову",
    "что спрашивает у чечикова",
    "с чечиковым на экзамене",
    "Чечиков А.Б. базы данных",
    "чечиков",
]
NEGATIVE_CASES = [
    "как сдать лабу по матану",
    "где найти методичку по физике",
]


def check_stems() -> bool:
    ok = True
    expectations = {
        "чечикову": "чечиков",
        "чечикова": "чечиков",
        "чечиковым": "чечиков",
        "чечиков": "чечиков",
        "звереву": "зверев",
    }
    for word, expected in expectations.items():
        stems = surname_stems(word)
        if expected not in stems:
            print(f"FAIL stems: {word} -> {sorted(stems)}, ожидалась основа {expected}")
            ok = False
    return ok


async def _ensure_teacher(db) -> tuple[int | None, bool]:
    """Возвращает (id преподавателя, создан_ли_он_этим_тестом).

    Дубликат не создаём (ON CONFLICT DO NOTHING) и не перезаписываем существующую запись.
    """
    inserted = (
        await db.execute(
            text(
                """
                INSERT INTO teachers (full_name, surname, normalized_name, reviews_count, subjects_json)
                VALUES (:full_name, :surname, 'чечиков аб', 2, '["Базы данных"]'::jsonb)
                ON CONFLICT DO NOTHING
                RETURNING id
                """
            ),
            {"full_name": FULL_NAME, "surname": SURNAME},
        )
    ).first()
    await db.commit()
    if inserted:
        return inserted[0], True

    row = (
        await db.execute(
            text("SELECT id FROM teachers WHERE surname = :surname ORDER BY id LIMIT 1"),
            {"surname": SURNAME},
        )
    ).first()
    return (row[0] if row else None), False


async def main() -> int:
    ok = check_stems()
    created_id = None
    created_by_test = False

    async with SessionLocal() as db:
        created_id, created_by_test = await _ensure_teacher(db)

        if created_id is None:
            print("FAIL: не удалось подготовить тестового преподавателя")
            return 1

        for query in POSITIVE_CASES:
            found = await detect_teachers(db, query)
            ids = [brief.id for brief in found]
            status = "OK  " if created_id in ids else "FAIL"
            if created_id not in ids:
                ok = False
            print(f"{status} detect_teachers('{query}') -> {ids}")

        for query in NEGATIVE_CASES:
            found = await detect_teachers(db, query)
            ids = [brief.id for brief in found]
            status = "OK  " if not ids else "FAIL"
            if ids:
                ok = False
            print(f"{status} detect_teachers('{query}') -> {ids} (ожидалось [])")

        if created_by_test:
            await db.execute(
                text("DELETE FROM teachers WHERE id = :id AND surname = 'чечиков'"),
                {"id": created_id},
            )
            await db.commit()
        else:
            print(f"NOTE: преподаватель id={created_id} уже был в БД — оставлен без изменений")

    print("РЕЗУЛЬТАТ:", "OK" if ok else "FAIL")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

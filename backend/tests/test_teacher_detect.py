"""Проверка детекта преподавателя в /search/ai: падежи и нижний регистр.

Запуск: docker compose exec backend python -m tests.test_teacher_detect
Не импортирует ai_service (torch) — только SQLAlchemy и teacher_context.
"""
import asyncio

from sqlalchemy import text

from app.db import SessionLocal
from app.services.teacher_context import detect_teachers, surname_stems

POSITIVE_CASES = [
    "как сдать лабу чечекову",
    "что спрашивает у чечекова",
    "с чечековым на экзамене",
    "Чечеков А.Б. базы данных",
    "чечеков",
]
NEGATIVE_CASES = [
    "как сдать лабу по матану",
    "где найти методичку по физике",
]


def check_stems() -> bool:
    ok = True
    expectations = {
        "чечекову": "чечеков",
        "чечекова": "чечеков",
        "чечековым": "чечеков",
        "чечеков": "чечеков",
        "звереву": "зверев",
    }
    for word, expected in expectations.items():
        stems = surname_stems(word)
        if expected not in stems:
            print(f"FAIL stems: {word} -> {sorted(stems)}, ожидалась основа {expected}")
            ok = False
    return ok


async def main() -> int:
    ok = check_stems()
    created_id = None

    async with SessionLocal() as db:
        await db.execute(
            text(
                """
                INSERT INTO teachers (full_name, surname, normalized_name, reviews_count, subjects_json)
                VALUES ('Чечеков Александр Борисович', 'чечеков', 'чечеков аб', 2, '["Базы данных"]'::jsonb)
                ON CONFLICT DO NOTHING
                """
            )
        )
        await db.commit()
        row = (
            await db.execute(
                text("SELECT id FROM teachers WHERE surname = 'чечеков' ORDER BY id LIMIT 1")
            )
        ).first()
        created_id = row[0] if row else None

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

        await db.execute(
            text("DELETE FROM teachers WHERE id = :id AND surname = 'чечеков'"), {"id": created_id}
        )
        await db.commit()

    print("РЕЗУЛЬТАТ:", "OK" if ok else "FAIL")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

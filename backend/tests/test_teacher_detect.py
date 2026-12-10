"""Проверка детекта преподавателя в /search/ai: падежи, нижний регистр, прозвища.

Запуск: docker compose exec backend python -m tests.test_teacher_detect
Не импортирует ai_service (torch) — только SQLAlchemy и teacher_context.

Тест НЕ удаляет чужие записи: если «Чечиков» уже есть в БД (после
`python -m scraper selftest`), он используется как есть, остаётся на месте.
Прозвище «чеча» добавляется только если его нет, и в этом случае в конце
восстанавливается исходный список алиасов.
"""
import asyncio
import json

from sqlalchemy import text

from app.db import SessionLocal
from app.services.teacher_context import detect_teachers, nickname_forms, surname_stems

SURNAME = "чечиков"
FULL_NAME = "Чечиков Александр Борисович"
ALIAS = "чеча"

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
# Прозвище «чеча» должно находиться в любом падеже.
ALIAS_POSITIVE_CASES = [
    "чеча",
    "что спрашивает чечи",
    "как сдать лабу чече",
    "спросил у чечу",
    "сдавал с чечей",
    "как сдать лабу чече",
]
ALIAS_NEGATIVE_CASES = [
    "чеченец",
    "чеченский язык",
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


def check_nickname_forms() -> bool:
    """Падежные формы прозвища генерируются только при сборке индекса."""
    ok = True
    required = {"чеча", "чечи", "чече", "чечу", "чечей", "чечой"}
    forms = nickname_forms(ALIAS)
    missing = required - forms
    if missing:
        print(f"FAIL nickname_forms('{ALIAS}'): нет форм {sorted(missing)}")
        ok = False
    for word in ("дед", "препод", "преподаватель", "мужик"):
        if nickname_forms(word):
            print(f"FAIL nickname_forms('{word}') должен быть пустым (стоп-слово)")
            ok = False
    if nickname_forms("аа"):
        print("FAIL nickname_forms('аа') должен быть пустым (короче 3 символов)")
        ok = False
    return ok


async def _ensure_alias(db, teacher_id: int) -> tuple[bool, list[str]]:
    """Добавляет «чеча» в алиасы. Возвращает (изменяли_ли, исходный_список)."""
    row = (
        await db.execute(text("SELECT aliases FROM teachers WHERE id = :id"), {"id": teacher_id})
    ).first()
    original = [str(item) for item in (row[0] if row else []) or []]
    if ALIAS in original:
        return False, original
    await db.execute(
        text(
            "UPDATE teachers SET aliases = aliases || CAST(:alias AS jsonb), updated_at = now() "
            "WHERE id = :id"
        ),
        {"id": teacher_id, "alias": f'["{ALIAS}"]'},
    )
    await db.commit()
    return True, original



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
    if not check_nickname_forms():
        ok = False
    created_id = None
    created_by_test = False
    alias_added = False
    original_aliases: list[str] = []

    async with SessionLocal() as db:
        created_id, created_by_test = await _ensure_teacher(db)

        if created_id is None:
            print("FAIL: не удалось подготовить тестового преподавателя")
            return 1

        alias_added, original_aliases = await _ensure_alias(db, created_id)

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

        for query in ALIAS_POSITIVE_CASES:
            found = await detect_teachers(db, query)
            ids = [brief.id for brief in found]
            hit = created_id in ids
            print(f"{'OK  ' if hit else 'FAIL'} detect_teachers('{query}') -> {ids} (прозвище)")
            if not hit:
                ok = False

        for query in ALIAS_NEGATIVE_CASES:
            found = await detect_teachers(db, query)
            ids = [brief.id for brief in found]
            print(f"{'OK  ' if not ids else 'FAIL'} detect_teachers('{query}') -> {ids} (ложное?)")
            if ids:
                ok = False

        if alias_added:
            await db.execute(
                text(
                    "UPDATE teachers SET aliases = CAST(:aliases AS jsonb), updated_at = now() "
                    "WHERE id = :id"
                ),
                {"id": created_id, "aliases": json.dumps(original_aliases, ensure_ascii=False)},
            )
            await db.commit()
            print(f"NOTE: алиасы преподавателя id={created_id} восстановлены")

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

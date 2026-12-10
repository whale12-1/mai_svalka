"""Резолв привязки материала к дереву знаний: чистые функции + живая БД.

Запуск: docker compose exec backend python -m tests.test_material_resolve

Тест автономен: демо-преподавателей не требует — создаёт временную запись
(с прозвищем), проверяет резолв по ФИО/инициалам/прозвищу и удаляет её в
`finally`. Справочники (institutes, subjects, departments) используются как есть.

Не импортирует ai_service (torch): materials_service тянет worker лениво.
"""
import asyncio
import json

from sqlalchemy import text

from app.db import SessionLocal
from app.services import materials_service
from app.services.materials_service import (
    normalize_lookup_key,
    parse_institute_number,
    resolve_material_links,
)

TEMP_SURNAME = "тестпреподов"
TEMP_FULL_NAME = "Тестпреподов Пётр Петрович"
TEMP_NORMALIZED = "тестпреподов пп"
TEMP_ALIAS = "тестпрепод"


def check_pure() -> bool:
    ok = True
    cases = {
        "Институт №8": 8,
        "институт 12": 12,
        "И10": 10,
        "8": 8,
        "": None,
        "кафедра 304": None,  # 30 вне диапазона 1..12
        "нет номера": None,
    }
    for raw, want in cases.items():
        got = parse_institute_number(raw)
        if got != want:
            print(f"FAIL parse_institute_number({raw!r}) -> {got}, ожидалось {want}")
            ok = False

    keys = {
        "Базы Данных": "базы данных",
        "  БД  ": "бд",
        "Тестпреподов П.П.": "тестпреподов п п",
        "": "",
    }
    for raw, want in keys.items():
        got = normalize_lookup_key(raw)
        if got != want:
            print(f"FAIL normalize_lookup_key({raw!r}) -> {got!r}, ожидалось {want!r}")
            ok = False
    return ok


async def _create_temp_teacher(db) -> int:
    """Создаёт временного преподавателя с прозвищем (идемпотентно)."""
    await db.execute(
        text(
            "DELETE FROM teachers WHERE normalized_name = :normalized AND department_id IS NULL"
        ),
        {"normalized": TEMP_NORMALIZED},
    )
    row = (
        await db.execute(
            text(
                """
                INSERT INTO teachers (full_name, surname, normalized_name, reviews_count,
                                      subjects_json, aliases)
                VALUES (:full_name, :surname, :normalized, 0, '[]'::jsonb,
                        CAST(:aliases AS jsonb))
                RETURNING id
                """
            ),
            {
                "full_name": TEMP_FULL_NAME,
                "surname": TEMP_SURNAME,
                "normalized": TEMP_NORMALIZED,
                "aliases": json.dumps([TEMP_ALIAS], ensure_ascii=False),
            },
        )
    ).first()
    await db.commit()
    return int(row[0])


async def _drop_temp_teacher(db, teacher_id: int) -> None:
    await db.execute(
        text("DELETE FROM teacher_reviews WHERE teacher_id = :id"), {"id": teacher_id}
    )
    await db.execute(
        text("DELETE FROM teachers WHERE id = :id AND surname = :surname"),
        {"id": teacher_id, "surname": TEMP_SURNAME},
    )
    await db.commit()


async def check_live() -> bool:
    ok = True
    temp_id: int | None = None
    async with SessionLocal() as db:
        inst_id = (
            await db.execute(text("SELECT id FROM institutes WHERE number = 8"))
        ).scalar_one()
        subject_id = (
            await db.execute(
                text("SELECT id FROM subjects WHERE canonical_name = 'Математический анализ'")
            )
        ).scalar_one()

        try:
            temp_id = await _create_temp_teacher(db)
            # Свежая запись должна попасть в справочник: сбрасываем TTL-кэш.
            materials_service._CACHE = None

            links = await resolve_material_links(
                db,
                institute="Институт №8",
                discipline="матан",
                teacher="Тестпреподов П.П.",
            )
            if links.institute_id != inst_id:
                print(f"FAIL institute: {links.institute_id} != {inst_id}")
                ok = False
            if links.subject_id != subject_id:
                print(f"FAIL subject (алиас «матан»): {links.subject_id} != {subject_id}")
                ok = False
            if links.teacher_id != temp_id:
                print(f"FAIL teacher по ФИО+инициалам: {links.teacher_id} != {temp_id}")
                ok = False
            else:
                print(f"OK   «Тестпреподов П.П.» → teacher_id={temp_id}")

            # ID → канонические тексты для старых колонок.
            by_ids = await resolve_material_links(db, institute_id=inst_id, subject_id=subject_id)
            if by_ids.institute_id != inst_id or not by_ids.institute:
                print(f"FAIL ID→текст института: {by_ids.institute!r}")
                ok = False
            if by_ids.subject_id != subject_id or by_ids.discipline != "Математический анализ":
                print(f"FAIL ID→текст предмета: {by_ids.discipline!r}")
                ok = False

            # Прозвище из teachers.aliases (падежные формы в индексе).
            by_alias = await resolve_material_links(db, teacher="Тестпрепод")
            if by_alias.teacher_id != temp_id:
                print(f"FAIL прозвище «{TEMP_ALIAS}»: {by_alias.teacher_id} != {temp_id}")
                ok = False
            else:
                print(f"OK   прозвище «{TEMP_ALIAS}» → teacher_id={temp_id}")

            # Неизвестное/несуществующее → None, без исключений.
            unknown = await resolve_material_links(
                db,
                institute="Институт №99",
                teacher="Неизвестный П.П.",
                discipline="квантовая хрень",
            )
            if unknown.institute_id is not None or unknown.teacher_id is not None:
                print(f"FAIL: неизвестное должно давать None, получено {unknown}")
                ok = False

            bogus = await resolve_material_links(db, institute_id=999999, subject_id=999999)
            if bogus.institute_id is not None or bogus.subject_id is not None:
                print(f"FAIL: несуществующие id должны отбрасываться, получено {bogus}")
                ok = False
        finally:
            if temp_id is not None:
                await _drop_temp_teacher(db, temp_id)
                materials_service._CACHE = None
                print(f"NOTE: временный преподаватель id={temp_id} удалён")
    return ok


def main() -> int:
    ok = check_pure()
    ok = asyncio.run(check_live()) and ok
    print("РЕЗУЛЬТАТ:", "OK" if ok else "FAIL")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
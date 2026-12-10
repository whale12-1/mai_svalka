"""Резолв привязки материала к дереву знаний: чистые функции + живая БД.

Запуск: docker compose exec backend python -m tests.test_material_resolve

Не импортирует ai_service (torch): materials_service тянет worker лениво.
"""
import asyncio

from sqlalchemy import text

from app.db import SessionLocal
from app.services.materials_service import (
    normalize_lookup_key,
    parse_institute_number,
    resolve_material_links,
)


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
        "Чечиков А.Б.": "чечиков а б",
        "": "",
    }
    for raw, want in keys.items():
        got = normalize_lookup_key(raw)
        if got != want:
            print(f"FAIL normalize_lookup_key({raw!r}) -> {got!r}, ожидалось {want!r}")
            ok = False
    return ok


async def check_live() -> bool:
    ok = True
    async with SessionLocal() as db:
        inst_id = (
            await db.execute(text("SELECT id FROM institutes WHERE number = 8"))
        ).scalar_one()
        subject_id = (
            await db.execute(
                text("SELECT id FROM subjects WHERE canonical_name = 'Математический анализ'")
            )
        ).scalar_one()
        teacher_row = (
            await db.execute(
                text(
                    "SELECT id, full_name, aliases FROM teachers "
                    "WHERE surname = 'чечиков' ORDER BY id LIMIT 1"
                )
            )
        ).first()

        links = await resolve_material_links(
            db,
            institute="Институт №8",
            discipline="матан",
            teacher="Чечиков А.Б.",
        )
        if links.institute_id != inst_id:
            print(f"FAIL institute: {links.institute_id} != {inst_id}")
            ok = False
        if links.subject_id != subject_id:
            print(f"FAIL subject (алиас «матан»): {links.subject_id} != {subject_id}")
            ok = False
        if teacher_row is not None and links.teacher_id != teacher_row.id:
            print(f"FAIL teacher: {links.teacher_id} != {teacher_row.id}")
            ok = False

        # ID → канонические тексты для старых колонок.
        by_ids = await resolve_material_links(db, institute_id=inst_id, subject_id=subject_id)
        if by_ids.institute_id != inst_id or not by_ids.institute:
            print(f"FAIL ID→текст института: {by_ids.institute!r}")
            ok = False
        if by_ids.subject_id != subject_id or by_ids.discipline != "Математический анализ":
            print(f"FAIL ID→текст предмета: {by_ids.discipline!r}")
            ok = False

        # Неизвестное/несуществующее → None, без исключений.
        unknown = await resolve_material_links(
            db, institute="Институт №99", teacher="Неизвестный П.П.", discipline="квантовая хрень"
        )
        if unknown.institute_id is not None or unknown.teacher_id is not None:
            print(f"FAIL: неизвестное должно давать None, получено {unknown}")
            ok = False

        bogus = await resolve_material_links(db, institute_id=999999, subject_id=999999)
        if bogus.institute_id is not None or bogus.subject_id is not None:
            print(f"FAIL: несуществующие id должны отбрасываться, получено {bogus}")
            ok = False

        # Прозвище из teachers.aliases должно находить преподавателя (O(1)-кэш).
        if teacher_row is not None:
            aliases = [str(item) for item in (teacher_row.aliases or [])]
            if "чеча" in aliases:
                by_alias = await resolve_material_links(db, teacher="Чечу")
                if by_alias.teacher_id != teacher_row.id:
                    print(f"FAIL прозвище «Чечу»: {by_alias.teacher_id} != {teacher_row.id}")
                    ok = False
                else:
                    print("OK   прозвище «Чечу» → преподаватель найден")
            else:
                print("NOTE: у преподавателя нет алиаса «чеча» — проверка прозвища пропущена")

    return ok


def main() -> int:
    ok = check_pure()
    ok = asyncio.run(check_live()) and ok
    print("РЕЗУЛЬТАТ:", "OK" if ok else "FAIL")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())

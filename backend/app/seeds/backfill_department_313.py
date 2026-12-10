"""Идемпотентная привязка преподавателей кафедры 313 к справочнику.

Запуск: `docker compose exec backend python -m app.seeds.backfill_department_313`

Контекст (Фаза 2.6): кафедры 313 не было в `departments`, поэтому 28 преподавателей
со страницы `https://institutes.mai.ru/control/staff-313/` (институт №3) сохранились
без `department_id`. Скрипт:

1. находит кафедру по `code = '313'` (сначала прогоните `python -m app.seeds.mai_directory`);
2. проставляет `department_id` ТОЛЬКО тем, у кого он `NULL` (ручные правки не затираются);
3. печатает, сколько строк обновлено и сколько ещё осталось без кафедры.

Ключ сопоставления — `teachers.normalized_name` (фамилия + инициалы, `ё→е`), он
устойчив к смене порядка слов и к появлению/исчезновению отчества. Список снят
с живой таблицы кафедры 313 и совпадает с ней один-в-один.
"""
from __future__ import annotations

import asyncio

from sqlalchemy import text

from ..db import SessionLocal

DEPT_CODE = "313"
DEPT_NAME = "Кафедра 313"

# 28 преподавателей со страницы /control/staff-313/ (normalized_name в БД).
TEACHER_KEYS: tuple[str, ...] = (
    "ермаков аа",
    "васильев ва",
    "кондрашов юн",
    "падалко сн",
    "буряк юи",
    "терентьев мн",
    "александрова св",
    "бродский ав",
    "гинзбург иб",
    "петров ав",
    "степаненко аю",
    "воробьева вв",
    "гуменюк ив",
    "денисова ан",
    "кобзев дс",
    "кулаженкова ка",
    "лесик ес",
    "мельниченко св",
    "одинцова еи",
    "теммоева фм",
    "абрамова ма",
    "бахарев сю",
    "богатырев дв",
    "коноплев те",
    "николаев мс",
    "постоев ив",
    "суворова аб",
    "туев аа",
)


async def backfill_department_313() -> dict[str, int]:
    """Привязывает преподавателей 313-й кафедры. Возвращает статистику."""
    stats = {"linked": 0, "already": 0, "missing": 0, "without_department": 0}

    async with SessionLocal() as session:
        department_id = (
            await session.execute(
                text("SELECT id FROM departments WHERE code = :code"), {"code": DEPT_CODE}
            )
        ).scalar_one_or_none()
        if department_id is None:
            raise SystemExit(
                f"Кафедра {DEPT_CODE} не найдена в справочнике. "
                "Сначала выполните: python -m app.seeds.mai_directory"
            )

        updated = (
            await session.execute(
                text(
                    """
                    UPDATE teachers
                    SET department_id = :dep, updated_at = now()
                    WHERE department_id IS NULL
                      AND normalized_name = ANY(:keys)
                    RETURNING id
                    """
                ),
                {"dep": department_id, "keys": list(TEACHER_KEYS)},
            )
        ).scalars().all()
        stats["linked"] = len(updated)

        already = (
            await session.execute(
                text(
                    "SELECT count(*) FROM teachers "
                    "WHERE department_id = :dep AND normalized_name = ANY(:keys)"
                ),
                {"dep": department_id, "keys": list(TEACHER_KEYS)},
            )
        ).scalar_one()
        stats["already"] = int(already) - stats["linked"]

        missing = (
            await session.execute(
                text(
                    "SELECT count(*) FROM teachers "
                    "WHERE department_id IS NULL AND normalized_name = ANY(:keys)"
                ),
                {"keys": list(TEACHER_KEYS)},
            )
        ).scalar_one()
        stats["missing"] = int(missing)

        without = (
            await session.execute(
                text("SELECT count(*) FROM teachers WHERE department_id IS NULL")
            )
        ).scalar_one()
        stats["without_department"] = int(without)

        total_in_dept = (
            await session.execute(
                text("SELECT count(*) FROM teachers WHERE department_id = :dep"),
                {"dep": department_id},
            )
        ).scalar_one()

        await session.commit()

    print(f"Кафедра {DEPT_CODE} ({DEPT_NAME}), department_id={department_id}")
    print(f"  привязано сейчас      : {stats['linked']}")
    print(f"  уже были привязаны    : {stats['already']}")
    print(f"  остались без кафедры  : {stats['missing']} (должно быть 0)")
    print(f"  всего на кафедре      : {total_in_dept}")
    print(f"  без кафедры в teachers: {stats['without_department']}")
    stats["total_in_department"] = int(total_in_dept)
    return stats


async def main() -> None:
    await backfill_department_313()


if __name__ == "__main__":
    asyncio.run(main())

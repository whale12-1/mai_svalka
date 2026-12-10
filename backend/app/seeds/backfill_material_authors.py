"""Идемпотентная привязка материалов к преподавателям по подписи авторов.

Запуск (в контейнере `backend`):

    python -m app.seeds.backfill_material_authors                 # dry-run (по умолчанию)
    python -m app.seeds.backfill_material_authors --apply         # записать привязки
    python -m app.seeds.backfill_material_authors --apply --create-missing

Почему у реальных PDF был `teacher_id IS NULL` (разбор аудита):
1) `_match_teacher()` нормализовал всю строку «Петербург А.И., Тычинский Ю.Д.»
   целиком, поэтому не находился ни один автор — исправлено: `split_authors()`
   разбивает подпись и матчит каждого автора отдельно;
2) авторов физических пособий вообще нет в справочнике `teachers`
   (на кафедре 801 «Физика» было всего 2 преподавателя).

`--create-missing` создаёт отсутствующих авторов в кафедре предмета материала.
По умолчанию ВЫКЛЮЧЕН: справочник не засоряем — сначала смотрим dry-run, потом
решаем, заводить ли авторов методичек.

Скрипт не импортирует `app.worker`/`app.ai_service` (torch) — только ORM-сессию и
чистые хелперы справочника.
"""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import SessionLocal
from ..services import materials_service
from ..services.materials_service import normalize_lookup_key, split_authors


@dataclass
class AuthorPlan:
    """Что скрипт собирается сделать с одним материалом."""

    material_id: int
    title: str
    author_text: str
    authors: list[str] = field(default_factory=list)
    matched: list[int] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    @property
    def chosen(self) -> int | None:
        return self.matched[0] if self.matched else None


async def build_plan(session: AsyncSession, limit: int | None = None) -> list[AuthorPlan]:
    """Строит план по материалам без `teacher_id`, но с непустой подписью авторов."""
    cache = await materials_service.get_directory_cache(session)

    sql = (
        "SELECT id, title, teacher FROM materials "
        "WHERE teacher_id IS NULL AND btrim(coalesce(teacher, '')) <> '' "
        "ORDER BY id"
    )
    if limit:
        sql += f" LIMIT {int(limit)}"
    rows = (await session.execute(text(sql))).all()

    plans: list[AuthorPlan] = []
    for row in rows:
        authors = split_authors(row.teacher)
        plan = AuthorPlan(material_id=row.id, title=row.title, author_text=row.teacher)
        plan.authors = authors
        for author in authors:
            teacher_id = materials_service.match_teacher_id(cache, author, allow_first=False)
            if teacher_id is None:
                plan.missing.append(author)
            elif teacher_id not in plan.matched:
                plan.matched.append(teacher_id)
        plans.append(plan)
    return plans


def _print_plan(plans: list[AuthorPlan], cache) -> None:
    for plan in plans:
        names = ", ".join(cache.teacher_names.get(tid, str(tid)) for tid in plan.matched)
        chosen = cache.teacher_names.get(plan.chosen) if plan.chosen else "—"
        print(f"[{plan.material_id}] {plan.title[:48]!r}")
        print(f"    авторы:      {plan.author_text}")
        print(f"    найдено:     {names or '—'}")
        print(f"    без записи:  {', '.join(plan.missing) or '—'}")
        print(f"    привязать:   {chosen}")


async def _material_department_id(session: AsyncSession, material_id: int) -> int | None:
    """Кафедра предмета материала — куда заводить отсутствующего автора."""
    row = (
        await session.execute(
            text(
                "SELECT s.department_id FROM materials m "
                "JOIN subjects s ON s.id = m.subject_id WHERE m.id = :id"
            ),
            {"id": material_id},
        )
    ).first()
    return int(row[0]) if row and row[0] is not None else None


def _split_author_name(author: str) -> tuple[str, str, str]:
    """«Петербург А.И.» → (surname, full_name, normalized_name) по правилам БД."""
    full_name = " ".join(str(author).split())
    surname = normalize_lookup_key(full_name.split(" ")[0]) or full_name.lower()
    return surname[:100], full_name[:200], normalize_lookup_key(full_name)[:200]


async def _create_teacher(
    session: AsyncSession, author: str, department_id: int | None
) -> int | None:
    """Идемпотентно создаёт преподавателя (уникальность — `normalized_name`+кафедра)."""
    surname, full_name, normalized = _split_author_name(author)
    if len(surname) < 2 or not normalized:
        return None

    row = (
        await session.execute(
            text(
                """
                INSERT INTO teachers (full_name, surname, normalized_name, department_id,
                                      reviews_count, subjects_json, aliases)
                VALUES (:full_name, :surname, :normalized, :dept, 0,
                        '[]'::jsonb, '[]'::jsonb)
                ON CONFLICT DO NOTHING
                RETURNING id
                """
            ),
            {
                "full_name": full_name,
                "surname": surname,
                "normalized": normalized,
                "dept": department_id,
            },
        )
    ).first()
    if row:
        return int(row[0])

    existing = (
        await session.execute(
            text(
                "SELECT id FROM teachers WHERE normalized_name = :n "
                "AND ((department_id IS NULL AND :dept IS NULL) OR department_id = :dept) "
                "ORDER BY id LIMIT 1"
            ),
            {"n": normalized, "dept": department_id},
        )
    ).first()
    return int(existing[0]) if existing else None


async def apply_plan(
    session: AsyncSession, plans: list[AuthorPlan], *, create_missing: bool = False
) -> dict[str, int]:
    """Записывает привязки (первый найденный автор = основной)."""
    stats = {"linked": 0, "created": 0, "skipped": 0}

    for plan in plans:
        matched = list(plan.matched)
        if create_missing and plan.missing:
            department_id = await _material_department_id(session, plan.material_id)
            for author in plan.missing:
                teacher_id = await _create_teacher(session, author, department_id)
                if teacher_id is None:
                    continue
                stats["created"] += 1
                if teacher_id not in matched:
                    matched.append(teacher_id)

        if not matched:
            stats["skipped"] += 1
            continue

        result = await session.execute(
            text(
                "UPDATE materials SET teacher_id = :tid, updated_at = now() "
                "WHERE id = :id AND teacher_id IS NULL"
            ),
            {"tid": matched[0], "id": plan.material_id},
        )
        stats["linked"] += int(result.rowcount or 0)

    await session.commit()
    materials_service.reset_directory_cache()
    return stats


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Привязка авторов материалов к teachers")
    parser.add_argument("--apply", action="store_true", help="записать изменения (по умолчанию dry-run)")
    parser.add_argument(
        "--create-missing",
        action="store_true",
        help="создавать отсутствующих авторов в кафедре предмета (по умолчанию нет)",
    )
    parser.add_argument("--limit", type=int, default=None, help="ограничить число материалов")
    args = parser.parse_args(argv)

    if args.create_missing and not args.apply:
        print("--create-missing имеет смысл только вместе с --apply (сначала посмотрите dry-run).")
        return 2

    async with SessionLocal() as session:
        plans = await build_plan(session, limit=args.limit)
        if not plans:
            print("Нет материалов без teacher_id с непустой подписью авторов.")
            return 0

        cache = await materials_service.get_directory_cache(session)
        _print_plan(plans, cache)

        ready = [plan for plan in plans if plan.chosen]
        print(
            f"\nВ плане: {len(plans)}; можно привязать: {len(ready)}; "
            f"нет кандидатов: {len(plans) - len(ready)}"
        )

        if not args.apply:
            print("DRY-RUN: изменения не записаны. Для записи запустите с --apply.")
            return 0

        stats = await apply_plan(session, plans, create_missing=args.create_missing)
        print(f"Применено: {stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))


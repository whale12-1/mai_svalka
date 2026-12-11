"""Строгая сверка подписи автора со справочником `teachers` (P0-2 аудита).

Для студенческих архивов (`anonymous-source`) подпись автора НЕ публикуется,
если она не подтверждена точным совпадением: **фамилия + первая буква имени**
(+ отчество, если оно есть в подписи). Так «Никулин С.П.» не склеивается с
«Никулин Сергей Александрович» (С.П. ≠ С.А.), а мусор вроде «Оценка:» отсекается.

Модуль чистый (stdlib + SQLAlchemy), без torch: его можно вызывать из скриптов
очистки БД и из `routers/ingest.py`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

#: «С.П.», «Е.», «Д.Е.»
_INITIALS_RE = re.compile(r"^[А-ЯЁA-Z]\.(?:[А-ЯЁA-Z]\.?)?$")
#: Фамилия/имя/отчество: заглавная + строчные, допускаем дефис.
_WORD_RE = re.compile(r"^[А-ЯЁA-Z][а-яёa-z\-]{1,30}$")
#: Одиночная заглавная буква — инициал без точки («Кузнецова Е. В» после rstrip).
_SINGLE_LETTER_RE = re.compile(r"^[А-ЯЁA-Z]$")


@dataclass(frozen=True)
class AuthorIdentity:
    """Разобранная подпись: фамилия + имя и отчество.

    Имя/отчество хранятся как полное слово («дмитрий»), если оно было в подписи,
    либо как одна буква («д») для инициалов. Это важно: «Иванов Дмитрий
    Анатольевич» и «Иванов Дмитрий Алексеевич» — РАЗНЫЕ люди, сравнивать только
    первые буквы нельзя (аудит 11.12.2026, P0-2).
    """

    surname: str
    name: str
    patronymic: str | None = None


def _norm(value: str) -> str:
    return value.strip().lower().replace("ё", "е")


def _part_matches(candidate: str | None, teacher: str | None) -> bool:
    """Совпадение части ФИО: полное слово — точно, инициал — по первой букве."""
    if not candidate or not teacher:
        return True
    if len(candidate) == 1 or len(teacher) == 1:
        return candidate[0] == teacher[0]
    return candidate == teacher


def same_person(left: AuthorIdentity | None, right: AuthorIdentity | None) -> bool:
    """Одна и та же персона: фамилия + имя (+ отчество, если известно)."""
    if left is None or right is None:
        return False
    if left.surname != right.surname:
        return False
    if not _part_matches(left.name, right.name):
        return False
    return _part_matches(left.patronymic, right.patronymic)


def parse_author(value: str | None) -> AuthorIdentity | None:
    """«Никулин С.П.» / «Иванов Дмитрий Анатольевич» / «Д.Е. Ильвохин» → AuthorIdentity.

    Возвращает `None`, если строка не похожа на ФИО (в том числе «Оценка:»).
    """
    raw = str(value or "").strip().rstrip(".")
    if not raw or len(raw) > 80:
        return None

    tokens = [token for token in re.split(r"[\s,]+", raw) if token]
    if len(tokens) < 2:
        return None

    initials: list[str] = []
    words: list[str] = []
    for token in tokens:
        cleaned = token.strip(".,;:")
        if not cleaned:
            continue
        if _INITIALS_RE.match(token) or _SINGLE_LETTER_RE.match(cleaned):
            initials.extend(char for char in cleaned if char.isalpha())
            continue
        if _WORD_RE.match(cleaned):
            words.append(cleaned)
            continue
        # «Оценка:», «гр.», «№123» и прочий мусор титульника — не ФИО.
        return None

    if not words:
        return None
    surname = words[0]

    if initials:
        name = initials[0]
        patronymic = initials[1] if len(initials) > 1 else None
    else:
        if len(words) < 2:
            return None
        name = words[1]
        patronymic = words[2] if len(words) > 2 else None

    return AuthorIdentity(
        surname=_norm(surname),
        name=_norm(name),
        patronymic=_norm(patronymic) if patronymic else None,
    )


async def verify_author(db: AsyncSession, value: str | None) -> tuple[str, int] | None:
    """Подтверждённая подпись: `(каноническое ФИО из справочника, teacher_id)`.

    `None` — подпись не подтверждена (или это не ФИО): публиковать её нельзя.
    """
    identity = parse_author(value)
    if identity is None:
        return None

    rows = (
        await db.execute(
            text(
                "SELECT id, full_name, surname FROM teachers "
                "WHERE lower(replace(coalesce(surname, ''), 'ё', 'е')) = :surname "
                "ORDER BY id LIMIT 25"
            ),
            {"surname": identity.surname},
        )
    ).all()

    for row in rows:
        parsed = parse_author(row.full_name)
        if parsed is None:
            continue
        # Полное сравнение: фамилия + имя + отчество (инициалы — по первой букве).
        # «Иванов Дмитрий Анатольевич» НЕ склеивается с «Иванов Дмитрий Алексеевич».
        if same_person(identity, parsed):
            return str(row.full_name), int(row.id)

    return None


__all__ = ["AuthorIdentity", "parse_author", "same_person", "verify_author"]

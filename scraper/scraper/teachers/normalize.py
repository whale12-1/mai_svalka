"""Нормализация ФИО: фамилия, инициалы, ключ сопоставления."""
from __future__ import annotations

import re
from dataclasses import dataclass

TITLES = (
    "к.т.н.", "к.ф.-м.н.", "к.ф.н.", "к.э.н.", "д.т.н.", "д.ф.-м.н.", "д.ф.н.",
    "кандидат наук", "доктор наук", "доцент", "профессор", "ст. преподаватель",
    "старший преподаватель", "ассистент", "ph.d.", "phd",
)

_NON_LETTERS = re.compile(r"[^а-яa-z\-]")
_SPACES = re.compile(r"\s+")


@dataclass(slots=True)
class NameParts:
    full_name: str
    surname: str
    initials: str
    normalized_name: str


def normalize_fio(raw: str) -> NameParts | None:
    """«Чечеков А.Б.» / «Чечеков Александр Борисович» → ('чечеков', 'аб')."""
    original = (raw or "").strip()
    if not original:
        return None

    text = original.lower().replace("ё", "е")
    for title in TITLES:
        text = text.replace(title, " ")
    text = text.replace(".", " ")
    text = _SPACES.sub(" ", text).strip()

    tokens = [_NON_LETTERS.sub("", token) for token in text.split(" ")]
    tokens = [token for token in tokens if len(token) >= 1]
    if not tokens:
        return None

    surname = tokens[0]
    if len(surname) < 2:
        return None

    rest = tokens[1:]
    if len(rest) >= 2:
        initials = f"{rest[0][0]}{rest[1][0]}"
    elif len(rest) == 1:
        initials = rest[0][0]
    else:
        initials = ""

    normalized = f"{surname} {initials}".strip()
    full_name = _clean_full_name(original)
    return NameParts(
        full_name=full_name,
        surname=surname,
        initials=initials,
        normalized_name=normalized,
    )


def _clean_full_name(raw: str) -> str:
    text = raw.replace("ё", "е")
    lowered = text.lower()
    for title in TITLES:
        index = lowered.find(title)
        if index >= 0:
            text = text[:index] + text[index + len(title) :]
            lowered = text.lower()
    text = _SPACES.sub(" ", text).strip(" ,;-")
    return text[:200] or "Без имени"


def guess_department_code(raw: str | None) -> str | None:
    """Извлекает код кафедры из произвольной строки («кафедра 304» → '304')."""
    if not raw:
        return None
    match = re.search(r"(?:кафедра\s*№?\s*)?([0-9]{2,3}[А-Яа-я]?|И-\d{1,2})", raw, re.IGNORECASE)
    if match:
        return match.group(1).upper()
    return None

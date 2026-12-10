"""Парсинг дат из отзывов (русские форматы, ISO и «только год»)."""
from __future__ import annotations

import re
from datetime import date

MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6,
    "июля": 7, "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}

_NUMERIC = re.compile(r"(\d{1,2})[./](\d{1,2})[./](\d{2,4})")
_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_TEXTUAL = re.compile(r"(\d{1,2})\s+([а-яё]+)\s+(\d{4})", re.IGNORECASE)
# «2020 г.», «весна 2007» — сайты отзывов часто публикуют только год.
_YEAR_ONLY = re.compile(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)")


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    text = str(value).strip()

    match = _ISO.search(text)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None

    match = _NUMERIC.search(text)
    if match:
        day, month, year = (int(match.group(i)) for i in (1, 2, 3))
        if year < 100:
            year += 2000
        try:
            return date(year, month, day)
        except ValueError:
            return None

    match = _TEXTUAL.search(text)
    if match:
        month = MONTHS.get(match.group(2).lower())
        if month:
            try:
                return date(int(match.group(3)), month, int(match.group(1)))
            except ValueError:
                return None

    # Точная дата неизвестна: берём 1 января, чтобы отзыв всё равно попал
    # в хронологию (сортировка «свежие сверху» работает по году).
    match = _YEAR_ONLY.search(text)
    if match:
        try:
            return date(int(match.group(1)), 1, 1)
        except ValueError:
            return None
    return None
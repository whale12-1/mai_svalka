"""Дедупликация: стабильность review_hash и учёт даты."""
from datetime import date

from scraper.teachers.stats import average_rating, review_hash


def test_review_hash_is_stable():
    first = review_hash(
        source_url="https://reviews.example/teachers/1",
        teacher_name="Чечиков А.Б.",
        text="Строгий, но справедливый",
        review_date=date(2024, 3, 12),
    )
    second = review_hash(
        source_url="https://reviews.example/teachers/1",
        teacher_name="чечиков а.б.",
        text="  Строгий, но справедливый  ",
        review_date=date(2024, 3, 12),
    )
    assert first == second
    assert len(first) == 64


def test_review_hash_differs_by_text():
    base = dict(source_url="https://x/1", teacher_name="Иванов И.И.", review_date=None)
    assert review_hash(text="первый", **base) != review_hash(text="второй", **base)


def test_average_rating_ignores_missing():
    assert average_rating([{"rating": 5}, {"rating": None}, {"rating": 3}]) == 4.0
    assert average_rating([{"rating": None}]) is None

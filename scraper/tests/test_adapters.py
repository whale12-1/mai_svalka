"""Адаптеры: извлечение отзывов и файлов из локальных фикстур."""
from pathlib import Path

from bs4 import BeautifulSoup

from scraper.adapters.teacher_reviews import TeacherReviewsAdapter
from scraper.adapters.universal import UniversalWebAdapter
from scraper.settings import get_settings

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "demo_site"


def _html(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_teacher_reviews_adapter_extracts_reviews():
    source = {
        "id": 1,
        "name": "demo",
        "base_url": "http://127.0.0.1:8123/",
        "adapter_name": "teacher_reviews",
        "allowed_domains": ["127.0.0.1"],
        "config_json": {
            "list_urls": ["http://127.0.0.1:8123/teachers.html"],
            "selectors": {
                "review_container": ".review-item",
                "teacher_name": ".teacher-name",
                "rating": ".rating",
                "date": "time[datetime]",
                "text": ".review-text",
                "subject": ".subject",
                "department": ".department",
            },
        },
    }
    adapter = TeacherReviewsAdapter(source, get_settings())
    soup = BeautifulSoup(_html("teachers.html"), "lxml")

    reviews = adapter.extract_reviews(soup, "http://127.0.0.1:8123/teachers.html")

    assert len(reviews) == 3
    first = reviews[0]
    assert first.teacher_name == "Чечеков А.Б."
    assert first.rating == 4.5
    assert first.review_date is not None
    assert first.review_date.year == 2024
    assert first.department_code == "304"
    assert "SQL" in first.text
    assert {r.teacher_name.split()[0] for r in reviews} == {"Чечеков", "Зверев"}


def test_teacher_reviews_adapter_missing_selectors_is_safe():
    source = {
        "id": 2,
        "name": "demo2",
        "base_url": "http://127.0.0.1:8123/",
        "adapter_name": "teacher_reviews",
        "allowed_domains": ["127.0.0.1"],
        "config_json": {"selectors": {"review_container": ".nothing-here"}},
    }
    adapter = TeacherReviewsAdapter(source, get_settings())
    soup = BeautifulSoup(_html("index.html"), "lxml")
    assert adapter.extract_reviews(soup, "http://127.0.0.1:8123/") == []


def test_universal_adapter_extracts_files_and_filters_links():
    source = {
        "id": 3,
        "name": "demo3",
        "base_url": "http://127.0.0.1:8123/",
        "adapter_name": "universal",
        "allowed_domains": ["127.0.0.1"],
        "config_json": {"save_articles": False},
    }
    adapter = UniversalWebAdapter(source, get_settings())
    soup = BeautifulSoup(_html("materials.html"), "lxml")

    class _Page:
        final_url = "http://127.0.0.1:8123/materials.html"
        title = "Материалы кафедры 806"
        soup = None

    page = _Page()
    page.soup = soup
    parsed = adapter.parse(page, "x" * 800)

    file_urls = {candidate.url for candidate in parsed.files}
    assert "http://127.0.0.1:8123/demo-material.txt" in file_urls
    # якорь #part2 канонизируется в тот же URL — дублей быть не должно
    assert len(file_urls) == 2
    assert all(adapter.should_follow(url) for url, _ in parsed.links)

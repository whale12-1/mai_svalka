"""Доверенные официальные домены: пониженный порог авто-одобрения файлов.

Файлы с `mai.ru` / `institutes.mai.ru` заведомо официальные, поэтому порог
автопубликации ниже (`SCRAPER_AUTO_APPROVE_CONFIDENCE_OFFICIAL`, по умолчанию 0.6).
Требования `is_educational` и `material_type != 'другое'` остаются обязательными.
"""
from dataclasses import replace

from scraper.ai.classifier import (
    SubjectMatcher,
    auto_approve_threshold,
    classify_material,
    is_trusted_domain,
)
from scraper.settings import get_settings

TRUSTED = ("mai.ru", "institutes.mai.ru")
SUBJECTS = [{"id": 1, "canonical_name": "Математический анализ", "aliases": ["матан"]}]

CLASSIFICATION = {
    "is_educational": True,
    "confidence": 0.62,
    "material_type": "методичка",
    "canonical_subject": "Математический анализ",
    "new_subject_suggestion": None,
    "course": 1,
    "institute_number": 8,
    "teacher_name": None,
    "clean_title": "Учебное пособие по матанализу",
}


class _FakeAI:
    """LLM-заглушка: возвращает заранее заданный JSON (без сети)."""

    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def complete_json(self, system: str, user: str, *, stub=None, retries: int = 3) -> dict:
        return dict(self.payload)


def _settings(**overrides):
    base = replace(
        get_settings(),
        llm_provider="stub",
        auto_approve_confidence=0.75,
        auto_approve_confidence_official=0.6,
        trusted_domains=TRUSTED,
    )
    return replace(base, **overrides) if overrides else base


def _classify(url: str, payload: dict | None = None) -> dict:
    return classify_material(
        _FakeAI(payload or CLASSIFICATION),
        _settings(),
        SubjectMatcher(SUBJECTS),
        url=url,
        page_title="Учебные пособия",
        anchor_text="Скачать",
        filename="posobie.pdf",
        mime="application/pdf",
        size_bytes=1024 * 1024,
        page_markdown="Учебное пособие для студентов.",
    )


def test_is_trusted_domain() -> None:
    assert is_trusted_domain("https://mai.ru/upload/iblock/b90/x.pdf", TRUSTED)
    assert is_trusted_domain("https://institutes.mai.ru/control/307-library/", TRUSTED)
    assert is_trusted_domain("https://MAI.RU/x.pdf", TRUSTED)
    # поддомены официального домена тоже доверенные (files.mai.ru — файловый хост МАИ)
    assert is_trusted_domain("https://files.mai.ru/site/unit/x.pdf", TRUSTED)
    # похожие, но чужие домены — нет
    assert not is_trusted_domain("https://evil-mai.ru/x.pdf", TRUSTED)
    assert not is_trusted_domain("https://mai.ru.example.org/x.pdf", TRUSTED)
    assert not is_trusted_domain("", TRUSTED)


def test_threshold_lower_for_official_domains() -> None:
    settings = _settings()
    assert auto_approve_threshold(settings, "https://mai.ru/upload/x.pdf") == 0.6
    assert auto_approve_threshold(settings, "https://example.org/x.pdf") == 0.75


def test_trusted_domain_auto_approves_mid_confidence() -> None:
    """0.62 < 0.75 (общий порог), но ≥ 0.6 (официальный домен) → публикуем."""
    official = _classify("https://mai.ru/upload/iblock/b90/posobie.pdf")
    assert official["auto_approve"] is True
    assert official["auto_approve_threshold"] == 0.6

    foreign = _classify("https://random.example.org/posobie.pdf")
    assert foreign["auto_approve"] is False
    assert foreign["auto_approve_threshold"] == 0.75


def test_trusted_domain_does_not_bypass_filters() -> None:
    """Пониженный порог не отменяет `is_educational` и запрет типа «другое»."""
    not_educational = _classify(
        "https://mai.ru/upload/iblock/b90/news.pdf",
        {**CLASSIFICATION, "is_educational": False, "confidence": 0.99},
    )
    assert not_educational["auto_approve"] is False

    other_type = _classify(
        "https://mai.ru/upload/iblock/b90/other.pdf",
        {**CLASSIFICATION, "material_type": "другое", "confidence": 0.99},
    )
    assert other_type["auto_approve"] is False

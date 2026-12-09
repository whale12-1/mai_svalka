"""Pydantic-схемы строгих JSON-ответов GigaChat + мягкая нормализация."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

import difflib


def _repair_keys(data, expected: list[str]):
    """Чинит имена ключей от LLM: кириллические гомоглифы, опечатки.

    Пример реального поведения GigaChat: `ai_assистant_instructions`
    (часть букв кириллицей) вместо `ai_assistant_instructions`.
    """
    if not isinstance(data, dict):
        return data
    fixed: dict = {}
    for key, value in data.items():
        lowered = str(key).strip().lower()
        if lowered in expected:
            fixed[lowered] = value
            continue
        matches = difflib.get_close_matches(lowered, expected, n=1, cutoff=0.72)
        fixed[matches[0] if matches else key] = value
    return fixed

MaterialType = Literal[
    "конспект", "контрольная", "лаба", "типовик", "билеты", "методичка",
    "дз", "курсовая", "другое",
]
TeachingStyle = Literal[
    "старая классическая школа", "строгий теоретик", "практик", "лояльный", "смешанный"
]

MATERIAL_TYPE_TO_DB = {
    "конспект": "lecture",
    "контрольная": "test",
    "лаба": "lab",
    "типовик": "test",
    "билеты": "exam",
    "методичка": "other",
    # ДЗ — отдельного типа в materials нет, кладём в other;
    # курсовая ближе всего к report («Отчёт» в UI).
    "дз": "other",
    "курсовая": "report",
    "другое": "other",
}


class MaterialClassification(BaseModel):
    """Ответ ИИ-классификатора учебных материалов."""

    is_educational: bool = False
    confidence: float = Field(default=0.0, ge=0, le=1)
    material_type: MaterialType = "другое"
    canonical_subject: str = "new_subject"
    new_subject_suggestion: str | None = None
    course: int | None = Field(default=None, ge=1, le=6)
    institute_number: int | None = Field(default=None, ge=1, le=12)
    teacher_name: str | None = None
    clean_title: str = Field(default="Без названия", min_length=1, max_length=200)

    @field_validator("is_educational", mode="before")
    @classmethod
    def _to_bool(cls, value):
        if isinstance(value, str):
            return value.strip().lower() in {"true", "1", "да", "yes"}
        return bool(value)

    @model_validator(mode="before")
    @classmethod
    def _repair_field_names(cls, data):
        return _repair_keys(
            data,
            [
                "is_educational", "confidence", "material_type", "canonical_subject",
                "new_subject_suggestion", "course", "institute_number", "teacher_name",
                "clean_title",
            ],
        )

    @field_validator("confidence", mode="before")
    @classmethod
    def _clamp_confidence(cls, value):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return 0.0
        return max(0.0, min(1.0, number))

    @field_validator("material_type", mode="before")
    @classmethod
    def _normalize_material_type(cls, value):
        text = str(value or "").strip().lower()
        aliases = {
            "конспект": "конспект", "лекция": "конспект", "лекции": "конспект",
            "контрольная": "контрольная", "кр": "контрольная",
            "лаба": "лаба", "лабораторная": "лаба", "лаб": "лаба",
            "типовик": "типовик", "типовой расчёт": "типовик", "типовой расчет": "типовик",
            "билеты": "билеты", "экзамен": "билеты",
            "методичка": "методичка", "пособие": "методичка",
            "дз": "дз", "домашнее задание": "дз", "домашняя работа": "дз", "домашка": "дз",
            "курсовая": "курсовая", "курсовая работа": "курсовая",
            "курсовой проект": "курсовая", "курсовик": "курсовая",
        }
        return aliases.get(text, "другое")

    @field_validator("clean_title", mode="before")
    @classmethod
    def _clean_title(cls, value):
        text = str(value or "").strip().replace("\n", " ")
        return (text or "Без названия")[:200]

    @field_validator("course", mode="before")
    @classmethod
    def _course_or_none(cls, value):
        try:
            number = int(str(value).strip())
        except (TypeError, ValueError):
            return None
        return number if 1 <= number <= 6 else None

    @field_validator("institute_number", mode="before")
    @classmethod
    def _institute_or_none(cls, value):
        try:
            number = int(str(value).strip())
        except (TypeError, ValueError):
            return None
        return number if 1 <= number <= 12 else None


class TeacherProfileLLM(BaseModel):
    """Ответ ИИ-профилировщика преподавателя."""

    teaching_style: TeachingStyle = "смешанный"
    strictness_score: float = Field(default=3.0, ge=1, le=5)
    requirements_summary: str = Field(default="", max_length=1200)
    exam_tips: str = Field(default="", max_length=1200)
    ai_assistant_instructions: list[str] = Field(default_factory=list, max_length=6)
    confidence: float = Field(default=0.5, ge=0, le=1)

    @model_validator(mode="before")
    @classmethod
    def _repair_field_names(cls, data):
        return _repair_keys(
            data,
            [
                "teaching_style", "strictness_score", "requirements_summary",
                "exam_tips", "ai_assistant_instructions", "confidence",
            ],
        )

    @field_validator("teaching_style", mode="before")
    @classmethod
    def _normalize_style(cls, value):
        text = str(value or "").strip().lower()
        allowed = {
            "старая классическая школа", "строгий теоретик", "практик",
            "лояльный", "смешанный",
        }
        if text in allowed:
            return text
        if "классич" in text:
            return "старая классическая школа"
        if "строг" in text or "теорет" in text:
            return "строгий теоретик"
        if "практ" in text:
            return "практик"
        if "лояльн" in text or "добр" in text or "мягк" in text:
            return "лояльный"
        return "смешанный"

    @field_validator("strictness_score", mode="before")
    @classmethod
    def _clamp_strictness(cls, value):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return 3.0
        return max(1.0, min(5.0, number))

    @field_validator("ai_assistant_instructions", mode="before")
    @classmethod
    def _normalize_instructions(cls, value):
        if isinstance(value, str):
            items = [line.strip(" -•\t") for line in value.splitlines()]
        elif isinstance(value, (list, tuple)):
            items = [str(item).strip(" -•\t") for item in value]
        else:
            items = []
        return [item[:220] for item in items if len(item) >= 5][:4]

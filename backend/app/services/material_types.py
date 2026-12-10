"""Справочник типов учебных материалов (значения `materials.type`).

Единый источник правды для backend: валидация параметров API, ярлыки вкладок
дерева знаний и нормализация «человеческих» названий (бот, LLM, пользователь).

Типы `homework` («ДЗ») и `coursework` («Курсовая») добавлены Фазой 2; старые
`lecture|lab|test|exam|report|other` сохранены без изменений.
"""
from __future__ import annotations

# Порядок словаря = порядок вкладок в карточке преподавателя.
MATERIAL_TYPE_LABELS: dict[str, str] = {
    "lecture": "Лекции",
    "lab": "Лабы",
    "test": "Тесты",
    "exam": "Экзамены",
    "report": "Отчёты",
    "homework": "ДЗ",
    "coursework": "Курсовые",
    "other": "Другое",
}

MATERIAL_TYPES: tuple[str, ...] = tuple(MATERIAL_TYPE_LABELS)
DEFAULT_MATERIAL_TYPE = "other"

# Русские/английские синонимы → каноническое значение `materials.type`.
TYPE_ALIASES: dict[str, str] = {
    "лекция": "lecture",
    "лекции": "lecture",
    "конспект": "lecture",
    "lectures": "lecture",
    "лаба": "lab",
    "лабы": "lab",
    "лабораторная": "lab",
    "лабораторные": "lab",
    "laboratory": "lab",
    "тест": "test",
    "тесты": "test",
    "контрольная": "test",
    "кр": "test",
    "типовик": "test",
    "типовой расчет": "test",
    "типовой расчёт": "test",
    "экзамен": "exam",
    "экзамены": "exam",
    "билеты": "exam",
    "отчет": "report",
    "отчёт": "report",
    "отчёты": "report",
    "реферат": "report",
    "дз": "homework",
    "домашка": "homework",
    "домашнее задание": "homework",
    "домашняя работа": "homework",
    "домашние задания": "homework",
    "homework": "homework",
    "курсовая": "coursework",
    "курсовые": "coursework",
    "курсовик": "coursework",
    "курсовая работа": "coursework",
    "курсовой проект": "coursework",
    "coursework": "coursework",
    "другое": "other",
    "прочее": "other",
    "other": "other",
}


def normalize_material_type(value: str | None) -> str | None:
    """Приводит значение к каноническому типу.

    Возвращает `None`, если значение пустое или неизвестно (чтобы вызывающая
    сторона могла вернуть 400/проигнорировать параметр, а не молча подменить его).
    """
    if value is None:
        return None
    text = str(value).strip().lower().replace("ё", "е")
    if not text:
        return None
    if text in MATERIAL_TYPE_LABELS:
        return text
    return TYPE_ALIASES.get(text)


def is_valid_material_type(value: str) -> bool:
    return normalize_material_type(value) is not None


def type_label(value: str | None) -> str:
    """Русский ярлык вкладки; неизвестный тип не теряется, а показывается как есть."""
    if not value:
        return MATERIAL_TYPE_LABELS[DEFAULT_MATERIAL_TYPE]
    canonical = normalize_material_type(value)
    if canonical:
        return MATERIAL_TYPE_LABELS[canonical]
    return str(value).strip().capitalize()

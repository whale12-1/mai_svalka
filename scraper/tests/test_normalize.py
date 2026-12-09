"""Нормализация ФИО: пунктуация, инициалы, ё/е, титулы."""
from scraper.teachers.normalize import guess_department_code, normalize_fio


def test_full_name_with_patronymic():
    parts = normalize_fio("Чечиков Александр Борисович")
    assert parts is not None
    assert parts.surname == "чечиков"
    assert parts.initials == "аб"
    assert parts.normalized_name == "чечиков аб"


def test_initials_short_form():
    parts = normalize_fio("Чечиков А.Б.")
    assert parts.normalized_name == "чечиков аб"


def test_initials_with_spaces_and_case():
    parts = normalize_fio("  ЧЕЧИКОВ А. Б.  ")
    assert parts.surname == "чечиков"
    assert parts.initials == "аб"


def test_surname_only():
    parts = normalize_fio("Чечиков")
    assert parts.surname == "чечиков"
    assert parts.initials == ""
    assert parts.normalized_name == "чечиков"


def test_yo_normalization_and_titles():
    parts = normalize_fio("Доцент Зверев Д.А.")
    assert parts.surname == "зверев"
    assert parts.initials == "да"

    parts_yo = normalize_fio("Королёв И.И.")
    assert parts_yo.surname == "королев"


def test_hyphenated_surname():
    parts = normalize_fio("Петров-Водкин К.С.")
    assert parts.surname == "петров-водкин"
    assert parts.initials == "кс"


def test_invalid_input():
    assert normalize_fio("") is None
    assert normalize_fio("   ") is None


def test_department_code_guess():
    assert guess_department_code("кафедра 304") == "304"
    assert guess_department_code("Кафедра И-11") == "И-11"
    assert guess_department_code("нет кода") is None

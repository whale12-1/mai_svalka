"""Тесты слоя конфиденциальности backend — без torch, БД и сети.

Запуск: `docker compose exec backend python -m tests.test_privacy`

Проверяем:
* строки авторства студента затираются, строки преподавателя сохраняются;
* email/телефоны/Telegram/VK/GitHub и шифры групп вычищаются;
* служебный тег `anonymous-source` не попадает в публичные ответы API;
* `contains_pii` действительно видит ПДн (по нему строится диагностика).
"""
import sys

from app.services import privacy
from app.services.privacy import (
    ANONYMOUS_TAG,
    REDACTED,
    contains_pii,
    is_anonymous_material,
    public_tags,
    sanitize_text,
)


def check_student_lines_redacted() -> bool:
    text = (
        "Лабораторная работа №3\n"
        "Выполнил: Иванов И.И., гр. М8О-211Б-23\n"
        "Проверил: проф. Петров П.П.\n"
        "Группа: М8О-211Б-23\n"
        "Студенческий билет: 1234567\n"
        "Полезный текст работы.\n"
    )
    cleaned = sanitize_text(text)
    return (
        "Иванов" not in cleaned
        and "М8О-211Б-23" not in cleaned
        and "1234567" not in cleaned
        and REDACTED in cleaned
        and "Проверил: проф. Петров П.П." in cleaned
        and "Полезный текст работы." in cleaned
    )


def check_contacts_removed() -> bool:
    text = (
        "Пиши: student123@example.com, тел. +7 (999) 123-45-67, @student123, "
        "https://vk.com/student123, https://github.com/student123/labs"
    )
    cleaned = sanitize_text(text)
    fragments = (
        "student123@example.com",
        "123-45-67",
        "@student123",
        "vk.com/student123",
        "github.com/student123",
    )
    return all(fragment not in cleaned for fragment in fragments)


def check_owner_login_removed() -> bool:
    cleaned = sanitize_text(
        "Автор vitosotdihaet, репозиторий mai-fundinf-labs",
        owner_login="vitosotdihaet",
        repo_name="mai-fundinf-labs",
    )
    return "vitosotdihaet" not in cleaned.lower() and "mai-fundinf-labs" not in cleaned.lower()


def check_public_tags_hides_internal() -> bool:
    tags = ["scraper", ANONYMOUS_TAG, "auto-collected"]
    return public_tags(tags) == ["scraper", "auto-collected"]


def check_anonymous_flag() -> bool:
    return (
        is_anonymous_material(["scraper", ANONYMOUS_TAG]) is True
        and is_anonymous_material(["scraper"]) is False
        and is_anonymous_material(None) is False
    )


def check_contains_pii() -> bool:
    return (
        contains_pii("почта student123@example.com") is True
        and contains_pii("группа М8О-211Б-23") is True
        and contains_pii("Обычный текст конспекта без данных") is False
    )


def check_empty_input() -> bool:
    return sanitize_text("") == "" and sanitize_text(None) == ""


def main() -> int:
    results = {
        "student_lines": check_student_lines_redacted(),
        "contacts": check_contacts_removed(),
        "owner_login": check_owner_login_removed(),
        "public_tags": check_public_tags_hides_internal(),
        "anonymous_flag": check_anonymous_flag(),
        "contains_pii": check_contains_pii(),
        "empty": check_empty_input(),
    }
    for name, passed in results.items():
        print(f"{'OK  ' if passed else 'FAIL'} {name}")
    if "torch" in sys.modules:
        print("FAIL: тест не должен тянуть torch")
        results["no_torch"] = False
    ok = all(results.values())
    print(f"ИТОГ: {'OK' if ok else 'FAIL'} ({len(results)} проверок)")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())

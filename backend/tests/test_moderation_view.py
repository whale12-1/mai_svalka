"""Автономная проверка карточек модерации Telegram (без torch, БД и aiogram).

Запуск: `python -m tests.test_moderation_view` (как остальные автономные тесты backend).
"""
from app.services.moderation_view import (
    MAX_CALLBACK_BYTES,
    callback_data,
    format_card,
    human_type,
    moderation_keyboard,
    parse_callback,
    subject_keyboard,
    teacher_keyboard,
)

ITEM = {
    "id": 42,
    "title": "Конспект лекций по матану",
    "filename": "konspekt.pdf",
    "file_size": 3 * 1024 * 1024,
    "ai_confidence": 0.62,
    "ai_classification": {
        "is_educational": True,
        "confidence": 0.62,
        "canonical_subject": "new_subject",
        "teacher_name": None,
        "db_type": "lecture",
    },
    "payload_json": {
        "staging_path": "incoming/ab/abcdef-konspekt.pdf",
        "page_count": 4,
        "chat_title": "МАИ · 3 курс",
        "source_link": "https://t.me/mai_chat/123",
    },
    "moderation_note": "AI confidence 0.62 — нужна проверка",
    "source_name": "МАИ · 3 курс",
    "url": "https://t.me/mai_chat/123",
}


def test_callback_roundtrip_and_length():
    payload = callback_data("approve", 42)
    assert payload == "tgmod:approve:42"
    assert parse_callback(payload) == ("approve", 42, "")

    with_extra = callback_data("subject_set", 42, "7")
    assert parse_callback(with_extra) == ("subject_set", 42, "7")

    for action in ("approve", "reject", "subject", "teacher", "subject_set", "teacher_set", "skip_teacher"):
        assert parse_callback(callback_data(action, 99999, "12345")) is not None
        for extra in ("", "12345"):
            size = len(callback_data(action, 99999, extra).encode("utf-8"))
            assert size <= MAX_CALLBACK_BYTES, (action, extra, size)


def test_parse_rejects_foreign_payloads():
    assert parse_callback("") is None
    assert parse_callback("approve:42") is None
    assert parse_callback("tgmod:approve") is None
    assert parse_callback("tgmod:approve:not-an-id") is None
    assert parse_callback("other:approve:42") is None


def test_keyboard_has_three_required_actions():
    rows = moderation_keyboard(42)
    actions = [parse_callback(button["callback_data"])[0] for row in rows for button in row]
    assert actions == ["approve", "subject", "teacher", "reject"]

    texts = " ".join(button["text"] for row in rows for button in row)
    assert "Одобрить" in texts and "Отклонить" in texts and "Уточнить" in texts


def test_subject_and_teacher_keyboards():
    subjects = [
        {"id": 1, "canonical_name": "Математический анализ"},
        {"id": 2, "canonical_name": "Физика"},
    ]
    rows = subject_keyboard(42, subjects)
    callbacks = [button["callback_data"] for row in rows for button in row]
    assert "tgmod:subject_set:42:1" in callbacks
    assert any(parse_callback(item)[0] == "approve" for item in callbacks)

    teachers = [{"id": 26, "full_name": "Афонин Александр Анатольевич"}]
    teacher_rows = teacher_keyboard(42, teachers)
    teacher_callbacks = [button["callback_data"] for row in teacher_rows for button in row]
    assert "tgmod:teacher_set:42:26" in teacher_callbacks
    assert any(parse_callback(item)[0] == "skip_teacher" for item in teacher_callbacks)


def test_card_contains_moderation_facts():
    card = format_card(ITEM)
    assert "МАИ · 3 курс" in card
    assert "Конспект лекций по матану" in card
    assert "лекция" in card
    assert "0.62" in card
    assert "3.0 МБ" in card
    assert "Страниц в PDF: 4" in card
    assert "https://t.me/mai_chat/123" in card
    assert len(card) <= 3600


def test_card_uses_manual_override():
    item = dict(ITEM)
    item["ai_classification"] = {
        **ITEM["ai_classification"],
        "manual_override": {"discipline": "Физика", "teacher": "Афонин А.А.", "db_type": "lab"},
    }
    card = format_card(item)
    assert "Физика" in card
    assert "Афонин А.А." in card
    assert "лабораторная" in card


def test_card_survives_broken_payload():
    card = format_card({"id": 1, "payload_json": "не словарь", "ai_classification": None})
    assert "Без названия" in card
    assert "Уверенность ИИ" in card


def test_human_type_mapping():
    assert human_type("homework") == "домашнее задание"
    assert human_type("coursework") == "курсовая"
    assert human_type(None) == "другое"
    assert human_type("unknown-type") == "unknown-type"


def main() -> int:
    checks = [
        test_callback_roundtrip_and_length,
        test_parse_rejects_foreign_payloads,
        test_keyboard_has_three_required_actions,
        test_subject_and_teacher_keyboards,
        test_card_contains_moderation_facts,
        test_card_uses_manual_override,
        test_card_survives_broken_payload,
        test_human_type_mapping,
    ]
    for check in checks:
        check()
        print(f"OK  {check.__name__}")
    print(f"ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ ({len(checks)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Страж антибана: в пакете `tg` не должно быть «пишущих» вызовов Telethon.

Проверка статическая (по исходникам), поэтому работает без TG_API_ID и без сети.
Любой исходящий вызов от имени юзербота — блокер: аккаунт должен оставаться
строго read-only (никаких сообщений, реакций, вступлений в чаты).
"""
from pathlib import Path

TG_DIR = Path(__file__).resolve().parent.parent / "scraper" / "tg"

# Пишущие/социальные операции Telethon.
FORBIDDEN = (
    ".send_message(",
    ".send_file(",
    ".send_document(",
    ".send_reaction(",
    ".forward_messages(",
    ".edit_message(",
    ".delete_messages(",
    "joinchannel",
    "send_read_acknowledge",
    "invite_to_channel",
    "add_chat_user",
    "sign_in(",
    "startbot",
)

# Telethon разрешён только в адаптере и (лениво) в коллекторе.
TELEGRAM_ALLOWED_MODULES = {"telethon.py", "collector.py"}


def _sources() -> dict[str, str]:
    return {
        path.name: path.read_text(encoding="utf-8").lower()
        for path in TG_DIR.rglob("*.py")
    }


def test_no_write_calls_in_tg_package():
    problems = []
    for name, text in _sources().items():
        for pattern in FORBIDDEN:
            if pattern in text:
                problems.append(f"{name}: {pattern}")
    assert not problems, "запрещённые вызовы в tg-пакете: " + ", ".join(problems)


def test_telethon_is_imported_only_in_adapter_and_collector():
    problems = [
        name
        for name, text in _sources().items()
        if name not in TELEGRAM_ALLOWED_MODULES and "from telethon" in text
    ]
    assert not problems, f"Telethon импортируется вне адаптера: {problems}"


def test_invite_links_are_blocked():
    text = (TG_DIR / "telethon.py").read_text(encoding="utf-8")
    assert "t.me/+" in text, "должен быть явный запрет приватных инвайт-ссылок"
    assert "TelegramReadOnlyError" in text

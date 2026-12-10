"""Заголовки скачивания файлов: RFC 6266 + ASCII-фолбэк для кириллицы.

Модуль чистый (никаких FastAPI/SQLAlchemy), чтобы его можно было проверять
отдельным процессом без поднятия приложения и без torch.
"""
from __future__ import annotations

from urllib.parse import quote

#: Транслитерация для `filename="..."`: старые клиенты (curl, IE, некоторые
#: мобильные WebView) не понимают `filename*=UTF-8''…` и показывают «кракозябры».
_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "",
    "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "і": "i", "ї": "i", "є": "e", "ґ": "g",
}
_FALLBACK = "download.bin"
_SAFE_ASCII = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._- ")


def ascii_fallback_filename(filename: str | None) -> str:
    """ASCII-версия имени для параметра `filename=` (без кавычек и переводов строк)."""
    raw = str(filename or "").strip()
    if not raw:
        return _FALLBACK

    transliterated = "".join(
        _TRANSLIT.get(char, char) for char in raw.lower()
    )
    cleaned = "".join(
        char if char in _SAFE_ASCII else "_" for char in transliterated
    ).strip(" ._")
    cleaned = " ".join(cleaned.split())

    if not cleaned:
        return _FALLBACK
    # Расширение сохраняем, даже если имя целиком не-ASCII.
    if "." not in cleaned and "." in raw:
        ext = raw.rsplit(".", 1)[-1]
        ext = "".join(char for char in ext.lower() if char in _SAFE_ASCII).strip(" .")
        if ext:
            cleaned = f"{cleaned}.{ext}"
    return cleaned[:150] or _FALLBACK


def content_disposition(filename: str | None, *, inline: bool = True) -> str:
    """`Content-Disposition` с `filename*` (UTF-8, проценты) и ASCII-фолбэком.

    Порядок и формат по RFC 6266/5987: `filename=` читают старые клиенты,
    `filename*=` — все современные браузеры (в т.ч. для кириллицы).
    """
    disposition = "inline" if inline else "attachment"
    fallback = ascii_fallback_filename(filename)
    encoded = quote(str(filename or fallback), safe="")
    return f"{disposition}; filename=\"{fallback}\"; filename*=UTF-8''{encoded}"

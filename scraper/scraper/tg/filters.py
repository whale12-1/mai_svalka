"""Жёсткие фильтры Telegram-сообщений: расширения, размеры, типы медиа.

Правила (антибан + чистка спама):
* видео/кружки/стикеры/голосовые/опросы не скачиваются вообще (отсекаются в
  `types.message_view`, причина фиксируется в `telegram_messages.reason`);
* документы — только из allowlist расширений (`TG_ALLOWED_EXT`);
* жёсткий лимит размера `TG_MAX_FILE_MB` проверяется до скачивания.
"""
from __future__ import annotations

from .types import KIND_ALBUM, KIND_DOCUMENT, KIND_PHOTO, KIND_TEXT, TgDocument, TgMessage

DEFAULT_ALLOWED_EXT = (
    ".pdf", ".doc", ".docx", ".txt", ".md", ".py", ".cpp",
    ".c", ".h", ".ipynb", ".zip", ".rar", ".7z",
)

# Видео/аудио, присланные как «файл», тоже пропускаем по MIME.
SKIP_MIME_PREFIXES = ("video/", "audio/", "image/gif")


def file_ext(name: str) -> str:
    """Расширение файла в нижнем регистре (с точкой) или пустая строка."""
    base = (name or "").strip().rsplit("/", 1)[-1]
    if "." not in base:
        return ""
    return "." + base.rsplit(".", 1)[-1].lower()


def sanitize_filename(name: str, fallback: str = "material") -> str:
    """Убирает путь и опасные символы: имя попадает в staging и в MinIO."""
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    cleaned = "".join(ch for ch in base if ch.isalnum() or ch in " ._-()[]+=&@#,")
    cleaned = cleaned.strip(" .")
    return (cleaned or fallback)[:200]


def document_problem(
    document: TgDocument,
    *,
    allowed_ext: tuple[str, ...] | list[str] = DEFAULT_ALLOWED_EXT,
    max_bytes: int,
    fallback_name: str = "",
) -> str:
    """Причина отказа для документа ("" — можно скачивать)."""
    name = document.name or fallback_name
    ext = file_ext(name)
    allowed = tuple(item.lower() for item in allowed_ext or DEFAULT_ALLOWED_EXT)
    if ext not in allowed:
        return f"extension not allowed: {ext or name or 'unknown'}"
    mime = (document.mime or "").lower()
    if any(mime.startswith(prefix) for prefix in SKIP_MIME_PREFIXES):
        return f"mime skipped: {mime}"
    size = int(document.size or 0)
    if max_bytes > 0 and size > max_bytes:
        return f"file too large: {size // (1024 * 1024)}MB > {max_bytes // (1024 * 1024)}MB"
    if size <= 0:
        return "empty file"
    return ""


def message_problem(
    message: TgMessage,
    *,
    allowed_ext: tuple[str, ...] | list[str] = DEFAULT_ALLOWED_EXT,
    max_bytes: int,
) -> str:
    """Причина пропуска сообщения целиком ("" — обрабатываем)."""
    from .cloud.detect import detect_cloud_links

    if message.skip_reason:
        return message.skip_reason
    if message.kind == KIND_DOCUMENT and message.document is not None:
        return document_problem(
            message.document,
            allowed_ext=allowed_ext,
            max_bytes=max_bytes,
            fallback_name=f"file-{message.message_id}",
        )
    if message.kind in (KIND_PHOTO, KIND_ALBUM):
        return ""
    if message.kind == KIND_TEXT:
        return "" if detect_cloud_links(message.text) else "text without files"
    return "unsupported message"


__all__ = [
    "DEFAULT_ALLOWED_EXT",
    "document_problem",
    "file_ext",
    "message_problem",
    "sanitize_filename",
]

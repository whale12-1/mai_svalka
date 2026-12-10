"""Фильтры Telegram-сообщений: медиа, размеры, расширения (офлайн, без Telethon)."""
from dataclasses import replace
from types import SimpleNamespace

from scraper.settings import get_settings
from scraper.tg.filters import (
    DEFAULT_ALLOWED_EXT,
    document_problem,
    file_ext,
    message_problem,
    sanitize_filename,
)
from scraper.tg.types import (
    KIND_ALBUM,
    KIND_DOCUMENT,
    KIND_OTHER,
    KIND_PHOTO,
    KIND_TEXT,
    TgDocument,
    message_view,
)


def _settings(**kwargs):
    return replace(get_settings(), **kwargs)


def _document_message(name="конспект.pdf", size=1024, mime="application/pdf", message_id=1):
    doc = SimpleNamespace(
        size=size,
        mime_type=mime,
        attributes=[SimpleNamespace(file_name=name)],
    )
    return SimpleNamespace(
        id=message_id,
        chat_id=-1001234567890,
        message="Конспект лекции",
        grouped_id=None,
        date=None,
        document=doc,
        photo=None,
        video=None,
        voice=None,
        sticker=None,
        video_note=None,
        gif=None,
        audio=None,
    )


def test_document_message_is_detected():
    view = message_view(_document_message(), chat_title="МАИ")
    assert view.kind == KIND_DOCUMENT
    assert view.document is not None
    assert view.document.name == "конспект.pdf"
    assert view.url.endswith("/1")


def test_video_and_voice_are_skipped():
    for attr in ("video", "voice", "video_note", "sticker", "gif"):
        message = SimpleNamespace(
            id=5, chat_id=-100, message="", grouped_id=None, document=None, photo=None
        )
        setattr(message, attr, object())
        view = message_view(message)
        assert view.kind == KIND_OTHER
        assert attr in view.skip_reason


def test_photo_and_album_are_distinguished():
    single = SimpleNamespace(
        id=7, chat_id=-100, message="", grouped_id=None, document=None, photo=object()
    )
    assert message_view(single).kind == KIND_PHOTO

    grouped = SimpleNamespace(
        id=8, chat_id=-100, message="", grouped_id=555, document=None, photo=object()
    )
    view = message_view(grouped)
    assert view.kind == KIND_ALBUM
    assert view.grouped_id == 555


def test_text_message_without_files():
    message = SimpleNamespace(
        id=9, chat_id=-100, message="просто болтовня", grouped_id=None, document=None, photo=None
    )
    view = message_view(message)
    assert view.kind == KIND_TEXT
    assert message_problem(view, max_bytes=1024 * 1024) == "text without files"


def test_document_problem_rules():
    settings = _settings(tg_max_file_mb=30)
    max_bytes = settings.tg_max_file_bytes

    ok = TgDocument(name="методичка.pdf", size=1024)
    assert document_problem(ok, allowed_ext=DEFAULT_ALLOWED_EXT, max_bytes=max_bytes) == ""

    bad_ext = TgDocument(name="virus.exe", size=1024)
    assert "extension not allowed" in document_problem(
        bad_ext, allowed_ext=DEFAULT_ALLOWED_EXT, max_bytes=max_bytes
    )

    video_mime = TgDocument(name="lecture.mp4", size=1024, mime="video/mp4")
    assert "mime skipped" in document_problem(
        video_mime, allowed_ext=DEFAULT_ALLOWED_EXT + (".mp4",), max_bytes=max_bytes
    )

    too_big = TgDocument(name="scan.pdf", size=42 * 1024 * 1024)
    assert "file too large" in document_problem(
        too_big, allowed_ext=DEFAULT_ALLOWED_EXT, max_bytes=max_bytes
    )

    empty = TgDocument(name="empty.pdf", size=0)
    assert document_problem(empty, allowed_ext=DEFAULT_ALLOWED_EXT, max_bytes=max_bytes)


def test_allowed_extensions_from_settings():
    settings = _settings()
    for ext in (".pdf", ".docx", ".txt", ".md", ".py", ".cpp", ".c", ".h", ".ipynb", ".zip", ".rar", ".7z"):
        assert ext in settings.tg_allowed_ext, ext


def test_file_ext_and_sanitize():
    assert file_ext("Архив.МАИ.ZIP") == ".zip"
    assert file_ext("без_расширения") == ""
    # Имя из Telegram может содержать путь — в staging он попасть не должен.
    assert sanitize_filename("../../etc/passwd.pdf") == "passwd.pdf"
    assert sanitize_filename("C:\\temp\\лекция 1.pdf") == "лекция 1.pdf"


def test_prefix_media_with_photo_and_text_gives_kind():
    message = _document_message()
    message.document = None
    message.photo = object()
    view = message_view(message)
    assert view.kind == KIND_PHOTO
    assert view.text == "Конспект лекции"

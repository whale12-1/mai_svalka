"""Обезличивание студенческих материалов на стороне backend (Фаза 6).

Двойная защита: `scraper` уже чистит файл и поля перед заливкой, но `worker`
повторно прогоняет извлечённый текст через этот санитайзер **до записи чанков**
в `document_chunks` — чтобы в векторный поиск и ответы ИИ не попадали ФИО,
контакты и ссылки на личные профили студентов.

Модуль без тяжёлых зависимостей (только стандартная библиотека): его можно
проверять отдельным процессом (`python -m tests.test_privacy`) — как
`app.services.extractors`, без torch.
"""
from __future__ import annotations

import re

#: Технический тег материала из студенческого архива. В UI/API не показывается.
ANONYMOUS_TAG = "anonymous-source"
#: Служебные теги, которые не должны попадать в публичные ответы API.
INTERNAL_TAGS = frozenset({ANONYMOUS_TAG})

REDACTED = "[скрыто]"

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+7|8)[\s\-().]*\d{3}[\s\-().]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)"
)
_TELEGRAM_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/[A-Za-z0-9_+\-]+", re.IGNORECASE
)
_NICK_RE = re.compile(r"(?<![\w@])@[A-Za-z0-9_]{4,32}\b")
_SOCIAL_RE = re.compile(
    r"(?:https?://)?(?:www\.|m\.)?(?:vk\.com|vk\.ru|ok\.ru|instagram\.com|tiktok\.com"
    r"|facebook\.com|youtu\.be|youtube\.com/(?:@|channel/|user/))/[^\s)\]\"'<>]*",
    re.IGNORECASE,
)
_GIT_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:github\.com|gitlab\.com|bitbucket\.org"
    r"|raw\.githubusercontent\.com|codeload\.github\.com|habr\.com/users)/[^\s)\]\"'<>]*",
    re.IGNORECASE,
)
_GROUP_FULL_RE = re.compile(
    r"(?<![А-Яа-яЁёA-Za-z0-9])[МM]\s*\d{1,2}\s*[ОOо0]\s*[-–—]?\s*\d{2,3}\s*[А-ЯЁA-Zа-яё]?"
    r"\s*[-–—]?\s*\d{2}(?![\d])"
)
_STUDENT_LINE_RE = re.compile(
    r"^[ \t]*(?:"
    r"(?:работу\s+)?выполнил(?:а|и)?"
    r"|студент(?:ка|ки|ы)?"
    r"|автор(?:ы)?(?:\s+работы)?"
    r"|исполнитель"
    r"|ст\.?\s*группы"
    r"|группа"
    r"|учебная\s+группа"
    r"|студенческий\s+билет"
    r"|номер\s+студенческого\s+билета"
    r"|шифр(?:\s+группы)?"
    r")\s*[:\-–—].*$",
    re.IGNORECASE | re.MULTILINE,
)
_TEACHER_LINE_RE = re.compile(
    r"^[ \t]*(?:проверил(?:а|и)?|преподаватель|научный\s+руководитель|руководитель"
    r"|рецензент|консультант|доцент|профессор)\b",
    re.IGNORECASE | re.MULTILINE,
)
#: Маркеры ПДн для быстрой проверки «есть ли что скрывать».
_PII_MARKERS = (_EMAIL_RE, _PHONE_RE, _TELEGRAM_RE, _NICK_RE, _SOCIAL_RE, _GIT_RE, _GROUP_FULL_RE)


def public_tags(tags: list[str] | None) -> list[str]:
    """Теги для публичного API: без служебных маркеров (`anonymous-source`)."""
    return [str(tag) for tag in (tags or []) if str(tag) not in INTERNAL_TAGS]


def is_anonymous_material(tags: list[str] | None) -> bool:
    """Материал пришёл из студенческого архива (нужна очистка чанков)."""
    return ANONYMOUS_TAG in {str(tag) for tag in (tags or [])}


def contains_pii(text: str) -> bool:
    """Есть ли в тексте контакты/ссылки на личные профили/шифр группы."""
    if not text:
        return False
    return any(pattern.search(str(text)) for pattern in _PII_MARKERS)


def sanitize_text(text: str, *, owner_login: str = "", repo_name: str = "") -> str:
    """Вырезает ПДн студентов из текста, сохраняя строки преподавателя."""
    if not text:
        return ""

    lines = str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    cleaned: list[str] = []
    for line in lines:
        if _TEACHER_LINE_RE.match(line):
            cleaned.append(line)
            continue
        cleaned.append(_STUDENT_LINE_RE.sub(REDACTED, line))

    result = "\n".join(cleaned)
    result = _GIT_RE.sub(REDACTED, result)
    result = _TELEGRAM_RE.sub(REDACTED, result)
    result = _SOCIAL_RE.sub(REDACTED, result)
    result = _EMAIL_RE.sub(REDACTED, result)
    result = _PHONE_RE.sub(REDACTED, result)
    result = _NICK_RE.sub(REDACTED, result)
    result = _GROUP_FULL_RE.sub(REDACTED, result)
    for token in (owner_login, repo_name):
        value = (token or "").strip()
        if len(value) < 3:
            continue
        result = re.sub(
            rf"(?<![\w\-]){re.escape(value)}(?![\w\-])", REDACTED, result, flags=re.IGNORECASE
        )
    return result


__all__ = [
    "ANONYMOUS_TAG",
    "INTERNAL_TAGS",
    "REDACTED",
    "contains_pii",
    "is_anonymous_material",
    "public_tags",
    "sanitize_text",
]

"""HTTP-клиент (один на прогон), robots.txt и загрузка страниц с retry/backoff."""
from __future__ import annotations

import codecs
import random
import re
import time
import urllib.robotparser
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup

from .logging_setup import get_logger
from .settings import Settings

logger = get_logger("fetching")

RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_PAGE_BYTES = 5 * 1024 * 1024

_HEADER_CHARSET_RE = re.compile(r"charset\s*=\s*\"?'?([a-zA-Z0-9_\-]+)", re.IGNORECASE)
_META_CHARSET_RE = re.compile(
    rb"<meta[^>]+charset\s*=\s*[\"']?\s*([a-zA-Z0-9_\-]+)", re.IGNORECASE
)
_META_CHARSET_HEAD_BYTES = 4096


@dataclass(slots=True)
class FetchedPage:
    url: str
    final_url: str
    status: int
    headers: dict[str, Any]
    content_type: str
    html: str
    soup: BeautifulSoup | None
    title: str = ""


def decode_html(content: bytes, content_type: str = "") -> str:
    """Декодирует HTML: BOM → charset из HTTP-заголовка → <meta charset> → utf-8/cp1251.

    Нужен для сайтов вроде mai-sten.online: там кодировка windows-1251 может быть
    указана как в заголовке, так и только в `<meta>`, а httpx по умолчанию считает
    всё UTF-8 и портит кириллицу.
    """
    if not content:
        return ""

    if content.startswith(codecs.BOM_UTF8):
        return content.decode("utf-8-sig", "replace")
    if content.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return content.decode("utf-16", "replace")

    declared = ""
    match = _HEADER_CHARSET_RE.search(content_type or "")
    if match:
        declared = match.group(1)
    if not declared:
        match = _META_CHARSET_RE.search(content[:_META_CHARSET_HEAD_BYTES])
        if match:
            declared = match.group(1).decode("ascii", "ignore")

    if declared:
        try:
            return content.decode(declared.strip().lower(), "replace")
        except LookupError:
            logger.debug("Неизвестная кодировка %r — определяю автоматически", declared)

    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        pass

    # Русскоязычные сайты без объявленной кодировки почти всегда windows-1251.
    return content.decode("cp1251", "replace")


def make_client(settings: Settings, verify: bool | None = None) -> httpx.Client:
    """Один клиент на прогон источника: keep-alive, пул соединений."""
    return httpx.Client(
        headers={
            "User-Agent": settings.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
            "Accept-Language": "ru,en;q=0.8",
        },
        timeout=settings.http_timeout,
        follow_redirects=True,
        verify=settings.verify_ssl if verify is None else verify,
        limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
    )


class RobotsCache:
    """Кэш robots.txt по домену (stdlib, без зависимостей)."""

    def __init__(self, client: httpx.Client, user_agent: str) -> None:
        self._client = client
        self._user_agent = user_agent
        self._cache: dict[str, urllib.robotparser.RobotFileParser] = {}

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        host = parts.netloc.lower()
        parser = self._cache.get(host)
        if parser is None:
            parser = urllib.robotparser.RobotFileParser()
            robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
            try:
                response = self._client.get(robots_url, timeout=10)
                parser.parse(response.text.splitlines() if response.status_code == 200 else [])
            except Exception as exc:  # noqa: BLE001 — robots недоступен => не блокируем
                logger.debug("robots.txt недоступен для %s: %s", host, exc)
                parser.parse([])
            self._cache[host] = parser
        try:
            return parser.can_fetch(self._user_agent, url)
        except Exception:  # noqa: BLE001
            return True


def fetch_page(
    client: httpx.Client, url: str, settings: Settings, *, retries: int = 3
) -> FetchedPage | None:
    """Скачивает страницу. 404/410 возвращаются как страница со статусом и пустым html."""
    last_error: str | None = None

    for attempt in range(1, retries + 1):
        try:
            response = client.get(url)
        except httpx.HTTPError as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < retries:
                time.sleep(2**attempt + random.uniform(0, 1))
                continue
            logger.warning("Не удалось скачать %s: %s", url, last_error)
            return None

        if response.status_code in RETRY_STATUS and attempt < retries:
            last_error = f"HTTP {response.status_code}"
            time.sleep(2**attempt + random.uniform(0, 1))
            continue

        if response.status_code in (404, 410):
            return FetchedPage(
                url=url,
                final_url=str(response.url),
                status=response.status_code,
                headers=dict(response.headers),
                content_type="",
                html="",
                soup=None,
            )

        if response.status_code >= 400:
            logger.warning("HTTP %s для %s", response.status_code, url)
            return None

        if len(response.content) > MAX_PAGE_BYTES:
            logger.warning("Страница %s больше %s байт — пропуск", url, MAX_PAGE_BYTES)
            return None

        content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type and "html" not in content_type and "xml" not in content_type:
            return None

        # Декодируем сами: charset может быть только в <meta> (windows-1251).
        text = decode_html(response.content, response.headers.get("content-type", ""))
        soup = BeautifulSoup(text, "lxml")
        title = soup.title.string.strip() if soup.title and soup.title.string else ""
        return FetchedPage(
            url=url,
            final_url=str(response.url),
            status=response.status_code,
            headers=dict(response.headers),
            content_type=content_type,
            html=text,
            soup=soup,
            title=title[:300],
        )

    logger.warning("Исчерпаны попытки для %s (%s)", url, last_error)
    return None
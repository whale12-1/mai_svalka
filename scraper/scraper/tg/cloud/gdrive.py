"""Публичные файлы Google Диска без API-ключей.

Современный эндпоинт — `drive.usercontent.google.com/download`; для крупных файлов
Google отдаёт HTML-форму подтверждения, поэтому есть один повтор с токеном
`confirm`/`uuid`, извлечённым из этой формы.
"""
from __future__ import annotations

import re
from pathlib import Path

import httpx

from ...logging_setup import get_logger
from . import stream
from .base import CloudFile, DownloadedCloud
from .detect import CloudLink

logger = get_logger("tg.cloud.gdrive")

DOWNLOAD_URL = "https://drive.usercontent.google.com/download"
MAX_RETRY_BODY = 4000

_UUID_RE = re.compile(r'name="uuid"\s+value="([^"]+)"', re.IGNORECASE)
_CONFIRM_RE = re.compile(r'name="confirm"\s+value="([^"]+)"', re.IGNORECASE)
_ID_RE = re.compile(r'name="id"\s+value="([^"]+)"', re.IGNORECASE)


def build_url(file_id: str, *, confirm: str = "t", uuid: str = "") -> str:
    url = f"{DOWNLOAD_URL}?id={file_id}&export=download&confirm={confirm}"
    if uuid:
        url += f"&uuid={uuid}"
    return url


def resolve(client: httpx.Client, link: CloudLink, *, timeout: float = 20.0) -> list[CloudFile]:
    """Прямая ссылка на файл (папки Google Диска требуют OAuth API — пропускаем)."""
    if not link.ref:
        return []
    return [
        CloudFile(
            host="gdrive",
            url=build_url(link.ref),
            filename_hint=f"{link.ref}.bin",
            kind="file",
            ref=link.ref,
        )
    ]


def _group(pattern: re.Pattern[str], text: str, default: str = "") -> str:
    match = pattern.search(text or "")
    return match.group(1) if match else default


def download(
    client: httpx.Client,
    cloud_file: CloudFile,
    dest_dir: Path,
    *,
    max_bytes: int,
    allowed_ext: tuple[str, ...] | list[str],
) -> DownloadedCloud:
    """Скачивание с обработкой формы «Google Drive can't scan this file for viruses»."""
    try:
        return stream.download(
            client,
            cloud_file.url,
            dest_dir,
            max_bytes=max_bytes,
            allowed_ext=allowed_ext,
            filename_hint=cloud_file.filename_hint,
        )
    except stream.HtmlInsteadOfFile as exc:
        body = (exc.body or "")[:MAX_RETRY_BODY]
        uuid = _group(_UUID_RE, body)
        confirm = _group(_CONFIRM_RE, body, "t") or "t"
        file_id = _group(_ID_RE, body, cloud_file.ref)
        if not file_id:
            raise
        logger.info("Google Диск: подтверждение скачивания (uuid=%s)", bool(uuid))
        retry_url = build_url(file_id, confirm=confirm, uuid=uuid)
        return stream.download(
            client,
            retry_url,
            dest_dir,
            max_bytes=max_bytes,
            allowed_ext=allowed_ext,
            filename_hint=cloud_file.filename_hint,
        )


__all__ = ["DOWNLOAD_URL", "build_url", "download", "resolve"]

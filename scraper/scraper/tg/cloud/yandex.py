"""Резолв прямых ссылок на публичные файлы Яндекс.Диска.

Публичный REST API: `https://cloud-api.yandex.net/v1/disk/public/resources`.
Токен не нужен — работаем только с публичными ссылками (`/d/<id>`, `/i/<id>`, `?public_key=`).
"""
from __future__ import annotations

from urllib.parse import quote

import httpx

from ...logging_setup import get_logger
from .base import CloudFile
from .detect import CloudLink

logger = get_logger("tg.cloud.yandex")

API_RESOURCES = "https://cloud-api.yandex.net/v1/disk/public/resources"
API_DOWNLOAD = API_RESOURCES + "/download"
MAX_FOLDER_FILES = 5


def _download_href(client: httpx.Client, public_key: str, path: str = "") -> str:
    params = {"public_key": public_key}
    if path:
        params["path"] = path
    response = client.get(API_DOWNLOAD, params=params)
    if response.status_code != 200:
        return ""
    payload = response.json() or {}
    return str(payload.get("href") or "")


def resolve(
    client: httpx.Client,
    link: CloudLink,
    *,
    limit: int = MAX_FOLDER_FILES,
) -> list[CloudFile]:
    """Возвращает прямые ссылки: для файла — одну, для папки — первые N файлов."""
    public_key = link.url
    href = _download_href(client, public_key)
    if href:
        return [CloudFile(host="yandex", url=href, kind="file")]

    # Ссылка оказалась папкой: берём листинг и первые N файлов.
    response = client.get(
        API_RESOURCES,
        params={
            "public_key": public_key,
            "limit": max(1, limit),
            "sort": "name",
            "preview_size": "S",
            "preview_crop": "false",
        },
    )
    if response.status_code != 200:
        logger.info("Яндекс.Диск: листинг недоступен (%s)", response.status_code)
        return []

    items = ((response.json() or {}).get("_embedded") or {}).get("items") or []
    files: list[CloudFile] = []
    for item in items:
        if str(item.get("type") or "") != "file":
            continue
        path = str(item.get("path") or "")
        name = str(item.get("name") or "")
        item_href = _download_href(client, public_key, path)
        if not item_href:
            continue
        files.append(
            CloudFile(
                host="yandex",
                url=item_href,
                filename_hint=name,
                kind="file",
                ref=path,
            )
        )
        if len(files) >= max(1, limit):
            break
    return files


def public_key_from(url: str) -> str:
    """Публичный ключ для API — это сам публичный URL (для логов/отладки)."""
    return quote(url, safe=":/?&=%")


__all__ = ["API_DOWNLOAD", "API_RESOURCES", "public_key_from", "resolve"]

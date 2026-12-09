"""Отправка одобренного файла в библиотеку через существующий пайплайн backend.

Файл передаётся потоком (файловый дескриптор), без чтения в память целиком.
"""
from __future__ import annotations

from typing import Any, BinaryIO

import httpx

from ..logging_setup import get_logger
from ..settings import Settings

logger = get_logger("pipeline.materials")


def ingest_file(
    settings: Settings,
    *,
    fileobj: BinaryIO,
    filename: str,
    mime: str,
    title: str,
    description: str,
    discipline: str,
    institute: str,
    course: int | None,
    teacher: str,
    db_type: str,
    source_url: str,
    sha256: str,
) -> dict[str, Any] | None:
    data = {
        "title": title[:300],
        "description": description[:2000],
        "discipline": discipline[:200],
        "institute": institute[:200],
        "teacher": teacher[:200],
        "type": db_type,
        "source_url": source_url[:1000],
        "file_sha256": sha256,
    }
    if course:
        data["course"] = str(course)

    fileobj.seek(0)
    files = {"file": (filename, fileobj, mime or "application/octet-stream")}

    try:
        with httpx.Client(timeout=180) as client:
            response = client.post(
                settings.ingest_url,
                data=data,
                files=files,
                headers={"X-Ingest-Token": settings.ingest_token},
            )
    except httpx.HTTPError as exc:
        logger.warning("Ingest недоступен (%s): %s", settings.ingest_url, exc)
        return None

    if response.status_code >= 400:
        logger.warning("Ingest вернул HTTP %s: %s", response.status_code, response.text[:300])
        return None

    try:
        return response.json()
    except ValueError:
        return None

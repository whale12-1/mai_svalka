"""Последовательная доиндексация материалов в статусе `failed` — одна команда.

Запуск (в контейнере `backend`):

    python -m app.seeds.reprocess_failed               # все failed-материалы
    python -m app.seeds.reprocess_failed --limit 2     # только первые два
    python -m app.seeds.reprocess_failed --ids 9 11    # конкретные id

Почему через HTTP, а не через Celery напрямую: импорт `app.worker` тянет
`app.ai_service` → torch + sentence-transformers (гигабайты RAM и минуты загрузки).
Скрипт только ставит задачу (`POST /materials/{id}/reprocess`) и ждёт смену статуса
по БД (`SELECT`), поэтому спокойно работает рядом с уже загруженным воркером.

Строго по одному: пока материал не стал `ready`/`failed`, следующая задача не
ставится — RAM и CPU воркера не разгоняются.
"""
from __future__ import annotations

import argparse
import asyncio
import time

import httpx
from sqlalchemy import text

from ..config import settings
from ..db import engine

POLL_INTERVAL = 10.0
DEFAULT_TIMEOUT = 3 * 3600.0
DEFAULT_BASE_URL = "http://127.0.0.1:8000"


async def fetch_status(material_id: int) -> tuple[str, str | None, int]:
    """Статус, пометка и число чанков материала (короткое соединение, без idle tx)."""
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT m.status, m.error_message, "
                    "(SELECT count(*) FROM document_chunks c WHERE c.material_id = m.id) AS chunks "
                    "FROM materials m WHERE m.id = :id"
                ),
                {"id": material_id},
            )
        ).first()
    if row is None:
        return "missing", None, 0
    return str(row[0]), row[1], int(row[2] or 0)


async def failed_materials(limit: int | None) -> list[int]:
    sql = "SELECT id FROM materials WHERE status = 'failed' ORDER BY id"
    if limit:
        sql += f" LIMIT {int(limit)}"
    async with engine.connect() as conn:
        rows = (await conn.execute(text(sql))).scalars().all()
    return [int(value) for value in rows]


async def wait_until_done(
    material_id: int, timeout: float
) -> tuple[str, str | None, int, float]:
    started = time.monotonic()
    while True:
        status, error, chunks = await fetch_status(material_id)
        elapsed = time.monotonic() - started
        if status != "processing":
            return status, error, chunks, elapsed
        if elapsed > timeout:
            return "timeout", None, chunks, elapsed
        await asyncio.sleep(POLL_INTERVAL)


async def reprocess_one(material_id: int, base_url: str, timeout: float) -> dict:
    headers: dict[str, str] = {}
    if settings.admin_api_token:
        headers["X-Admin-Token"] = settings.admin_api_token

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{base_url}/materials/{material_id}/reprocess", headers=headers
        )
    if response.status_code >= 400:
        return {
            "id": material_id,
            "status": f"http_{response.status_code}",
            "detail": response.text[:300],
        }

    status, error, chunks, elapsed = await wait_until_done(material_id, timeout)
    return {
        "id": material_id,
        "status": status,
        "error": error,
        "chunks": chunks,
        "seconds": round(elapsed, 1),
    }


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Доиндексация failed-материалов по одному")
    parser.add_argument("--ids", type=int, nargs="+", default=None, help="конкретные id материалов")
    parser.add_argument("--limit", type=int, default=None, help="сколько первых failed обработать")
    parser.add_argument(
        "--base-url", default=DEFAULT_BASE_URL, help="адрес backend (по умолчанию %(default)s)"
    )
    parser.add_argument(
        "--timeout", type=float, default=DEFAULT_TIMEOUT, help="таймаут на материал, сек"
    )
    args = parser.parse_args(argv)

    ids = args.ids or await failed_materials(args.limit)
    if not ids:
        print("Материалов в статусе failed нет.")
        return 0

    print(f"К доиндексации: {ids} (по одному, с ожиданием завершения)")
    failed = 0
    for material_id in ids:
        print(f"\n→ материал {material_id}: ставлю задачу...")
        result = await reprocess_one(material_id, args.base_url, args.timeout)
        print("  " + ", ".join(f"{key}={value}" for key, value in result.items() if value is not None))
        if result.get("status") != "ready":
            failed += 1

    print(f"\nГотово: успешно {len(ids) - failed} из {len(ids)}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

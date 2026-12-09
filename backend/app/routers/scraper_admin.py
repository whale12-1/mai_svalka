"""Управление парсером: источники, ручной запуск, журнал обходов, модерация."""
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import get_db
from ..deps import require_admin
from ..models_knowledge import CrawlRun, ScrapedItem, WebSource
from ..schemas_knowledge import (
    ModerationDecisionIn,
    QueueItemOut,
    RunOut,
    SourceCreateIn,
    SourceOut,
    SourceUpdateIn,
)

router = APIRouter(prefix="/scraper", tags=["scraper"])


@router.get("/sources", response_model=list[SourceOut])
async def list_sources(
    is_active: bool | None = None,
    db: AsyncSession = Depends(get_db),
):
    stmt = select(WebSource).order_by(WebSource.name)
    if is_active is not None:
        stmt = stmt.where(WebSource.is_active.is_(is_active))
    return list((await db.execute(stmt)).scalars().all())


@router.post("/sources", response_model=SourceOut, status_code=201, dependencies=[Depends(require_admin)])
async def create_source(data: SourceCreateIn, db: AsyncSession = Depends(get_db)):
    exists = (
        await db.execute(select(WebSource).where(WebSource.name == data.name))
    ).scalar_one_or_none()
    if exists:
        raise HTTPException(409, "Source with this name already exists")

    source = WebSource(**data.model_dump())
    db.add(source)
    await db.commit()
    await db.refresh(source)
    return source


@router.patch("/sources/{source_id}", response_model=SourceOut, dependencies=[Depends(require_admin)])
async def update_source(source_id: int, data: SourceUpdateIn, db: AsyncSession = Depends(get_db)):
    source = await db.get(WebSource, source_id)
    if not source:
        raise HTTPException(404, "Source not found")

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(source, field, value)

    await db.commit()
    await db.refresh(source)
    return source


@router.post("/sources/{source_id}/run", dependencies=[Depends(require_admin)])
async def request_run(source_id: int, db: AsyncSession = Depends(get_db)):
    """Ставит метку ручного запуска: планировщик scraper подхватит её в течение тика."""
    source = await db.get(WebSource, source_id)
    if not source:
        raise HTTPException(404, "Source not found")

    source.run_requested_at = datetime.now(timezone.utc)
    await db.commit()
    return {"queued": True, "source_id": source_id}


@router.get("/runs", response_model=list[RunOut])
async def list_runs(
    source_id: int | None = None,
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(CrawlRun).order_by(CrawlRun.started_at.desc()).limit(limit)
    if source_id:
        stmt = stmt.where(CrawlRun.source_id == source_id)
    if status:
        stmt = stmt.where(CrawlRun.status == status)
    return list((await db.execute(stmt)).scalars().all())


@router.get("/moderation", response_model=list[QueueItemOut])
async def list_moderation(
    status: str = Query(default="pending"),
    limit: int = Query(default=50, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(ScrapedItem)
        .where(ScrapedItem.moderation_status == status)
        .order_by(ScrapedItem.created_at.desc())
        .limit(limit)
    )
    return list((await db.execute(stmt)).scalars().all())


@router.post("/moderation/{item_id}/approve", response_model=QueueItemOut, dependencies=[Depends(require_admin)])
async def approve_item(
    item_id: int,
    data: ModerationDecisionIn | None = None,
    db: AsyncSession = Depends(get_db),
):
    item = await db.get(ScrapedItem, item_id)
    if not item:
        raise HTTPException(404, "Queue item not found")

    item.moderation_status = "approved"
    item.moderation_note = (data.note if data else None) or "approved manually"
    item.reviewed_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/moderation/{item_id}/reject", response_model=QueueItemOut, dependencies=[Depends(require_admin)])
async def reject_item(
    item_id: int,
    data: ModerationDecisionIn | None = None,
    db: AsyncSession = Depends(get_db),
):
    item = await db.get(ScrapedItem, item_id)
    if not item:
        raise HTTPException(404, "Queue item not found")

    item.moderation_status = "rejected"
    item.moderation_note = (data.note if data else None) or "rejected manually"
    item.reviewed_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/health")
async def scraper_health():
    """Прокси к /health сервиса scraper (короткий таймаут, не блокирует event loop)."""
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            response = await client.get(settings.scraper_health_url)
            return {"scraper": "ok", "details": response.json()}
    except Exception as exc:  # noqa: BLE001 — диагностика, не 500
        return {"scraper": "unreachable", "error": str(exc)}

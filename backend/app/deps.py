"""Зависимости FastAPI: проверка служебных токенов."""
import secrets

from fastapi import Header, HTTPException, status

from .config import settings


async def require_ingest_token(x_ingest_token: str | None = Header(default=None, alias="X-Ingest-Token")) -> None:
    """Внутренний эндпоинт приёма файлов от сервиса scraper. Токен обязателен."""
    expected = settings.scraper_ingest_token
    if not expected:
        return
    if not x_ingest_token or not secrets.compare_digest(x_ingest_token, expected):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "invalid ingest token")


async def require_admin(x_admin_token: str | None = Header(default=None, alias="X-Admin-Token")) -> None:
    """Админские ручки. Если ADMIN_API_TOKEN не задан в env — проверка выключается (локалка)."""
    expected = settings.admin_api_token
    if not expected:
        return
    if not x_admin_token or not secrets.compare_digest(x_admin_token, expected):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin token required")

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
    """Админские ручки — **fail-closed**.

    Если `ADMIN_API_TOKEN` не задан в окружении, доступ ЗАКРЫТ (403): раньше пустой
    токен означал «проверка выключена», и `GET /scraper/moderation` без авторизации
    отдавал ссылки на личные репозитории студентов (аудит 11.12.2026, P0-4).
    Для локальной отладки задайте `ADMIN_API_TOKEN` в `.env`.
    """
    expected = settings.admin_api_token
    if not expected:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "admin token is not configured (set ADMIN_API_TOKEN)",
        )
    if not x_admin_token or not secrets.compare_digest(x_admin_token, expected):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin token required")

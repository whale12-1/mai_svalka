"""Единственное место, где подключается Telethon.

Строго **read-only**: `get_entity` / `get_messages` / `download_media`.
Никаких вступлений в чаты по инвайтам, исходящих сообщений и реакций — за это
отвечает и код, и тест-страж `tests/test_tg_readonly_guard.py`.

Прокси: `TG_PROXY` (фолбэк на `ALL_PROXY`) в формате `socks5://user:pass@host:port`
— тот же приём, что у сервиса `bot` (`ALL_PROXY=socks5://host.docker.internal:10808`).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlsplit

from ..logging_setup import get_logger
from ..settings import Settings
from .limiter import TgRateLimiter, call_with_floodwait
from .types import TgMessage, message_view

logger = get_logger("tg.telethon")

INVITE_MARKERS = ("t.me/+", "joinchat/", "t.me/joinchat")
PROXY_TYPES = {"socks5": "socks5", "socks5h": "socks5", "socks4": "socks4", "http": "http", "https": "http"}


class TelegramConfigError(RuntimeError):
    """Не хватает настроек (ключи/сессия/chat_ref)."""


class TelegramAuthError(RuntimeError):
    """Сессия не авторизована или истекла."""


class TelegramReadOnlyError(RuntimeError):
    """Попытка действия, запрещённого политикой read-only (инвайты и т.п.)."""


def parse_proxy(url: str | None) -> dict[str, Any] | None:
    """`socks5://user:pass@host:port` → dict для Telethon (None — без прокси)."""
    raw = (url or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "socks5://" + raw
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        logger.warning("TG_PROXY: не удалось разобрать URL, работаю без прокси")
        return None
    proxy_type = PROXY_TYPES.get((parts.scheme or "").lower())
    if not proxy_type or not parts.hostname or not port:
        logger.warning("TG_PROXY: неполный URL (%s), работаю без прокси", parts.scheme)
        return None
    proxy: dict[str, Any] = {
        "proxy_type": proxy_type,
        "addr": parts.hostname,
        "port": int(port),
        "rdns": True,
    }
    if parts.username:
        proxy["username"] = unquote(parts.username)
    if parts.password:
        proxy["password"] = unquote(parts.password)
    return proxy


def _require_credentials(settings: Settings) -> None:
    if settings.tg_api_id <= 0 or not settings.tg_api_hash:
        raise TelegramConfigError("TG_API_ID/TG_API_HASH не заданы (см. .env.example)")


def build_client(settings: Settings):
    """Создаёт TelegramClient на StringSession (без sqlite-файла в Docker)."""
    _require_credentials(settings)
    if not settings.tg_session_string:
        raise TelegramConfigError(
            "TG_SESSION_STRING не задан — получите его: python -m scraper tg login"
        )
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    return TelegramClient(
        StringSession(settings.tg_session_string),
        settings.tg_api_id,
        settings.tg_api_hash,
        device_model="MAI Student Hub",
        system_version="Linux",
        app_version="mai-svalka-tg/1.0",
        proxy=parse_proxy(settings.tg_proxy),
        # Все FloodWait обрабатываем сами: await asyncio.sleep(e.seconds + 5).
        flood_sleep_threshold=0,
        connection_retries=3,
        retry_delay=5,
        timeout=30,
        auto_reconnect=True,
    )


class TelegramGateway:
    """Тонкая обёртка над Telethon: паузы, FloodWait, read-only операции."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: Any = None,
        limiter: TgRateLimiter | None = None,
    ) -> None:
        self.settings = settings
        self._client = client
        self.limiter = limiter or TgRateLimiter(settings.tg_delay_min, settings.tg_delay_max)

    @property
    def client(self) -> Any:
        if self._client is None:
            self._client = build_client(self.settings)
        return self._client

    async def __aenter__(self) -> "TelegramGateway":
        client = self.client
        if not client.is_connected():
            await client.connect()
        if not await client.is_user_authorized():
            raise TelegramAuthError(
                "сессия не авторизована — выполните: python -m scraper tg login"
            )
        return self

    async def __aexit__(self, *_exc: Any) -> None:
        try:
            await self.client.disconnect()
        except Exception:  # noqa: BLE001
            logger.debug("disconnect не удался (не критично)")

    async def call(self, factory: Callable[[], Any], label: str) -> Any:
        return await call_with_floodwait(factory, limiter=self.limiter, label=label)

    @staticmethod
    def _title_of(entity: Any) -> tuple[str, str]:
        title = str(getattr(entity, "title", "") or getattr(entity, "username", "") or "")
        username = str(getattr(entity, "username", "") or "")
        return title, username

    async def resolve_chat(self, chat_ref: str) -> Any:
        """Резолвит `@username` / ссылку / numeric id. Инвайты запрещены."""
        ref = (chat_ref or "").strip()
        if not ref:
            raise TelegramConfigError("chat_ref пуст")
        if any(marker in ref for marker in INVITE_MARKERS):
            raise TelegramReadOnlyError(
                "приватные инвайт-ссылки запрещены: сборщик не вступает в чаты"
            )
        return await self.call(lambda: self.client.get_entity(ref), f"get_entity({ref[:40]})")

    async def fetch_history(self, entity: Any, *, limit: int, min_id: int = 0) -> list[TgMessage]:
        """Последние сообщения чата (по возрастанию id)."""
        title, username = self._title_of(entity)
        raw = await self.call(
            lambda: self.client.get_messages(
                entity, limit=max(1, int(limit)), min_id=int(min_id or 0)
            ),
            "get_messages",
        )
        views = [
            message_view(item, chat_title=title, chat_username=username) for item in (raw or [])
        ]
        return sorted(views, key=lambda view: view.message_id)

    async def download_document(self, message: TgMessage, dest: Path) -> int:
        return await self._download(message.raw, dest, "download_document")

    async def download_photo(self, message: TgMessage, dest: Path) -> int:
        return await self._download(message.raw, dest, "download_photo")

    async def _download(self, raw: Any, dest: Path, label: str) -> int:
        dest.parent.mkdir(parents=True, exist_ok=True)
        path = await self.call(lambda: self.client.download_media(raw, file=str(dest)), label)
        if not path:
            raise TelegramConfigError("Telegram не отдал файл (media недоступно)")
        return int(Path(path).stat().st_size)


async def interactive_login(
    settings: Settings, *, print_fn: Callable[[str], None] = print
) -> str:
    """Интерактивная авторизация: печатает TG_SESSION_STRING в stdout (НЕ в .env)."""
    _require_credentials(settings)
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    client = TelegramClient(
        StringSession(),
        settings.tg_api_id,
        settings.tg_api_hash,
        proxy=parse_proxy(settings.tg_proxy),
        flood_sleep_threshold=0,
    )
    await client.start()  # телефон/код/2FA спрашивает сам Telethon
    try:
        session_string = StringSession.save(client.session)
    finally:
        await client.disconnect()

    print_fn("")
    print_fn("Сессия готова. Добавьте строку в локальный .env (НЕ коммитить!):")
    print_fn(f"TG_SESSION_STRING={session_string}")
    print_fn("")
    print_fn("Проверка: python -m scraper tg probe")
    return session_string


__all__ = [
    "INVITE_MARKERS",
    "TelegramAuthError",
    "TelegramConfigError",
    "TelegramGateway",
    "TelegramReadOnlyError",
    "build_client",
    "interactive_login",
    "parse_proxy",
]

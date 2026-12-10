"""Конфигурация scraper из переменных окружения (без pydantic — минимальный вес)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


def _str(name: str, default: str = "") -> str:
    value = os.getenv(name)
    return value if value not in (None, "") else default


def _int(name: str, default: int) -> int:
    try:
        return int(_str(name, str(default)))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(_str(name, str(default)))
    except ValueError:
        return default


def _bool(name: str, default: bool = False) -> bool:
    return _str(name, "1" if default else "0").strip().lower() in {"1", "true", "yes", "on"}


def _list(name: str, default: str = "") -> tuple[str, ...]:
    """Список через запятую → кортеж без пустых элементов (для доменов)."""
    raw = _str(name, default)
    return tuple(item.strip().lower() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    database_url: str
    redis_url: str
    ingest_url: str
    ingest_token: str
    gigachat_credentials: str

    llm_provider: str
    llm_model: str
    deepseek_api_key: str
    deepseek_base_url: str
    deepseek_model: str
    llm_timeout: float
    llm_rps: float

    user_agent: str
    http_timeout: float
    verify_ssl: bool
    delay_min: float
    delay_max: float

    max_file_mb: int
    max_ingest_per_run: int
    auto_approve_confidence: float
    # Официальные домены МАИ: для них порог авто-одобрения ниже (файл заведомо учебный).
    trusted_domains: tuple[str, ...]
    auto_approve_confidence_official: float

    tick_seconds: int
    profile_batch: int
    min_reviews_for_profile: int

    health_port: int
    health_enabled: bool
    log_level: str

    allow_local_domains: bool
    max_depth_default: int
    max_pages_default: int

    @property
    def db_url(self) -> str:
        """Синхронный DSN для psycopg2 (в .env лежит asyncpg-вариант)."""
        url = self.database_url
        for prefix in ("postgresql+asyncpg://", "postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg2://" + url.split("://", 1)[1]
        return url

    @property
    def max_file_bytes(self) -> int:
        return self.max_file_mb * 1024 * 1024


LLM_PROVIDERS = {"gigachat", "deepseek", "stub"}


def _llm_provider() -> str:
    """SCRAPER_LLM_MODE — явный override (в т.ч. `stub`), иначе общий `LLM_PROVIDER`."""
    explicit = _str("SCRAPER_LLM_MODE").strip().lower()
    value = explicit or _str("LLM_PROVIDER", "gigachat").strip().lower()
    return value if value in LLM_PROVIDERS else "gigachat"


def _llm_model(provider: str) -> str:
    explicit = _str("SCRAPER_LLM_MODEL").strip()
    if explicit:
        return explicit
    return _str("DEEPSEEK_MODEL", "deepseek-chat") if provider == "deepseek" else "GigaChat-2"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    provider = _llm_provider()
    return Settings(
        database_url=_str("DATABASE_URL", "postgresql+asyncpg://forum:forum@db:5432/forum"),
        redis_url=_str("REDIS_URL", "redis://redis:6379/0"),
        ingest_url=_str(
            "SCRAPER_INGEST_URL", "http://backend:8000/internal/ingest/material"
        ),
        ingest_token=_str("SCRAPER_INGEST_TOKEN", "dev-ingest-token"),
        gigachat_credentials=_str("GIGACHAT_CREDENTIALS"),
        llm_provider=provider,
        llm_model=_llm_model(provider),
        deepseek_api_key=_str("DEEPSEEK_API_KEY"),
        deepseek_base_url=_str("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        deepseek_model=_str("DEEPSEEK_MODEL", "deepseek-chat"),
        llm_timeout=_float("SCRAPER_LLM_TIMEOUT", 60.0),
        llm_rps=_float("SCRAPER_LLM_RPS", 0.5),
        user_agent=_str(
            "SCRAPER_USER_AGENT",
            "MAIStudentHubBot/0.1 (+https://github.com/mai-svalka; educational crawler)",
        ),
        http_timeout=_float("SCRAPER_HTTP_TIMEOUT", 20.0),
        # Госсайты РФ (mai.ru) часто отдают цепочку от корневого сертификата Минцифры,
        # которого нет в контейнере. Отключается глобально или per-source (config_json.verify_ssl).
        verify_ssl=_bool("SCRAPER_VERIFY_SSL", True),
        delay_min=_float("SCRAPER_DELAY_MIN", 1.5),
        delay_max=_float("SCRAPER_DELAY_MAX", 3.0),
        max_file_mb=_int("SCRAPER_MAX_FILE_MB", 25),
        max_ingest_per_run=_int("SCRAPER_MAX_INGEST_PER_RUN", 5),
        auto_approve_confidence=_float("SCRAPER_AUTO_APPROVE_CONFIDENCE", 0.75),
        trusted_domains=_list("SCRAPER_TRUSTED_DOMAINS", "mai.ru,institutes.mai.ru"),
        auto_approve_confidence_official=_float(
            "SCRAPER_AUTO_APPROVE_CONFIDENCE_OFFICIAL", 0.6
        ),
        tick_seconds=_int("SCRAPER_TICK_SECONDS", 60),
        profile_batch=_int("SCRAPER_PROFILE_BATCH", 2),
        min_reviews_for_profile=_int("SCRAPER_MIN_REVIEWS", 3),
        health_port=_int("SCRAPER_HEALTH_PORT", 9100),
        health_enabled=_bool("SCRAPER_HEALTH_ENABLED", True),
        log_level=_str("SCRAPER_LOG_LEVEL", "INFO").upper(),
        allow_local_domains=_bool("SCRAPER_ALLOW_LOCAL_DOMAINS", False),
        max_depth_default=_int("SCRAPER_MAX_DEPTH", 2),
        max_pages_default=_int("SCRAPER_MAX_PAGES", 50),
    )

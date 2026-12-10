"""Фоновый планировщик: обход по интервалам, ручной запуск, профилирование досье."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Any

from . import repository
from .ai.client import GigaChatJSON, llm_health
from .ai.profiler import build_profile
from .crawler import run_source
from .db import ping as db_ping
from .http.health import start_health_server
from .logging_setup import get_logger, setup_logging
from .settings import Settings, get_settings

logger = get_logger("scheduler")

_state: dict[str, Any] = {
    "started_at": datetime.now(timezone.utc).isoformat(),
    "last_tick": None,
    "last_error": None,
    "runs": 0,
    "profiles": 0,
    "sources_active": 0,
    "queue_pending": 0,
}
_lock = threading.Lock()


def health_state() -> dict[str, Any]:
    with _lock:
        state = dict(_state)
    # Статус LLM: только имена провайдеров и булевы (без ключей).
    try:
        state["llm"] = llm_health(get_settings())
    except Exception:  # noqa: BLE001 — health не должен падать из-за LLM
        state["llm"] = {"error": "unavailable"}
    return state


def profile_pending(settings: Settings) -> int:
    """Обновляет досье преподавателей, у которых появились новые отзывы."""
    ai = GigaChatJSON(settings)
    teacher_ids = repository.teachers_needing_profile(
        settings.min_reviews_for_profile, limit=settings.profile_batch
    )
    done = 0
    for teacher_id in teacher_ids:
        teacher = repository.get_teacher(teacher_id)
        if not teacher:
            continue
        reviews = repository.teacher_reviews_text(teacher_id, limit=25)
        profile = build_profile(
            ai,
            full_name=teacher["full_name"],
            department_code=teacher.get("department_code"),
            academic_degree=teacher.get("academic_degree"),
            bio=teacher.get("bio_raw"),
            reviews=reviews,
        )
        if not profile:
            logger.info("Досье %s пропущено: мало данных", teacher["full_name"])
            continue
        repository.save_profile(teacher_id, profile, teacher.get("reviews_hash") or "")
        done += 1
        logger.info("Досье обновлено: %s (%s)", teacher["full_name"], profile["teaching_style"])
    return done


def profile_teacher(settings: Settings, teacher_id: int) -> dict[str, Any] | None:
    """Принудительное профилирование одного преподавателя (CLI)."""
    teacher = repository.get_teacher(teacher_id)
    if not teacher:
        return None
    reviews = repository.teacher_reviews_text(teacher_id, limit=25)
    profile = build_profile(
        GigaChatJSON(settings),
        full_name=teacher["full_name"],
        department_code=teacher.get("department_code"),
        academic_degree=teacher.get("academic_degree"),
        bio=teacher.get("bio_raw"),
        reviews=reviews,
    )
    if not profile:
        return None
    repository.save_profile(teacher_id, profile, teacher.get("reviews_hash") or "")
    return profile


def tick(settings: Settings) -> None:
    due = repository.due_sources(limit=3)
    for source in due:
        trigger = "manual" if source.get("run_requested_at") else "schedule"
        try:
            run_source(settings, source, trigger=trigger)
        except Exception:  # noqa: BLE001 — планировщик не должен падать
            logger.exception("Обход источника %s упал", source.get("id"))
        with _lock:
            _state["runs"] += 1

    try:
        profiles = profile_pending(settings)
        with _lock:
            _state["profiles"] += profiles
    except Exception:  # noqa: BLE001
        logger.exception("Профилирование досье не удалось")

    # Фаза 3: до-ингест одобренных Telegram-элементов из staging.
    # Не зависит от обхода сайтов (иначе ручное одобрение ждало бы до 168 ч).
    try:
        from .pipeline.staged import ingest_approved_staged

        ingested = ingest_approved_staged(settings)
        with _lock:
            _state["ingested"] = _state.get("ingested", 0) + ingested
    except Exception:  # noqa: BLE001 — staging может быть не смонтирован
        logger.exception("До-ингест одобренных Telegram-элементов не удался")

    with _lock:
        _state["last_tick"] = datetime.now(timezone.utc).isoformat()
        _state["last_error"] = None

    try:
        counters = repository.health_counters()
        with _lock:
            _state.update(counters)
    except Exception:  # noqa: BLE001 — health не должен ломать тик
        logger.debug("Не удалось получить счётчики для health")


def run_forever() -> None:
    setup_logging()
    settings = get_settings()

    if settings.health_enabled:
        start_health_server(settings.health_port, health_state, db_ping)
        logger.info("Health-сервер слушает :%s", settings.health_port)

    logger.info(
        "Планировщик запущен: tick=%ss, llm_provider=%s, auto_approve>=%.2f, max_ingest=%s",
        settings.tick_seconds,
        settings.llm_provider,
        settings.auto_approve_confidence,
        settings.max_ingest_per_run,
    )
    logger.info(
        "LLM: основная=%s (%s), резерв=%s, breaker=%ss — GigaChat строго 1 поток",
        settings.llm_provider,
        settings.llm_model,
        settings.llm_fallback_provider or "нет",
        settings.llm_cooldown_seconds,
    )

    while True:
        try:
            tick(settings)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Тик планировщика упал")
            with _lock:
                _state["last_error"] = f"{type(exc).__name__}: {exc}"
        time.sleep(settings.tick_seconds)

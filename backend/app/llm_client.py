"""Лёгкий LLM-клиент: DeepSeek (основной) + GigaChat (резерв) с авто-фолбэком.

ВАЖНО: модуль НЕ импортирует torch / sentence_transformers / CrossEncoder,
поэтому его можно проверять отдельным процессом (`python -m tests.test_llm_fallback`)
без загрузки ~2 ГБ ML-моделей.

Поведение:
* цепочка провайдеров `[LLM_PROVIDER, LLM_FALLBACK_PROVIDER]` (`""` / `none` / `off`
  или совпадение с основным → фолбэк выключен);
* переход на резерв при HTTP `401/402/403/429/5xx`, таймаутах, сетевых ошибках и при
  отсутствии ключа у основного провайдера;
* circuit-breaker: после «жёсткой» ошибки (`401/402/403`) провайдер пропускается
  `LLM_COOLDOWN_SECONDS` секунд (по умолчанию 300), после транзиентной — не дольше 30 с;
* GigaChat вызывается строго по одному запросу: `asyncio.Semaphore(1)` для async-пути
  и `threading.Lock()` для синхронного (лимит «1 поток» у физлиц Сбера);
* провайдер, ответивший в ТЕКУЩЕМ вызове, хранится в `contextvars` (`provider_used()`),
  глобальная статистика — в `llm_status()` для `/health/ready`.

Заголовок `Authorization` (API-ключ) не попадает ни в логи, ни в тексты исключений.
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
import random
import threading
import time
import weakref
from typing import Any

import httpx

from .config import settings

logger = logging.getLogger(__name__)

# Статусы, при которых имеет смысл повторить запрос у того же провайдера.
RETRY_STATUS = {429, 500, 502, 503, 504}
# «Жёсткие» ошибки: ключ битый/просроченный или кончились средства — ждать бессмысленно.
HARD_STATUS = {401, 402, 403}
MAX_RETRIES = 3
BACKOFF_BASE = 2.0
# Потолок паузы для транзиентных ошибок (429/5xx/таймаут).
SLOW_COOLDOWN_CAP = 30.0

PROVIDERS = {"deepseek", "gigachat"}
DISABLED_VALUES = {"", "none", "off", "disabled", "no"}

# Провайдер, ответивший в текущем вызове. У каждой задачи своё значение, поэтому
# параллельные `/search/ai` не перетирают друг другу поле `llm_provider`.
_current_provider: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "llm_current_provider", default=None
)

# Клиенты GigaChat по каждому host (async-клиент привязан к своему event loop).
_giga_sync_clients: dict[str, Any] = {}
_giga_async_clients: dict[str, Any] = {}
_giga_async_loop: Any = None
# «Липкий» выбор рабочего host: если официальный endpoint отдаёт 401/403,
# запоминаем резервный и больше не тратим запрос на проверку.
_giga_preferred_host: str | None = None
_giga_clients_lock = threading.Lock()
_giga_sync_lock = threading.Lock()
# Семафор на каждый event loop: переиспользование одного семафора между loop'ами
# даёт RuntimeError «bound to a different loop».
_giga_gates: "weakref.WeakKeyDictionary[Any, asyncio.Semaphore]" = weakref.WeakKeyDictionary()

_state_lock = threading.Lock()
_breaker_until: dict[str, float] = {}
_stats: dict[str, Any] = {"last_provider": None, "successes": 0, "fallbacks": 0}


class LLMUnavailable(RuntimeError):
    """Провайдер недоступен: сеть, таймаут, квота или исчерпаны повторы."""

    def __init__(
        self, message: str, *, provider: str | None = None, status: int | None = None
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.status = status


def provider() -> str:
    """Основной провайдер: `deepseek` | `gigachat` | `stub` (мусор → deepseek)."""
    value = (settings.llm_provider or "deepseek").strip().lower()
    return value if value in PROVIDERS | {"stub"} else "deepseek"


def fallback_provider() -> str | None:
    """Резервный провайдер или None: пусто/`none`/равен основному/`stub` → выключен."""
    primary = provider()
    if primary == "stub":
        return None
    raw = getattr(settings, "llm_fallback_provider", "gigachat") or ""
    value = str(raw).strip().lower()
    if value in DISABLED_VALUES or value == primary or value not in PROVIDERS:
        return None
    return value


def provider_chain() -> list[str]:
    """Цепочка вызовов: основной, затем резерв (без дублей)."""
    chain: list[str] = []
    primary = provider()
    if primary != "stub":
        chain.append(primary)
    fallback = fallback_provider()
    if fallback and fallback not in chain:
        chain.append(fallback)
    return chain


def _configured(name: str | None) -> bool:
    """Задан ли ключ у провайдера (значения ключей нигде не логируются)."""
    if name == "deepseek":
        return bool(settings.deepseek_api_key)
    if name == "gigachat":
        return bool(settings.gigachat_credentials)
    return False


def deepseek_enabled() -> bool:
    """DeepSeek участвует в цепочке и ключ задан (совместимость со старым API)."""
    return "deepseek" in provider_chain() and _configured("deepseek")


def _chat_url() -> str:
    return f"{settings.deepseek_base_url.rstrip('/')}/chat/completions"


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {settings.deepseek_api_key}",
        "Content-Type": "application/json",
    }


def _payload(messages: list[dict[str, str]], temperature: float, json_mode: bool) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": settings.deepseek_model,
        "messages": messages,
        "temperature": temperature,
        "stream": False,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    return payload


def _backoff(attempt: int) -> float:
    return BACKOFF_BASE**attempt + random.uniform(0, 0.5)


def _extract_content(response: httpx.Response) -> str:
    data = response.json()
    choices = data.get("choices") or []
    if not choices:
        raise LLMUnavailable("DeepSeek вернул пустой список choices", provider="deepseek")
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, list):
        content = "".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict)
        )
    text = str(content or "").strip()
    if not text:
        raise LLMUnavailable("DeepSeek вернул пустой ответ", provider="deepseek")
    return text


def _status_error(status_code: int) -> LLMUnavailable:
    return LLMUnavailable(
        f"DeepSeek HTTP {status_code}", provider="deepseek", status=status_code
    )



async def deepseek_chat(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.0,
    json_mode: bool = False,
    retries: int = MAX_RETRIES,
) -> str:
    """Один вызов DeepSeek (async) с повторами на 429/5xx и сетевых ошибках."""
    if not settings.deepseek_api_key:
        raise LLMUnavailable("DEEPSEEK_API_KEY не задан", provider="deepseek")

    url = _chat_url()
    payload = _payload(messages, temperature, json_mode)
    timeout = httpx.Timeout(settings.deepseek_timeout)

    async with httpx.AsyncClient(timeout=timeout) as client:
        for attempt in range(1, retries + 1):
            try:
                response = await client.post(url, json=payload, headers=_headers())
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt < retries:
                    await asyncio.sleep(_backoff(attempt))
                    continue
                raise LLMUnavailable(f"DeepSeek сеть: {type(exc).__name__}", provider="deepseek") from exc

            if response.status_code in RETRY_STATUS:
                if attempt < retries:
                    await asyncio.sleep(_backoff(attempt))
                    continue
                raise _status_error(response.status_code)

            if response.status_code >= 400:
                raise _status_error(response.status_code)

            return _extract_content(response)

    raise LLMUnavailable("DeepSeek недоступен", provider="deepseek")


def deepseek_chat_sync(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.0,
    json_mode: bool = False,
    retries: int = MAX_RETRIES,
) -> str:
    """Тот же вызов для синхронного контекста (Celery worker)."""
    if not settings.deepseek_api_key:
        raise LLMUnavailable("DEEPSEEK_API_KEY не задан", provider="deepseek")

    url = _chat_url()
    payload = _payload(messages, temperature, json_mode)
    timeout = httpx.Timeout(settings.deepseek_timeout)

    with httpx.Client(timeout=timeout) as client:
        for attempt in range(1, retries + 1):
            try:
                response = client.post(url, json=payload, headers=_headers())
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt < retries:
                    time.sleep(_backoff(attempt))
                    continue
                raise LLMUnavailable(f"DeepSeek сеть: {type(exc).__name__}", provider="deepseek") from exc

            if response.status_code in RETRY_STATUS:
                if attempt < retries:
                    time.sleep(_backoff(attempt))
                    continue
                raise _status_error(response.status_code)

            if response.status_code >= 400:
                raise _status_error(response.status_code)

            return _extract_content(response)

    raise LLMUnavailable("DeepSeek недоступен")


# --- GigaChat (SDK) ---------------------------------------------------------
# OAuth-токен SDK запрашивает сам на `AUTH_URL = https://ngw.devices.sberbank.ru:9443/api/v2/oauth`
# и кэширует внутри инстанса до истечения (~30 мин), поэтому клиент создаётся один раз.


def _giga_kwargs(base_url: str) -> dict[str, Any]:
    return {
        "base_url": base_url,
        "credentials": settings.gigachat_credentials,
        "scope": settings.gigachat_scope,
        "model": settings.gigachat_model,
        "timeout": settings.gigachat_timeout,
        "verify_ssl_certs": settings.gigachat_verify_ssl,
    }


def _giga_hosts() -> list[str]:
    """Host-ы GigaChat по приоритету: рабочий (или основной) → резервный."""
    primary = settings.gigachat_base_url
    hosts = [_giga_preferred_host or primary]
    secondary = (getattr(settings, "gigachat_fallback_base_url", None) or "").strip()
    if secondary and secondary not in hosts:
        hosts.append(secondary)
    return hosts


def _remember_host(host: str) -> None:
    global _giga_preferred_host
    if _giga_preferred_host != host:
        _giga_preferred_host = host
        logger.info("GigaChat: рабочий host — %s", host)


def _new_giga_client(base_url: str):
    from gigachat import GigaChat  # ленивый импорт: без сети и без torch

    return GigaChat(**_giga_kwargs(base_url))


def _get_giga_sync(base_url: str):
    """Синхронный инстанс SDK на host (Celery worker, скрипты)."""
    client = _giga_sync_clients.get(base_url)
    if client is None:
        with _giga_clients_lock:
            client = _giga_sync_clients.get(base_url)
            if client is None:
                client = _new_giga_client(base_url)
                _giga_sync_clients[base_url] = client
                logger.info(
                    "GigaChat: sync-клиент создан (host=%s, model=%s)",
                    base_url,
                    settings.gigachat_model,
                )
    return client


def _get_giga_async(base_url: str):
    """Async-инстанс SDK на host — отдельный и привязанный к текущему event loop.

    `httpx.AsyncClient` внутри SDK нельзя переиспользовать в другом loop
    («Event loop is closed» / «bound to a different loop»), поэтому при смене loop
    кэш пересоздаётся. В проде (uvicorn) loop один → клиент один, OAuth-токен
    переиспользуется. Синхронный и асинхронный инстансы не смешиваются.
    """
    global _giga_async_loop
    loop = asyncio.get_running_loop()
    with _giga_clients_lock:
        if _giga_async_loop is not loop:
            _giga_async_clients.clear()
            _giga_async_loop = loop
        client = _giga_async_clients.get(base_url)
        if client is None:
            client = _new_giga_client(base_url)
            _giga_async_clients[base_url] = client
            logger.info(
                "GigaChat: async-клиент создан для event loop %s (host=%s, model=%s)",
                id(loop),
                base_url,
                settings.gigachat_model,
            )
    return client


def _giga_gate() -> asyncio.Semaphore:
    """Лимит «1 запрос в GigaChat» (физлицо Сбера): семафор на каждый event loop."""
    loop = asyncio.get_running_loop()
    gate = _giga_gates.get(loop)
    if gate is None:
        gate = asyncio.Semaphore(1)
        _giga_gates[loop] = gate
    return gate


def _giga_content(response) -> str:
    if hasattr(response, "choices") and response.choices:
        content = response.choices[0].message.content
    else:
        content = response.messages[0].content
    if isinstance(content, str):
        return content
    # gigachat SDK 0.2.x отдаёт pydantic-объекты ChatContentPart, а не dict.
    parts: list[str] = []
    for item in content or []:
        if isinstance(item, dict):
            parts.append(str(item.get("text", "")))
        else:
            parts.append(str(getattr(item, "text", "") or ""))
    return "".join(parts)


def _giga_payload(messages: list[dict[str, str]], temperature: float) -> dict[str, Any]:
    return {"messages": messages, "temperature": temperature}


def _giga_error(exc: Exception) -> LLMUnavailable:
    """Ошибка SDK/сети → `LLMUnavailable` со статусом (если он есть)."""
    status = getattr(exc, "status_code", None)
    if not isinstance(status, int):
        status = getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(status, int):
        return LLMUnavailable(f"GigaChat HTTP {status}", provider="gigachat", status=status)
    return LLMUnavailable(f"GigaChat {type(exc).__name__}", provider="gigachat")


async def gigachat_chat(messages: list[dict[str, str]], *, temperature: float = 0.0) -> str:
    """Один вызов GigaChat (async): семафор 1 + авто-переключение host при 401/403."""
    if not settings.gigachat_credentials:
        raise LLMUnavailable("GIGACHAT_CREDENTIALS не задан", provider="gigachat")
    gate = _giga_gate()
    hosts = _giga_hosts()
    last_error: LLMUnavailable | None = None
    for index, host in enumerate(hosts):
        client = _get_giga_async(host)
        if gate.locked():
            logger.info("GigaChat занят: запрос ждёт освобождения (лимит 1 поток)")
        try:
            async with gate:
                response = await client.achat.create(_giga_payload(messages, temperature))
                text = _giga_content(response).strip()
        except LLMUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 — SDK/сеть/квоты
            error = _giga_error(exc)
            if error.status in HARD_STATUS and index < len(hosts) - 1:
                logger.warning(
                    "GigaChat host %s → %s, пробую резервный host %s",
                    host,
                    error,
                    hosts[index + 1],
                )
                last_error = error
                continue
            raise error from exc
        if not text:
            raise LLMUnavailable("GigaChat вернул пустой ответ", provider="gigachat")
        _remember_host(host)
        return text
    raise last_error or LLMUnavailable("GigaChat недоступен", provider="gigachat")


def gigachat_chat_sync(messages: list[dict[str, str]], *, temperature: float = 0.0) -> str:
    """Тот же вызов для синхронного контекста (Celery worker): `threading.Lock` + host-фолбэк."""
    if not settings.gigachat_credentials:
        raise LLMUnavailable("GIGACHAT_CREDENTIALS не задан", provider="gigachat")
    hosts = _giga_hosts()
    last_error: LLMUnavailable | None = None
    for index, host in enumerate(hosts):
        client = _get_giga_sync(host)
        if _giga_sync_lock.locked():
            logger.info("GigaChat (sync) занят: ждём освобождения (лимит 1 поток)")
        try:
            with _giga_sync_lock:
                response = client.chat.create(_giga_payload(messages, temperature))
                text = _giga_content(response).strip()
        except LLMUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            error = _giga_error(exc)
            if error.status in HARD_STATUS and index < len(hosts) - 1:
                logger.warning(
                    "GigaChat host %s → %s, пробую резервный host %s",
                    host,
                    error,
                    hosts[index + 1],
                )
                last_error = error
                continue
            raise error from exc
        if not text:
            raise LLMUnavailable("GigaChat вернул пустой ответ", provider="gigachat")
        _remember_host(host)
        return text
    raise last_error or LLMUnavailable("GigaChat недоступен", provider="gigachat")


# --- circuit-breaker и статус -------------------------------------------------


def _cooldown_seconds(status: int | None) -> float:
    window = float(getattr(settings, "llm_cooldown_seconds", 300.0) or 0.0)
    if window <= 0:
        return 0.0
    if status in HARD_STATUS:
        return window
    return min(window, SLOW_COOLDOWN_CAP)


def breaker_remaining(name: str | None) -> float:
    """Сколько секунд провайдер ещё пропускается (0 — доступен)."""
    if not name:
        return 0.0
    with _state_lock:
        until = _breaker_until.get(name, 0.0)
    return max(0.0, until - time.monotonic())


def _note_failure(name: str, status: int | None) -> None:
    seconds = _cooldown_seconds(status)
    if seconds <= 0:
        return
    with _state_lock:
        _breaker_until[name] = time.monotonic() + seconds
    logger.warning(
        "LLM %s недоступен (status=%s): пауза %.0f c, следующие запросы сразу идут в резерв",
        name,
        status if status is not None else "network",
        seconds,
    )


def _note_success(name: str, *, used_fallback: bool) -> None:
    with _state_lock:
        _breaker_until.pop(name, None)
        _stats["last_provider"] = name
        _stats["successes"] += 1
        if used_fallback:
            _stats["fallbacks"] += 1
    _current_provider.set(name)


def provider_used() -> str | None:
    """Провайдер, ответивший в ТЕКУЩЕМ вызове (contextvars — без гонки)."""
    return _current_provider.get()


def llm_status() -> dict[str, Any]:
    """Статус провайдеров для `/health/ready`: только имена и булевы, без секретов."""
    primary = provider()
    fallback = fallback_provider()
    with _state_lock:
        last = _stats["last_provider"]
        fallbacks_total = _stats["fallbacks"]
    return {
        "primary": {
            "provider": primary,
            "configured": _configured(primary),
            "cooldown": round(breaker_remaining(primary), 1),
        },
        "fallback": {
            "provider": fallback,
            "configured": _configured(fallback),
            "cooldown": round(breaker_remaining(fallback), 1),
        },
        "last_provider": last,
        "fallbacks_total": fallbacks_total,
    }


def reset_runtime_state() -> None:
    """Сброс клиентов/breaker/статистики (тесты и ручная диагностика)."""
    global _giga_async_loop, _giga_preferred_host
    with _state_lock:
        _breaker_until.clear()
        _stats["last_provider"] = None
        _stats["successes"] = 0
        _stats["fallbacks"] = 0
    _current_provider.set(None)
    with _giga_clients_lock:
        _giga_sync_clients.clear()
        _giga_async_clients.clear()
        _giga_async_loop = None
        _giga_preferred_host = None
    _giga_gates.clear()


def _with_json_hint(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    """GigaChat не понимает `response_format` — гарантируем слово JSON в промпте."""
    if any("json" in str(item.get("content", "")).lower() for item in messages):
        return messages
    patched = [dict(item) for item in messages]
    if patched:
        patched[-1]["content"] = (
            f"{patched[-1].get('content', '')}\n\nВерни ответ строго в формате JSON-объекта."
        )
    return patched


async def _call_async(
    name: str,
    messages: list[dict[str, str]],
    *,
    temperature: float,
    json_mode: bool,
) -> str:
    if name == "gigachat":
        prepared = _with_json_hint(messages) if json_mode else messages
        return await gigachat_chat(prepared, temperature=temperature)
    return await deepseek_chat(messages, temperature=temperature, json_mode=json_mode)


def _call_sync(
    name: str,
    messages: list[dict[str, str]],
    *,
    temperature: float,
    json_mode: bool,
) -> str:
    if name == "gigachat":
        prepared = _with_json_hint(messages) if json_mode else messages
        return gigachat_chat_sync(prepared, temperature=temperature)
    return deepseek_chat_sync(messages, temperature=temperature, json_mode=json_mode)


async def chat(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.0,
    json_mode: bool = False,
) -> str:
    """Ответ LLM: основной провайдер, при сбое — резерв (см. `provider_chain`)."""
    chain = provider_chain()
    if not chain:
        raise LLMUnavailable("LLM отключён: LLM_PROVIDER=stub или провайдер не задан")
    primary = chain[0]
    reasons: list[str] = []

    for name in chain:
        if not _configured(name):
            reasons.append(f"{name}: ключ не задан")
            logger.debug("LLM %s пропущен: ключ не задан", name)
            continue
        wait = breaker_remaining(name)
        if wait > 0:
            reasons.append(f"{name}: пауза {wait:.0f} c")
            logger.debug("LLM %s в паузе ещё %.0f c — пропускаю", name, wait)
            continue
        try:
            text = await _call_async(
                name, messages, temperature=temperature, json_mode=json_mode
            )
        except LLMUnavailable as exc:
            _note_failure(name, exc.status)
            reasons.append(f"{name}: {exc}")
            if name != chain[-1]:
                logger.warning("LLM %s недоступен (%s) → пробую резерв", name, exc)
            continue
        _note_success(name, used_fallback=name != primary)
        if name != primary:
            logger.warning(
                "LLM: ответил резервный провайдер %s (основной %s недоступен)", name, primary
            )
        else:
            logger.debug("LLM: ответил провайдер %s", name)
        return text

    message = "; ".join(reasons) if reasons else "провайдеры не настроены"
    raise LLMUnavailable(f"все LLM-провайдеры недоступны: {message}")


def chat_sync(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.0,
    json_mode: bool = False,
    providers: list[str] | None = None,
) -> str:
    """Синхронный вариант `chat` для Celery worker (GigaChat под `threading.Lock`).

    `providers` — явный список провайдеров (override цепочки). Нужен фоновым
    задачам, которые НЕ должны тратить платный DeepSeek: `extract_metadata_sync`
    в `worker` вызывает GigaChat (`WORKER_LLM_PROVIDER=gigachat`).
    """
    if providers is not None:
        chain = [name for name in providers if name in PROVIDERS]
    else:
        chain = provider_chain()
    if not chain:
        raise LLMUnavailable("LLM отключён: LLM_PROVIDER=stub или провайдер не задан")
    primary = chain[0]
    reasons: list[str] = []

    for name in chain:
        if not _configured(name):
            reasons.append(f"{name}: ключ не задан")
            continue
        wait = breaker_remaining(name)
        if wait > 0:
            reasons.append(f"{name}: пауза {wait:.0f} c")
            continue
        try:
            text = _call_sync(name, messages, temperature=temperature, json_mode=json_mode)
        except LLMUnavailable as exc:
            _note_failure(name, exc.status)
            reasons.append(f"{name}: {exc}")
            if name != chain[-1]:
                logger.warning("LLM %s недоступен (%s) → пробую резерв", name, exc)
            continue
        _note_success(name, used_fallback=name != primary)
        if name != primary:
            logger.warning(
                "LLM: ответил резервный провайдер %s (основной %s недоступен)", name, primary
            )
        return text

    message = "; ".join(reasons) if reasons else "провайдеры не настроены"
    raise LLMUnavailable(f"все LLM-провайдеры недоступны: {message}")

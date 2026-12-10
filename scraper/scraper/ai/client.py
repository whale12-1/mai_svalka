"""Устойчивый JSON-клиент LLM (DeepSeek ↔ GigaChat): фолбэк, breaker, retry, stub-режим.

Цепочка провайдеров: `llm_provider` → `llm_fallback_provider` (пусто → фолбэк выключен).
При HTTP `401/402/403/429/5xx`, таймауте, сетевой ошибке или отсутствии ключа у основного
провайдера вызов автоматически уходит в резерв. После «жёсткой» ошибки (402 «кончились
средства», 401/403 «битый ключ») провайдер пропускается `llm_cooldown_seconds` секунд.

GigaChat вызывается строго по одному запросу на процесс (`threading.Lock`) — лимит
«1 поток» у физлиц Сбера. Ключи не попадают ни в логи, ни в тексты исключений.
"""
from __future__ import annotations

import json
import random
import threading
import time
import uuid
from typing import Any

import httpx

from ..logging_setup import get_logger
from ..settings import Settings

logger = get_logger("ai.client")

# «Жёсткие» ошибки: ключ битый/просроченный или кончились средства.
HARD_STATUS = {401, 402, 403}
# Потолок паузы для транзиентных ошибок (429/5xx/таймаут).
SLOW_COOLDOWN_CAP = 30.0

# Лимит «1 одновременный запрос в GigaChat» (физлицо Сбера) — на процесс.
_GIGACHAT_LOCK = threading.Lock()
_breaker_lock = threading.Lock()
_breaker_until: dict[str, float] = {}


class LLMError(RuntimeError):
    """Провайдер недоступен: сеть, таймаут, квота или неверный ключ."""

    def __init__(
        self, message: str, *, provider: str | None = None, status: int | None = None
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.status = status


def _configured(settings: Settings, name: str | None) -> bool:
    if name == "deepseek":
        return bool(settings.deepseek_api_key)
    if name == "gigachat":
        return bool(settings.gigachat_credentials)
    return False


def _chain(settings: Settings) -> list[str]:
    """Основной, затем резерв (пустой резерв/совпадение со основным → без фолбэка)."""
    primary = settings.llm_provider
    if primary not in {"deepseek", "gigachat"}:
        return []
    chain = [primary]
    fallback = getattr(settings, "llm_fallback_provider", "")
    if fallback in {"deepseek", "gigachat"} and fallback != primary:
        chain.append(fallback)
    return chain


def _cooldown_seconds(settings: Settings, status: int | None) -> float:
    window = float(getattr(settings, "llm_cooldown_seconds", 300.0) or 0.0)
    if window <= 0:
        return 0.0
    return window if status in HARD_STATUS else min(window, SLOW_COOLDOWN_CAP)


def breaker_remaining(name: str | None) -> float:
    """Сколько секунд провайдер ещё пропускается (0 — доступен)."""
    if not name:
        return 0.0
    with _breaker_lock:
        until = _breaker_until.get(name, 0.0)
    return max(0.0, until - time.monotonic())


def _note_failure(settings: Settings, name: str, status: int | None) -> None:
    seconds = _cooldown_seconds(settings, status)
    if seconds <= 0:
        return
    with _breaker_lock:
        _breaker_until[name] = time.monotonic() + seconds
    logger.warning(
        "LLM %s недоступен (status=%s): пауза %.0f c, следующие вызовы сразу идут в резерв",
        name,
        status if status is not None else "network",
        seconds,
    )


def reset_breaker() -> None:
    """Сброс breaker'а (тесты и ручная диагностика)."""
    with _breaker_lock:
        _breaker_until.clear()


def _gigachat_error(exc: Exception) -> LLMError:
    """Ошибка SDK/сети → `LLMError` со статусом (если он есть в исключении)."""
    status = getattr(exc, "status_code", None)
    if not isinstance(status, int):
        status = getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(status, int):
        return LLMError(f"GigaChat HTTP {status}", provider="gigachat", status=status)
    return LLMError(f"GigaChat {type(exc).__name__}", provider="gigachat")


def llm_health(settings: Settings) -> dict[str, Any]:
    """Статус провайдеров для `/health`: только имена и булевы, без секретов."""
    chain = _chain(settings)
    primary = settings.llm_provider
    fallback = chain[1] if len(chain) > 1 else ""
    return {
        "primary": {
            "provider": primary,
            "configured": _configured(settings, primary),
            "cooldown": round(breaker_remaining(primary), 1),
        },
        "fallback": {
            "provider": fallback or None,
            "configured": _configured(settings, fallback),
            "cooldown": round(breaker_remaining(fallback), 1),
        },
    }


def find_json_object(text: str) -> str | None:
    """Извлекает первый сбалансированный JSON-объект из ответа модели."""
    if not text:
        return None
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def parse_llm_json(text: str) -> dict[str, Any] | None:
    cleaned = (text or "").replace("```json", "").replace("```", "").strip()
    for candidate in (cleaned, find_json_object(cleaned)):
        if not candidate:
            continue
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            continue
    return None


class GigaChatJSON:
    """Тонкая обёртка над LLM (без torch/локальных моделей).

    Имя класса сохранено ради обратной совместимости импортов; внутри поддерживаются
    провайдеры `deepseek` (OpenAI-совместимый API через httpx) и `gigachat` (SDK).
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._clients: dict[str, Any] = {}
        self._preferred_host: str | None = None
        self._last_call = 0.0
        self._provider_logged = False
        # Провайдер, который реально ответил в последнем вызове (для логов/health).
        self.provider_used: str | None = None

    @property
    def chain(self) -> list[str]:
        return _chain(self.settings)

    @property
    def available(self) -> bool:
        """Есть ли хоть один провайдер с ключом (stub → False, сеть не трогаем)."""
        return any(_configured(self.settings, name) for name in self.chain)

    def _model_for(self, name: str) -> str:
        return (
            self.settings.deepseek_model
            if name == "deepseek"
            else self.settings.gigachat_model
        )

    def _giga_hosts(self) -> list[str]:
        """Host-ы GigaChat по приоритету: рабочий (или основной) → резервный."""
        primary = self.settings.gigachat_base_url
        hosts = [self._preferred_host or primary]
        secondary = (self.settings.gigachat_fallback_base_url or "").strip()
        if secondary and secondary not in hosts:
            hosts.append(secondary)
        return hosts

    def _get_client(self, base_url: str | None = None):
        host = base_url or self.settings.gigachat_base_url
        client = self._clients.get(host)
        if client is None:
            from gigachat import GigaChat

            client = GigaChat(
                base_url=host,
                credentials=self.settings.gigachat_credentials,
                scope=self.settings.gigachat_scope,
                verify_ssl_certs=self.settings.gigachat_verify_ssl,
                model=self.settings.gigachat_model,
                timeout=self.settings.gigachat_timeout,
            )
            self._clients[host] = client
        return client

    def _throttle(self) -> None:
        rps = max(self.settings.llm_rps, 0.01)
        min_interval = 1.0 / rps
        elapsed = time.monotonic() - self._last_call
        if elapsed < min_interval:
            time.sleep(min_interval - elapsed)
        self._last_call = time.monotonic()

    def _call(self, system: str, user: str) -> str:
        """Основной провайдер → резерв; причины сбоев копятся в общем исключении."""
        self._throttle()
        chain = self.chain
        if not chain:
            raise LLMError("LLM отключён: llm_provider=stub или провайдер не задан")
        primary = chain[0]
        reasons: list[str] = []

        for name in chain:
            if not _configured(self.settings, name):
                reasons.append(f"{name}: ключ не задан")
                logger.debug("LLM %s пропущен: ключ не задан", name)
                continue
            wait = breaker_remaining(name)
            if wait > 0:
                reasons.append(f"{name}: пауза {wait:.0f} c")
                logger.debug("LLM %s в паузе ещё %.0f c — пропускаю", name, wait)
                continue
            try:
                text = (
                    self._call_deepseek(system, user)
                    if name == "deepseek"
                    else self._call_gigachat(system, user)
                )
            except Exception as exc:  # noqa: BLE001 — сеть/квоты/неожиданная ошибка SDK
                error = (
                    exc
                    if isinstance(exc, LLMError)
                    else LLMError(f"{name} {type(exc).__name__}", provider=name)
                )
                _note_failure(self.settings, name, error.status)
                reasons.append(f"{name}: {error}")
                if name != chain[-1]:
                    logger.warning("LLM %s недоступен (%s) → пробую резерв", name, error)
                continue
            self.provider_used = name
            self._log_provider(name)
            if name != primary:
                logger.warning(
                    "LLM: ответил резервный провайдер %s (основной %s недоступен)",
                    name,
                    primary,
                )
            return text

        message = "; ".join(reasons) if reasons else "провайдеры не настроены"
        raise LLMError(f"все LLM-провайдеры недоступны: {message}")

    def _log_provider(self, name: str) -> None:
        if not self._provider_logged:
            self._provider_logged = True
            logger.info(
                "LLM-провайдер: %s (модель %s), резерв: %s",
                name,
                self._model_for(name),
                self.chain[1] if len(self.chain) > 1 else "нет",
            )

    @staticmethod
    def _ensure_json_word(system: str, user: str) -> str:
        """DeepSeek JSON-режим требует слово `json` в промпте (иначе HTTP 400)."""
        if "json" in f"{system}\n{user}".lower():
            return user
        return f"{user}\n\nВерни ответ строго в формате JSON-объекта."

    def _call_deepseek(self, system: str, user: str) -> str:
        """OpenAI-совместимый вызов DeepSeek: строгий JSON-режим, temperature=0."""
        if not self.settings.deepseek_api_key:
            raise LLMError("DEEPSEEK_API_KEY не задан", provider="deepseek")
        url = f"{self.settings.deepseek_base_url.rstrip('/')}/chat/completions"
        payload = {
            "model": self.settings.deepseek_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": self._ensure_json_word(system, user)},
            ],
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "stream": False,
        }
        # Заголовок Authorization (ключ) не попадает ни в логи, ни в тексты ошибок.
        headers = {
            "Authorization": f"Bearer {self.settings.deepseek_api_key}",
            "Content-Type": "application/json",
        }
        try:
            with httpx.Client(timeout=self.settings.llm_timeout) as client:
                response = client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            choices = (response.json() or {}).get("choices") or []
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code if exc.response is not None else None
            raise LLMError(
                f"DeepSeek HTTP {status}", provider="deepseek", status=status
            ) from exc
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise LLMError(
                f"DeepSeek сеть: {type(exc).__name__}", provider="deepseek"
            ) from exc
        if not choices:
            raise LLMError("DeepSeek: пустой список choices", provider="deepseek")
        content = (choices[0].get("message") or {}).get("content")
        if isinstance(content, list):
            text = "".join(
                str(part.get("text", "")) for part in content if isinstance(part, dict)
            )
        else:
            text = str(content or "")
        text = text.strip()
        if not text:
            raise LLMError("DeepSeek вернул пустой ответ", provider="deepseek")
        return text

    @staticmethod
    def _giga_content(response: Any) -> str:
        """Текст ответа SDK: `choices[0].message.content` или `messages[0].content`."""
        if hasattr(response, "choices") and response.choices:
            content = response.choices[0].message.content
        else:
            content = response.messages[0].content

        if isinstance(content, str):
            text = content
        else:
            # gigachat SDK 0.2.x: content = [ChatContentPart(text=...)] (pydantic-объекты,
            # а не dict — поэтому getattr, а не .get()).
            parts: list[str] = []
            for item in content or []:
                if isinstance(item, dict):
                    parts.append(str(item.get("text", "")))
                else:
                    parts.append(str(getattr(item, "text", "") or ""))
            text = "".join(parts)
        return text.strip()

    def _call_gigachat(self, system: str, user: str) -> str:
        """GigaChat через SDK: 1 одновременный запрос + авто-переключение host при 401/403."""
        if not self.settings.gigachat_credentials:
            raise LLMError("GIGACHAT_CREDENTIALS не задан", provider="gigachat")
        hosts = self._giga_hosts()
        last_error: LLMError | None = None

        for index, host in enumerate(hosts):
            client = self._get_client(host)
            if _GIGACHAT_LOCK.locked():
                logger.info("GigaChat занят: ждём освобождения (лимит 1 поток)")
            try:
                with _GIGACHAT_LOCK:
                    response = client.chat.create(
                        {
                            "messages": [
                                {"role": "system", "content": system},
                                {"role": "user", "content": user},
                            ],
                            "temperature": 0.0,
                        }
                    )
            except Exception as exc:  # noqa: BLE001 — SDK/сеть/квоты
                error = _gigachat_error(exc)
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

            text = self._giga_content(response)
            if not text:
                raise LLMError("GigaChat вернул пустой ответ", provider="gigachat")
            if self._preferred_host != host:
                self._preferred_host = host
                logger.info("GigaChat: рабочий host — %s", host)
            return text

        raise last_error or LLMError("GigaChat недоступен", provider="gigachat")

    def complete_json(
        self,
        system: str,
        user: str,
        *,
        stub: dict[str, Any] | None = None,
        retries: int = 3,
    ) -> dict[str, Any]:
        """Возвращает dict. При недоступности LLM/провале — stub или {}."""
        if not self.available:
            return dict(stub or {})

        prompt = user
        for attempt in range(1, retries + 1):
            try:
                raw = self._call(system, prompt)
            except Exception as exc:  # noqa: BLE001 — сеть/квоты/HTTP 429 и 5xx провайдера
                logger.warning("LLM ошибка (попытка %s/%s): %s", attempt, retries, exc)
                if attempt < retries:
                    time.sleep(2**attempt + random.uniform(0, 1))
                    continue
                return dict(stub or {})

            data = parse_llm_json(raw)
            if data is not None:
                return data

            logger.warning(
                "LLM вернул невалидный JSON (попытка %s/%s): %r",
                attempt,
                retries,
                (raw or "")[:400],
            )
            prompt = (
                f"{user}\n\nТвой предыдущий ответ был невалидным JSON. "
                "Верни ТОЛЬКО валидный JSON-объект по схеме, без текста вокруг."
            )

        return dict(stub or {})

    @staticmethod
    def nonce() -> str:
        return uuid.uuid4().hex[:8]

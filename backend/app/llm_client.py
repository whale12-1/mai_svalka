"""Лёгкий LLM-клиент: DeepSeek (OpenAI-совместимый API) + резервный GigaChat.

ВАЖНО: модуль НЕ импортирует torch / sentence_transformers / CrossEncoder,
поэтому его можно проверять в отдельном процессе (`python -c "from app.llm_client ..."`)
без загрузки ~2 ГБ ML-моделей.

Провайдер выбирается переменной `LLM_PROVIDER`:
* `deepseek` — основной, POST `{DEEPSEEK_BASE_URL}/chat/completions` через httpx;
  при таймаутах/429/5xx — 3 попытки с экспоненциальным backoff, затем откат на GigaChat;
* `gigachat` — прежнее поведение (SDK gigachat), без обращений к DeepSeek.

Заголовок `Authorization` (API-ключ) не попадает ни в логи, ни в тексты исключений.
"""
from __future__ import annotations

import asyncio
import os
import random
import time
from typing import Any

import httpx

from .config import settings

# Статусы, при которых имеет смысл повторить запрос.
RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_RETRIES = 3
BACKOFF_BASE = 2.0

_giga_client = None
_provider_logged = False


class LLMUnavailable(RuntimeError):
    """Провайдер недоступен: сеть, таймаут или исчерпаны повторы."""


def provider() -> str:
    """Активный провайдер: `deepseek` | `gigachat` (неизвестное значение → gigachat)."""
    value = (settings.llm_provider or "gigachat").strip().lower()
    return value if value in {"deepseek", "gigachat"} else "gigachat"


def deepseek_enabled() -> bool:
    return provider() == "deepseek" and bool(settings.deepseek_api_key)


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
        raise LLMUnavailable("DeepSeek вернул пустой список choices")
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, list):
        content = "".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict)
        )
    text = str(content or "").strip()
    if not text:
        raise LLMUnavailable("DeepSeek вернул пустой ответ")
    return text


def _log_provider_once() -> None:
    global _provider_logged
    if not _provider_logged:
        _provider_logged = True
        print(f"[llm] провайдер=deepseek модель={settings.deepseek_model}")


def _status_error(status_code: int) -> LLMUnavailable:
    return LLMUnavailable(f"DeepSeek HTTP {status_code}")


async def deepseek_chat(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.0,
    json_mode: bool = False,
    retries: int = MAX_RETRIES,
) -> str:
    """Один вызов DeepSeek (async) с повторами на 429/5xx и сетевых ошибках."""
    if not settings.deepseek_api_key:
        raise LLMUnavailable("DEEPSEEK_API_KEY не задан")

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
                raise LLMUnavailable(f"DeepSeek сеть: {type(exc).__name__}") from exc

            if response.status_code in RETRY_STATUS:
                if attempt < retries:
                    await asyncio.sleep(_backoff(attempt))
                    continue
                raise _status_error(response.status_code)

            if response.status_code >= 400:
                raise _status_error(response.status_code)

            _log_provider_once()
            return _extract_content(response)

    raise LLMUnavailable("DeepSeek недоступен")


def deepseek_chat_sync(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.0,
    json_mode: bool = False,
    retries: int = MAX_RETRIES,
) -> str:
    """Тот же вызов для синхронного контекста (Celery worker)."""
    if not settings.deepseek_api_key:
        raise LLMUnavailable("DEEPSEEK_API_KEY не задан")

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
                raise LLMUnavailable(f"DeepSeek сеть: {type(exc).__name__}") from exc

            if response.status_code in RETRY_STATUS:
                if attempt < retries:
                    time.sleep(_backoff(attempt))
                    continue
                raise _status_error(response.status_code)

            if response.status_code >= 400:
                raise _status_error(response.status_code)

            _log_provider_once()
            return _extract_content(response)

    raise LLMUnavailable("DeepSeek недоступен")


def _get_giga():
    """Ленивое создание клиента GigaChat: SDK импортируется без обращения к сети."""
    global _giga_client
    if _giga_client is None:
        from gigachat import GigaChat

        _giga_client = GigaChat(
            base_url="https://api.giga.chat/v1",
            credentials=os.getenv("GIGACHAT_CREDENTIALS"),
            verify_ssl_certs=False,
            model="GigaChat-2",
        )
    return _giga_client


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


async def gigachat_chat(messages: list[dict[str, str]], *, temperature: float = 0.0) -> str:
    response = await _get_giga().achat.create({"messages": messages, "temperature": temperature})
    return _giga_content(response)


def gigachat_chat_sync(messages: list[dict[str, str]], *, temperature: float = 0.0) -> str:
    response = _get_giga().chat.create({"messages": messages, "temperature": temperature})
    return _giga_content(response)


async def chat(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.0,
    json_mode: bool = False,
) -> str:
    """Ответ LLM: DeepSeek если включён, иначе/при сбое — GigaChat."""
    if deepseek_enabled():
        try:
            return await deepseek_chat(messages, temperature=temperature, json_mode=json_mode)
        except LLMUnavailable as exc:
            print(f"[llm] DeepSeek недоступен ({exc}), резервный провайдер GigaChat")
    return await gigachat_chat(messages, temperature=temperature)


def chat_sync(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.0,
    json_mode: bool = False,
) -> str:
    """Синхронный вариант `chat` для Celery worker."""
    if deepseek_enabled():
        try:
            return deepseek_chat_sync(messages, temperature=temperature, json_mode=json_mode)
        except LLMUnavailable as exc:
            print(f"[llm] DeepSeek недоступен ({exc}), резервный провайдер GigaChat")
    return gigachat_chat_sync(messages, temperature=temperature)

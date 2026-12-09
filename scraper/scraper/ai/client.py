"""Устойчивый JSON-клиент LLM (DeepSeek / GigaChat): retry, таймаут, ремонт JSON, stub-режим."""
from __future__ import annotations

import json
import random
import time
import uuid
from typing import Any

import httpx

from ..logging_setup import get_logger
from ..settings import Settings

logger = get_logger("ai.client")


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
        self._client = None
        self._last_call = 0.0
        self._provider_logged = False

    @property
    def available(self) -> bool:
        provider = self.settings.llm_provider
        if provider == "stub":
            return False
        if provider == "deepseek":
            return bool(self.settings.deepseek_api_key)
        return bool(self.settings.gigachat_credentials)

    def _get_client(self):
        if self._client is None:
            from gigachat import GigaChat

            self._client = GigaChat(
                base_url="https://api.giga.chat/v1",
                credentials=self.settings.gigachat_credentials,
                verify_ssl_certs=False,
                model=self.settings.llm_model,
            )
        return self._client

    def _throttle(self) -> None:
        rps = max(self.settings.llm_rps, 0.01)
        min_interval = 1.0 / rps
        elapsed = time.monotonic() - self._last_call
        if elapsed < min_interval:
            time.sleep(min_interval - elapsed)
        self._last_call = time.monotonic()

    def _call(self, system: str, user: str) -> str:
        self._throttle()
        self._log_provider()
        if self.settings.llm_provider == "deepseek":
            return self._call_deepseek(system, user)
        return self._call_gigachat(system, user)

    def _log_provider(self) -> None:
        if not self._provider_logged:
            self._provider_logged = True
            logger.info(
                "LLM-провайдер: %s (модель %s)",
                self.settings.llm_provider,
                self.settings.llm_model,
            )

    @staticmethod
    def _ensure_json_word(system: str, user: str) -> str:
        """DeepSeek JSON-режим требует слово `json` в промпте (иначе HTTP 400)."""
        if "json" in f"{system}\n{user}".lower():
            return user
        return f"{user}\n\nВерни ответ строго в формате JSON-объекта."

    def _call_deepseek(self, system: str, user: str) -> str:
        """OpenAI-совместимый вызов DeepSeek: строгий JSON-режим, temperature=0."""
        url = f"{self.settings.deepseek_base_url.rstrip('/')}/chat/completions"
        payload = {
            "model": self.settings.llm_model,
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
        with httpx.Client(timeout=self.settings.llm_timeout) as client:
            response = client.post(url, json=payload, headers=headers)
        response.raise_for_status()
        choices = (response.json() or {}).get("choices") or []
        if not choices:
            raise RuntimeError("DeepSeek: пустой список choices")
        content = (choices[0].get("message") or {}).get("content")
        if isinstance(content, list):
            return "".join(
                str(part.get("text", "")) for part in content if isinstance(part, dict)
            )
        return str(content or "")

    def _call_gigachat(self, system: str, user: str) -> str:
        client = self._get_client()
        response = client.chat.create(
            {
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0.0,
            }
        )

        if hasattr(response, "choices") and response.choices:
            content = response.choices[0].message.content
        else:
            content = response.messages[0].content

        if isinstance(content, str):
            return content

        # gigachat SDK 0.2.x: content = [ChatContentPart(text=...)] (pydantic-объекты,
        # а не dict — поэтому getattr, а не .get()).
        parts: list[str] = []
        for item in content or []:
            if isinstance(item, dict):
                parts.append(str(item.get("text", "")))
            else:
                parts.append(str(getattr(item, "text", "") or ""))
        return "".join(parts)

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

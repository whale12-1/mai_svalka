"""Устойчивый JSON-клиент GigaChat: retry, таймаут, ремонт JSON, stub-режим."""
from __future__ import annotations

import json
import random
import time
import uuid
from typing import Any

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
    """Тонкая обёртка над SDK (без torch/локальных моделей)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client = None
        self._last_call = 0.0

    @property
    def available(self) -> bool:
        return self.settings.llm_mode != "stub" and bool(self.settings.gigachat_credentials)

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
            except Exception as exc:  # noqa: BLE001 — сеть/квоты GigaChat
                logger.warning("GigaChat ошибка (попытка %s/%s): %s", attempt, retries, exc)
                if attempt < retries:
                    time.sleep(2**attempt + random.uniform(0, 1))
                    continue
                return dict(stub or {})

            data = parse_llm_json(raw)
            if data is not None:
                return data

            logger.warning(
                "GigaChat вернул невалидный JSON (попытка %s/%s): %r",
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

"""Буферизация фото-альбомов Telegram по `grouped_id`.

В live-режиме части альбома приходят отдельными событиями: собираем их в буфер и
флашим по таймауту `TG_ALBUM_WAIT` (2–3 с). В бэкфилле история приходит подряд —
там достаточно `types.group_consecutive`.
"""
from __future__ import annotations

import time
from typing import Callable

from .types import TgMessage


class AlbumAccumulator:
    """Собирает фото одного альбома и отдаёт готовые группы."""

    def __init__(self, wait_seconds: float = 2.5, *, now: Callable[[], float] = time.monotonic) -> None:
        self.wait_seconds = max(0.0, wait_seconds)
        self._now = now
        self._buffers: dict[int, list[TgMessage]] = {}
        self._started: dict[int, float] = {}

    def add(self, message: TgMessage) -> list[list[TgMessage]]:
        """Добавляет сообщение; возвращает группы, которые уже можно обрабатывать.

        Одиночное сообщение (без `grouped_id`) возвращается сразу — ждать нечего.
        """
        ready = self.pop_ready()
        if not message.grouped_id:
            ready.append([message])
            return ready

        grouped = message.grouped_id
        if grouped not in self._buffers:
            self._buffers[grouped] = []
            self._started[grouped] = self._now()
        self._buffers[grouped].append(message)
        return ready

    def pop_ready(self) -> list[list[TgMessage]]:
        """Группы, у которых истёк таймаут буферизации."""
        now = self._now()
        ready: list[list[TgMessage]] = []
        for grouped in list(self._buffers):
            if now - self._started.get(grouped, now) >= self.wait_seconds:
                ready.append(self._take(grouped))
        return ready

    def drain(self) -> list[list[TgMessage]]:
        """Отдаёт всё, что осталось в буфере (конец истории / остановка листенера)."""
        ready: list[list[TgMessage]] = []
        for grouped in list(self._buffers):
            ready.append(self._take(grouped))
        return ready

    def pending(self) -> int:
        return len(self._buffers)

    def _take(self, grouped: int) -> list[TgMessage]:
        messages = self._buffers.pop(grouped, [])
        self._started.pop(grouped, None)
        # PDF-страницы должны идти в порядке отправки, а не прихода.
        return sorted(messages, key=lambda item: item.message_id)


__all__ = ["AlbumAccumulator"]

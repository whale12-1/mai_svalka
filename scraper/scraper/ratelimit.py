"""Ограничение частоты запросов к одному домену (вежливый краулинг)."""
from __future__ import annotations

import random
import time
from urllib.parse import urlparse


class RateLimiter:
    """Гарантирует паузу min_delay..max_delay секунд между запросами к домену."""

    def __init__(self, min_delay: float = 1.5, max_delay: float = 3.0) -> None:
        self.min_delay = max(0.0, min_delay)
        self.max_delay = max(self.min_delay, max_delay)
        self._last_request: dict[str, float] = {}

    def wait(self, url: str) -> float:
        host = urlparse(url).netloc.lower()
        now = time.monotonic()
        last = self._last_request.get(host)
        slept = 0.0
        if last is not None:
            delay = random.uniform(self.min_delay, self.max_delay)
            elapsed = now - last
            if elapsed < delay:
                slept = delay - elapsed
                time.sleep(slept)
        self._last_request[host] = time.monotonic()
        return slept

"""FloodWait и backoff: строго `e.seconds + 5`, экспоненциальный backoff, лимит попыток."""
import asyncio

import pytest

from scraper.tg.limiter import TgRateLimiter, call_with_floodwait, flood_wait_seconds, is_transient


class FloodWaitError(Exception):
    """Фейковый аналог telethon.errors.FloodWaitError (по имени класса)."""

    def __init__(self, seconds: int) -> None:
        super().__init__(f"flood {seconds}")
        self.seconds = seconds


class ServerError(Exception):
    pass


def test_flood_wait_seconds_detected_by_name():
    assert flood_wait_seconds(FloodWaitError(42)) == 42
    assert flood_wait_seconds(ValueError("x")) is None


def test_flood_wait_sleeps_exactly_seconds_plus_five():
    sleeps: list[float] = []
    calls = {"count": 0}

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async def factory() -> str:
        calls["count"] += 1
        if calls["count"] == 1:
            raise FloodWaitError(12)
        return "ok"

    result = asyncio.run(
        call_with_floodwait(factory, limiter=None, sleep=fake_sleep, label="test")
    )

    assert result == "ok"
    assert sleeps == [17.0], "ожидалось строго e.seconds + 5"
    assert calls["count"] == 2


def test_transient_error_uses_exponential_backoff():
    sleeps: list[float] = []
    calls = {"count": 0}

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async def factory() -> str:
        calls["count"] += 1
        if calls["count"] < 3:
            raise ConnectionError("network")
        return "ok"

    result = asyncio.run(
        call_with_floodwait(
            factory, limiter=None, sleep=fake_sleep, rng=lambda a, b: 0.0, retries=3
        )
    )

    assert result == "ok"
    assert sleeps == [2.0, 4.0]


def test_retries_are_limited_to_three():
    async def fake_sleep(_seconds: float) -> None:
        return None

    calls = {"count": 0}

    async def factory() -> str:
        calls["count"] += 1
        raise ConnectionError("network down")

    with pytest.raises(ConnectionError):
        asyncio.run(
            call_with_floodwait(factory, limiter=None, sleep=fake_sleep, rng=lambda a, b: 0.0)
        )
    assert calls["count"] == 3


def test_non_transient_error_is_raised_immediately():
    async def fake_sleep(_seconds: float) -> None:
        return None

    calls = {"count": 0}

    async def factory() -> str:
        calls["count"] += 1
        raise ValueError("bad request")

    with pytest.raises(ValueError):
        asyncio.run(call_with_floodwait(factory, limiter=None, sleep=fake_sleep))
    assert calls["count"] == 1


def test_rate_limiter_sleeps_between_calls_only():
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    limiter = TgRateLimiter(2.0, 5.0, sleep=fake_sleep, rng=lambda a, b: 3.0)

    async def run() -> None:
        await limiter.wait()
        await limiter.wait()
        await limiter.wait()

    asyncio.run(run())
    assert sleeps == [3.0, 3.0], "первый запрос не ждёт, паузы — только между запросами"


def test_is_transient_matches_telethon_names():
    assert is_transient(ServerError())
    assert is_transient(ConnectionError())
    assert not is_transient(ValueError())

"""Офлайн-тесты фолбэка LLM в scraper: DeepSeek ↔ GigaChat, breaker, лимит 1 поток.

Запуск (в контейнере `scraper`, сеть и реальные ключи не нужны — токены не тратятся):

    docker compose exec scraper python -m pytest tests/test_llm_fallback.py -q

Проверяется: цепочка `llm_provider` → `llm_fallback_provider`, отключение фолбэка,
circuit-breaker после 402, `SCRAPER_LLM_PROVIDER`/`SCRAPER_LLM_FALLBACK_PROVIDER`,
модели по провайдерам (`GIGACHAT_MODEL` не подменяется `deepseek-chat`),
`threading.Lock` вокруг GigaChat (лимит 1 поток) и статус `/health` без секретов.
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

from scraper.ai import client as ai_client
from scraper.ai.client import GigaChatJSON, LLMError, llm_health, reset_breaker
from scraper.settings import get_settings


def make_settings(**overrides: Any):
    """Настройки с фиктивными ключами: реальные значения из `.env` не используются."""
    base = replace(
        get_settings(),
        llm_provider="deepseek",
        llm_fallback_provider="gigachat",
        llm_cooldown_seconds=300.0,
        llm_timeout=5.0,
        llm_rps=1000.0,
        deepseek_api_key="test-deepseek-key",
        deepseek_base_url="https://deepseek.test",
        deepseek_model="deepseek-chat",
        gigachat_credentials="test-gigachat-credentials",
        gigachat_scope="GIGACHAT_API_PERS",
        gigachat_model="GigaChat-2",
        gigachat_base_url="https://gigachat.test/api/v1",
        gigachat_fallback_base_url="https://gigachat-fallback.test/api/v1",
        gigachat_timeout=5.0,
        gigachat_verify_ssl=False,
    )
    return replace(base, **overrides)


@pytest.fixture(autouse=True)
def _clean_state():
    reset_breaker()
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    reset_breaker()


def _response(content: str) -> SimpleNamespace:
    """Ответ в форме, которую отдаёт SDK gigachat (choices[0].message.content)."""
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


def _raise_deepseek(status: int):
    calls = {"count": 0}

    def fake(self, system: str, user: str) -> str:
        calls["count"] += 1
        raise LLMError(f"DeepSeek HTTP {status}", provider="deepseek", status=status)

    return fake, calls


def test_fallback_when_primary_402(monkeypatch):
    fake, calls = _raise_deepseek(402)
    monkeypatch.setattr(GigaChatJSON, "_call_deepseek", fake)
    monkeypatch.setattr(GigaChatJSON, "_call_gigachat", lambda self, system, user: '{"ok": true}')

    client = GigaChatJSON(make_settings())
    data = client.complete_json("system", "user", stub={"stub": True})

    assert data == {"ok": True}
    assert client.provider_used == "gigachat"
    assert calls["count"] == 1
    assert ai_client.breaker_remaining("deepseek") > 290


def test_breaker_skips_primary_on_next_call(monkeypatch):
    fake, calls = _raise_deepseek(402)
    monkeypatch.setattr(GigaChatJSON, "_call_deepseek", fake)
    monkeypatch.setattr(GigaChatJSON, "_call_gigachat", lambda self, system, user: '{"ok": true}')

    client = GigaChatJSON(make_settings())
    for _ in range(2):
        assert client.complete_json("system", "user", stub={}) == {"ok": True}

    assert calls["count"] == 1, "второй вызов не должен идти в DeepSeek при открытом breaker"


def test_breaker_disabled_with_zero_cooldown(monkeypatch):
    fake, calls = _raise_deepseek(402)
    monkeypatch.setattr(GigaChatJSON, "_call_deepseek", fake)
    monkeypatch.setattr(GigaChatJSON, "_call_gigachat", lambda self, system, user: '{"ok": true}')

    client = GigaChatJSON(make_settings(llm_cooldown_seconds=0.0))
    for _ in range(2):
        assert client.complete_json("system", "user", stub={}) == {"ok": True}

    assert calls["count"] == 2
    assert ai_client.breaker_remaining("deepseek") == 0.0


def test_reverse_chain_gigachat_then_deepseek(monkeypatch):
    """Фон может работать на бесплатном GigaChat с фолбэком на DeepSeek."""
    def gigachat_429(self, system: str, user: str) -> str:
        raise LLMError("GigaChat HTTP 429", provider="gigachat", status=429)

    monkeypatch.setattr(GigaChatJSON, "_call_gigachat", gigachat_429)
    monkeypatch.setattr(GigaChatJSON, "_call_deepseek", lambda self, system, user: '{"ok": true}')

    client = GigaChatJSON(
        make_settings(llm_provider="gigachat", llm_fallback_provider="deepseek")
    )
    assert client.complete_json("system", "user", stub={}) == {"ok": True}
    assert client.provider_used == "deepseek"
    assert 0 < ai_client.breaker_remaining("gigachat") <= 30


def test_fallback_disabled_returns_stub(monkeypatch):
    monkeypatch.setattr(ai_client.time, "sleep", lambda seconds: None)  # без реальных пауз
    fake, calls = _raise_deepseek(402)
    monkeypatch.setattr(GigaChatJSON, "_call_deepseek", fake)

    def gigachat_must_not_be_called(self, system: str, user: str) -> str:
        raise AssertionError("GigaChat не должен вызываться при выключенном фолбэке")

    monkeypatch.setattr(GigaChatJSON, "_call_gigachat", gigachat_must_not_be_called)

    client = GigaChatJSON(make_settings(llm_fallback_provider=""))
    assert client.complete_json("system", "user", stub={"stub": True}) == {"stub": True}
    assert client.provider_used is None
    # Breaker открылся после 402: повторы (ещё 2 попытки) в DeepSeek уже не ходят.
    assert calls["count"] == 1


def test_all_providers_failed_returns_stub(monkeypatch):
    monkeypatch.setattr(ai_client.time, "sleep", lambda seconds: None)
    fake, _ = _raise_deepseek(402)
    monkeypatch.setattr(GigaChatJSON, "_call_deepseek", fake)

    def gigachat_down(self, system: str, user: str) -> str:
        raise LLMError("GigaChat TimeoutException", provider="gigachat")

    monkeypatch.setattr(GigaChatJSON, "_call_gigachat", gigachat_down)

    client = GigaChatJSON(make_settings())
    assert client.complete_json("system", "user", stub={"stub": True}) == {"stub": True}


def test_stub_provider_does_not_touch_network(monkeypatch):
    def boom(self, system: str, user: str) -> str:
        raise AssertionError("stub не должен обращаться к сети")

    monkeypatch.setattr(GigaChatJSON, "_call_deepseek", boom)
    monkeypatch.setattr(GigaChatJSON, "_call_gigachat", boom)

    client = GigaChatJSON(make_settings(llm_provider="stub"))
    assert client.available is False
    assert client.chain == []
    assert client.complete_json("system", "user", stub={"stub": True}) == {"stub": True}


def test_available_is_true_when_only_fallback_configured():
    client = GigaChatJSON(make_settings(deepseek_api_key=""))
    assert client.available is True
    assert client.chain == ["deepseek", "gigachat"]


def test_gigachat_calls_are_serialized(monkeypatch):
    """Лимит «1 поток» физлица Сбера: `threading.Lock` вокруг `chat.create`."""
    state = {"concurrent": 0, "max_concurrent": 0}

    class FakeChat:
        def create(self, payload: dict) -> SimpleNamespace:
            state["concurrent"] += 1
            state["max_concurrent"] = max(state["max_concurrent"], state["concurrent"])
            try:
                time.sleep(0.05)
                return _response('{"ok": true}')
            finally:
                state["concurrent"] -= 1

    monkeypatch.setattr(
        GigaChatJSON, "_get_client", lambda self, base_url=None: SimpleNamespace(chat=FakeChat())
    )

    client = GigaChatJSON(make_settings(llm_provider="gigachat", llm_fallback_provider=""))
    results: list[dict] = []

    def worker() -> None:
        results.append(client.complete_json("system", "user", stub={}))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert results == [{"ok": True}, {"ok": True}]
    assert state["max_concurrent"] == 1


def test_gigachat_client_kwargs(monkeypatch):
    """SDK получает scope/model/timeout/base_url/verify из настроек (без хардкода)."""
    gigachat = pytest.importorskip("gigachat")
    captured: dict[str, Any] = {}

    class FakeGiga:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(gigachat, "GigaChat", FakeGiga)

    client = GigaChatJSON(make_settings(gigachat_model="GigaChat-2-Max", gigachat_verify_ssl=True))
    client._get_client(client.settings.gigachat_base_url)

    assert captured["model"] == "GigaChat-2-Max"
    assert captured["scope"] == "GIGACHAT_API_PERS"
    assert captured["base_url"] == "https://gigachat.test/api/v1"
    assert captured["timeout"] == 5.0
    assert captured["verify_ssl_certs"] is True


def test_deepseek_payload_uses_deepseek_model(monkeypatch):
    """Регресс: в DeepSeek уходит `deepseek_model`, а не модель GigaChat."""
    captured: dict[str, Any] = {}

    class FakeResponse:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"choices": [{"message": {"content": '{"ok": true}'}}]}

    class FakeHttpClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> "FakeHttpClient":
            return self

        def __exit__(self, *exc: Any) -> bool:
            return False

        def post(self, url: str, *, json: Any = None, headers: Any = None):
            captured["url"] = url
            captured["payload"] = json
            captured["headers"] = headers
            return FakeResponse()

    monkeypatch.setattr(ai_client.httpx, "Client", FakeHttpClient)

    client = GigaChatJSON(make_settings(gigachat_model="GigaChat-2-Max"))
    assert client.complete_json("system", "верни json", stub={}) == {"ok": True}

    assert captured["payload"]["model"] == "deepseek-chat"
    assert captured["url"] == "https://deepseek.test/chat/completions"
    assert captured["headers"]["Authorization"].startswith("Bearer ")
    assert captured["headers"]["Authorization"].endswith("test-deepseek-key")


def test_scraper_provider_override_from_env(monkeypatch):
    """`SCRAPER_LLM_PROVIDER` / `SCRAPER_LLM_FALLBACK_PROVIDER` переопределяют общие LLM_*."""
    monkeypatch.setenv("SCRAPER_LLM_PROVIDER", "gigachat")
    monkeypatch.setenv("SCRAPER_LLM_FALLBACK_PROVIDER", "deepseek")
    get_settings.cache_clear()

    settings = get_settings()
    assert settings.llm_provider == "gigachat"
    assert settings.llm_fallback_provider == "deepseek"
    assert settings.llm_model == settings.gigachat_model


def test_fallback_disabled_from_env(monkeypatch):
    monkeypatch.setenv("SCRAPER_LLM_FALLBACK_PROVIDER", "none")
    get_settings.cache_clear()

    assert get_settings().llm_fallback_provider == ""


def test_legacy_scraper_llm_mode_still_works(monkeypatch):
    monkeypatch.delenv("SCRAPER_LLM_PROVIDER", raising=False)
    monkeypatch.setenv("SCRAPER_LLM_MODE", "stub")
    get_settings.cache_clear()

    assert get_settings().llm_provider == "stub"


def test_fallback_skipped_when_equal_to_primary(monkeypatch):
    monkeypatch.setenv("SCRAPER_LLM_PROVIDER", "deepseek")
    monkeypatch.setenv("SCRAPER_LLM_FALLBACK_PROVIDER", "deepseek")
    get_settings.cache_clear()

    assert get_settings().llm_fallback_provider == ""


def test_llm_health_has_no_secrets():
    settings = make_settings()
    health = llm_health(settings)
    dumped = json.dumps(health, ensure_ascii=False)

    assert health["primary"] == {"provider": "deepseek", "configured": True, "cooldown": 0.0}
    assert health["fallback"]["provider"] == "gigachat"
    assert health["fallback"]["configured"] is True
    assert "test-deepseek-key" not in dumped
    assert "test-gigachat-credentials" not in dumped


def test_llm_health_reports_cooldown(monkeypatch):
    fake, _ = _raise_deepseek(402)
    monkeypatch.setattr(GigaChatJSON, "_call_deepseek", fake)
    monkeypatch.setattr(GigaChatJSON, "_call_gigachat", lambda self, system, user: '{"ok": true}')

    settings = make_settings()
    GigaChatJSON(settings).complete_json("system", "user", stub={})

    health = llm_health(settings)
    assert health["primary"]["cooldown"] > 290


def test_gigachat_host_fallback(monkeypatch):
    """403 на основном host → уходим на резервный и запоминаем рабочий host."""
    hosts_calls: list[str] = []

    class Forbidden(Exception):
        status_code = 403

    class HostClient:
        def __init__(self, host: str) -> None:
            self.host = host
            self.chat = SimpleNamespace(create=self._create)

        def _create(self, payload: dict) -> SimpleNamespace:
            hosts_calls.append(self.host)
            if self.host == settings.gigachat_base_url:
                raise Forbidden("403")
            return _response('{"ok": true}')

    monkeypatch.setattr(
        GigaChatJSON, "_get_client", lambda self, base_url=None: HostClient(base_url)
    )

    settings = make_settings()
    client = GigaChatJSON(settings)
    assert client.complete_json("system", "user", stub={}) == {"ok": True}
    assert client.complete_json("system", "user", stub={}) == {"ok": True}

    assert hosts_calls.count(settings.gigachat_base_url) == 1
    assert client._preferred_host == settings.gigachat_fallback_base_url  # noqa: SLF001


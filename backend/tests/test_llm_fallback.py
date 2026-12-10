"""Офлайн-тесты LLM-фолбэка backend: DeepSeek ↔ GigaChat, breaker, лимит 1 поток.

Запуск (в контейнере `backend`, без torch и без реальных ключей — токены не тратятся):

    docker compose exec backend python -m tests.test_llm_fallback

Проверяется:
* успешный DeepSeek и `provider_used()` (contextvars — без гонки между запросами);
* автоматический фолбэк на GigaChat при HTTP 402/429 и таймауте;
* circuit-breaker: после 402 основной провайдер пропускается, по истечении окна — снова нет;
* кэширование SDK-клиента GigaChat (OAuth-токен живёт внутри инстанса ~30 мин)
  и пересоздание async-клиента при смене event loop (без «Event loop is closed»);
* сериализация параллельных вызовов GigaChat: `asyncio.Semaphore(1)` и `threading.Lock`;
* graceful-ошибка, когда упали оба провайдера; отключённый фолбэк, нет ключа, `stub`;
* статус `/health/ready` без секретов.

Модуль импортирует только `app.llm_client` — `app.ai_service` (torch) не загружается.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from types import SimpleNamespace
from typing import Any, Callable

import httpx

import app.llm_client as llm

_ORIG_SETTINGS = llm.settings
_ORIG_GET_GIGA_ASYNC = llm._get_giga_async
_ORIG_GET_GIGA_SYNC = llm._get_giga_sync
_ORIG_NEW_GIGA_CLIENT = llm._new_giga_client
_ORIG_BACKOFF = llm._backoff
_ORIG_ASYNC_CLIENT = httpx.AsyncClient
_ORIG_SYNC_CLIENT = httpx.Client


# --- фейковые транспорты и SDK ---------------------------------------------


class FakeAsyncClient:
    """Подмена `httpx.AsyncClient`: ответ задаёт `handler(url, payload, headers)`."""

    handler: Callable[[str, Any, Any], httpx.Response] | None = None
    calls: list[str] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> "FakeAsyncClient":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    async def post(self, url: str, *, json: Any = None, headers: Any = None) -> httpx.Response:
        FakeAsyncClient.calls.append(url)
        assert FakeAsyncClient.handler is not None, "handler не задан"
        return FakeAsyncClient.handler(url, json, headers)


class FakeClient:
    """Подмена `httpx.Client` (синхронный путь Celery worker)."""

    handler: Callable[[str, Any, Any], httpx.Response] | None = None
    calls: list[str] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def __enter__(self) -> "FakeClient":
        return self

    def __exit__(self, *exc: Any) -> bool:
        return False

    def post(self, url: str, *, json: Any = None, headers: Any = None) -> httpx.Response:
        FakeClient.calls.append(url)
        assert FakeClient.handler is not None, "handler не задан"
        return FakeClient.handler(url, json, headers)


def ok_response(text: str = "ответ") -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


class _Message:
    def __init__(self, content: str) -> None:
        self.content = content


class _Choice:
    def __init__(self, content: str) -> None:
        self.message = _Message(content)


class _GigaResponse:
    def __init__(self, content: str) -> None:
        self.choices = [_Choice(content)]


class FakeGiga:
    """Фейковый SDK GigaChat: считает вызовы и максимальную одновременность."""

    def __init__(
        self, text: str = "ГИГА", delay: float = 0.0, error: Exception | None = None
    ) -> None:
        self.text = text
        self.delay = delay
        self.error = error
        self.calls = 0
        self.concurrent = 0
        self.max_concurrent = 0
        self.achat = SimpleNamespace(create=self._create_async)
        self.chat = SimpleNamespace(create=self._create_sync)

    async def _create_async(self, payload: Any) -> _GigaResponse:
        self.calls += 1
        self.concurrent += 1
        self.max_concurrent = max(self.max_concurrent, self.concurrent)
        try:
            await asyncio.sleep(self.delay)
            if self.error is not None:
                raise self.error
            return _GigaResponse(self.text)
        finally:
            self.concurrent -= 1

    def _create_sync(self, payload: Any) -> _GigaResponse:
        self.calls += 1
        self.concurrent += 1
        self.max_concurrent = max(self.max_concurrent, self.concurrent)
        try:
            time.sleep(self.delay)
            if self.error is not None:
                raise self.error
            return _GigaResponse(self.text)
        finally:
            self.concurrent -= 1


def make_settings(**overrides: Any) -> SimpleNamespace:
    base: dict[str, Any] = dict(
        llm_provider="deepseek",
        llm_fallback_provider="gigachat",
        llm_cooldown_seconds=300.0,
        deepseek_api_key="test-deepseek-key",
        deepseek_base_url="https://deepseek.test",
        deepseek_model="deepseek-chat",
        deepseek_timeout=5.0,
        gigachat_credentials="test-gigachat-credentials",
        gigachat_scope="GIGACHAT_API_PERS",
        gigachat_model="GigaChat-2",
        gigachat_base_url="https://gigachat.test/api/v1",
        gigachat_fallback_base_url="https://gigachat-fallback.test/api/v1",
        gigachat_timeout=5.0,
        gigachat_verify_ssl=False,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


class Case:
    """Мини-раннер: копит failures, печатает FAIL по каждому условию."""

    def __init__(self) -> None:
        self.failures = 0

    def check(self, condition: bool, message: str) -> bool:
        if not condition:
            self.failures += 1
            print(f"FAIL {message}")
        return bool(condition)


def prepare(
    settings: SimpleNamespace,
    giga: FakeGiga | None = None,
    *,
    async_handler: Callable[[str, Any, Any], httpx.Response] | None = None,
    sync_handler: Callable[[str, Any, Any], httpx.Response] | None = None,
) -> None:
    """Сброс состояния модуля + подмена настроек, транспортов и SDK."""
    llm.reset_runtime_state()
    llm.settings = settings
    llm._backoff = lambda attempt: 0.0  # ретраи без реальных пауз
    FakeAsyncClient.calls = []
    FakeClient.calls = []
    FakeAsyncClient.handler = async_handler or (lambda url, payload, headers: ok_response())
    FakeClient.handler = sync_handler or (lambda url, payload, headers: ok_response())
    httpx.AsyncClient = FakeAsyncClient
    httpx.Client = FakeClient
    if giga is not None:
        llm._get_giga_async = lambda base_url=None: giga
        llm._get_giga_sync = lambda base_url=None: giga


def status_handler(code: int) -> Callable[[str, Any, Any], httpx.Response]:
    return lambda url, payload, headers: httpx.Response(code)


def timeout_handler() -> Callable[[str, Any, Any], httpx.Response]:
    def handler(url: str, payload: Any, headers: Any) -> httpx.Response:
        raise httpx.ConnectTimeout("таймаут теста")

    return handler


# --- тесты -----------------------------------------------------------------


def test_deepseek_success(case: Case) -> None:
    prepare(make_settings())

    async def scenario() -> tuple[str, str | None]:
        text = await llm.chat([{"role": "user", "content": "вопрос"}])
        return text, llm.provider_used()

    text, used = asyncio.run(scenario())
    case.check(text == "ответ", "DeepSeek вернул ответ")
    case.check(used == "deepseek", f"provider_used() = {used!r}, ожидали deepseek")
    case.check(len(FakeAsyncClient.calls) == 1, "ровно один запрос в DeepSeek")


def test_contextvar_isolation(case: Case) -> None:
    """Параллельные вызовы не перетирают провайдера друг друга (гонка устранена)."""

    async def one(name: str) -> str | None:
        llm._current_provider.set(name)
        await asyncio.sleep(0.01)
        return llm.provider_used()

    async def scenario() -> list[str | None]:
        return await asyncio.gather(one("deepseek"), one("gigachat"))

    result = asyncio.run(scenario())
    case.check(result == ["deepseek", "gigachat"], f"contextvars изолированы: {result}")


def test_fallback_on_402(case: Case) -> None:
    giga = FakeGiga()
    prepare(make_settings(), giga, async_handler=status_handler(402))

    async def scenario() -> tuple[str, str | None]:
        text = await llm.chat([{"role": "user", "content": "вопрос"}])
        return text, llm.provider_used()

    text, used = asyncio.run(scenario())
    case.check(text == "ГИГА", "402 → ответил GigaChat")
    case.check(used == "gigachat", f"provider_used() = {used!r}, ожидали gigachat")
    case.check(len(FakeAsyncClient.calls) == 1, "402 не повторяется (сразу фолбэк)")
    case.check(giga.calls == 1, "GigaChat вызван один раз")
    case.check(llm.breaker_remaining("deepseek") > 290, "breaker на ~300 c после 402")


def test_fallback_on_429(case: Case) -> None:
    giga = FakeGiga()
    prepare(make_settings(), giga, async_handler=status_handler(429))

    text = asyncio.run(llm.chat([{"role": "user", "content": "вопрос"}]))
    case.check(text == "ГИГА", "429 → ответил GigaChat")
    case.check(len(FakeAsyncClient.calls) == llm.MAX_RETRIES, "429 повторяется MAX_RETRIES раз")
    case.check(0 < llm.breaker_remaining("deepseek") <= 30, "транзиентный breaker ≤ 30 c")


def test_fallback_on_timeout(case: Case) -> None:
    giga = FakeGiga()
    prepare(make_settings(), giga, async_handler=timeout_handler())

    text = asyncio.run(llm.chat([{"role": "user", "content": "вопрос"}]))
    case.check(text == "ГИГА", "таймаут → ответил GigaChat")
    case.check(len(FakeAsyncClient.calls) == llm.MAX_RETRIES, "таймаут повторяется MAX_RETRIES раз")


def test_breaker_skips_primary(case: Case) -> None:
    giga = FakeGiga()
    prepare(make_settings(), giga, async_handler=status_handler(402))

    async def scenario() -> list[str]:
        return [await llm.chat([{"role": "user", "content": f"q{i}"}]) for i in range(2)]

    texts = asyncio.run(scenario())
    case.check(texts == ["ГИГА", "ГИГА"], "оба ответа от GigaChat")
    case.check(
        len(FakeAsyncClient.calls) == 1,
        f"второй вызов не ходил в DeepSeek (запросов: {len(FakeAsyncClient.calls)})",
    )
    case.check(giga.calls == 2, "GigaChat вызван дважды")


def test_breaker_window_expires(case: Case) -> None:
    giga = FakeGiga()
    prepare(make_settings(llm_cooldown_seconds=0.0), giga, async_handler=status_handler(402))

    async def scenario() -> None:
        for index in range(2):
            await llm.chat([{"role": "user", "content": f"q{index}"}])

    asyncio.run(scenario())
    case.check(
        len(FakeAsyncClient.calls) == 2,
        f"при cooldown=0 DeepSeek пробуется снова (запросов: {len(FakeAsyncClient.calls)})",
    )
    case.check(llm.breaker_remaining("deepseek") == 0.0, "breaker не взводится при cooldown=0")


def test_gigachat_client_cached_per_loop(case: Case) -> None:
    """OAuth-токен кэшируется внутри SDK: клиент один на loop, sync и async не смешиваются."""
    prepare(make_settings())
    llm._get_giga_async = _ORIG_GET_GIGA_ASYNC
    llm._get_giga_sync = _ORIG_GET_GIGA_SYNC
    llm._new_giga_client = _ORIG_NEW_GIGA_CLIENT
    host = llm.settings.gigachat_base_url

    async def get_async() -> Any:
        first = llm._get_giga_async(host)
        second = llm._get_giga_async(host)
        case.check(first is second, "async-клиент GigaChat переиспользуется в одном loop")
        return first

    first_loop_client = asyncio.run(get_async())
    second_loop_client = asyncio.run(get_async())
    case.check(
        first_loop_client is not second_loop_client,
        "новый event loop → новый async-клиент (без «Event loop is closed»)",
    )
    sync_client = llm._get_giga_sync(host)
    case.check(sync_client is llm._get_giga_sync(host), "sync-клиент GigaChat переиспользуется")
    case.check(sync_client is not first_loop_client, "sync и async клиенты разные")


def test_semaphore_serializes_gigachat(case: Case) -> None:
    """Лимит «1 поток» физлица Сбера: параллельные вызовы идут строго по очереди."""
    giga = FakeGiga(delay=0.05)
    prepare(make_settings(), giga, async_handler=status_handler(402))

    async def scenario() -> list[str]:
        return await asyncio.gather(
            *[llm.chat([{"role": "user", "content": f"q{index}"}]) for index in range(3)]
        )

    texts = asyncio.run(scenario())
    case.check(texts == ["ГИГА"] * 3, "все три вызова обслужены GigaChat")
    case.check(
        giga.max_concurrent == 1,
        f"GigaChat одновременно вызывался {giga.max_concurrent} раз (ожидали 1)",
    )


def test_all_providers_failed(case: Case) -> None:
    giga = FakeGiga(error=RuntimeError("boom"))
    prepare(make_settings(), giga, async_handler=status_handler(402))

    error: llm.LLMUnavailable | None = None
    try:
        asyncio.run(llm.chat([{"role": "user", "content": "вопрос"}]))
    except llm.LLMUnavailable as exc:
        error = exc
    case.check(error is not None, "оба провайдера упали → LLMUnavailable")
    message = str(error or "")
    case.check("deepseek" in message and "gigachat" in message, f"причины в тексте: {message}")
    case.check("test-deepseek-key" not in message, "ключ не попал в текст ошибки")
    case.check("test-gigachat-credentials" not in message, "credentials не попали в ошибку")


def test_fallback_disabled(case: Case) -> None:
    giga = FakeGiga()
    prepare(make_settings(llm_fallback_provider=""), giga, async_handler=status_handler(402))

    try:
        asyncio.run(llm.chat([{"role": "user", "content": "вопрос"}]))
        failed = False
    except llm.LLMUnavailable:
        failed = True
    case.check(failed, "фолбэк выключен → 402 пробрасывается")
    case.check(giga.calls == 0, "GigaChat не вызывался")


def test_primary_without_key(case: Case) -> None:
    giga = FakeGiga()
    prepare(make_settings(deepseek_api_key=None), giga)

    text = asyncio.run(llm.chat([{"role": "user", "content": "вопрос"}]))
    case.check(text == "ГИГА", "без ключа DeepSeek сразу отвечает GigaChat")
    case.check(FakeAsyncClient.calls == [], "запросов в DeepSeek не было")


def test_stub_provider(case: Case) -> None:
    prepare(make_settings(llm_provider="stub"))

    try:
        asyncio.run(llm.chat([{"role": "user", "content": "вопрос"}]))
        failed = False
    except llm.LLMUnavailable:
        failed = True
    case.check(failed, "stub → LLMUnavailable без сети")
    case.check(llm.provider_chain() == [], "цепочка провайдеров пуста при stub")
    case.check(FakeAsyncClient.calls == [], "HTTP-запросов не было")


def test_sync_path_uses_thread_lock(case: Case) -> None:
    """Celery-путь: `chat_sync` + GigaChat под `threading.Lock` (1 поток)."""
    giga = FakeGiga(delay=0.05)
    prepare(make_settings(), giga, sync_handler=status_handler(402))

    results: list[str] = []

    def worker() -> None:
        results.append(llm.chat_sync([{"role": "user", "content": "вопрос"}]))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    case.check(sorted(results) == ["ГИГА", "ГИГА"], f"синхронные вызовы обслужены: {results}")
    case.check(
        giga.max_concurrent == 1,
        f"sync GigaChat одновременно вызывался {giga.max_concurrent} раз (ожидали 1)",
    )
    case.check(bool(FakeClient.calls), "DeepSeek вызывался через httpx.Client")


def test_llm_status_has_no_secrets(case: Case) -> None:
    prepare(make_settings())
    asyncio.run(llm.chat([{"role": "user", "content": "вопрос"}]))
    status = llm.llm_status()
    dumped = json.dumps(status, ensure_ascii=False)

    case.check(status["primary"]["provider"] == "deepseek", "primary = deepseek")
    case.check(status["primary"]["configured"] is True, "primary configured = True")
    case.check(status["fallback"]["provider"] == "gigachat", "fallback = gigachat")
    case.check(status["fallback"]["configured"] is True, "fallback configured = True")
    case.check(status["last_provider"] == "deepseek", "last_provider записан для /health/ready")
    case.check("test-deepseek-key" not in dumped, "статус без ключа DeepSeek")
    case.check("test-gigachat-credentials" not in dumped, "статус без credentials GigaChat")


def test_json_hint_for_gigachat(case: Case) -> None:
    messages = [{"role": "user", "content": "извлеки метаданные"}]
    prepared = llm._with_json_hint(messages)
    case.check("json" in prepared[-1]["content"].lower(), "в промпт добавлено слово JSON")
    case.check(messages[-1]["content"] == "извлеки метаданные", "исходный промпт не изменён")
    already = [{"role": "user", "content": "верни JSON"}]
    case.check(llm._with_json_hint(already) is already, "промпт с JSON не дублируется")


def test_gigachat_kwargs(case: Case) -> None:
    prepare(
        make_settings(
            gigachat_credentials="creds",
            gigachat_scope="GIGACHAT_API_PERS",
            gigachat_model="GigaChat-2-Max",
            gigachat_verify_ssl=True,
        )
    )
    kwargs = llm._giga_kwargs(llm.settings.gigachat_base_url)
    case.check(kwargs["scope"] == "GIGACHAT_API_PERS", "scope из настроек")
    case.check(kwargs["model"] == "GigaChat-2-Max", "модель из настроек")
    case.check(kwargs["verify_ssl_certs"] is True, "verify_ssl_certs из настроек")
    case.check(kwargs["base_url"] == "https://gigachat.test/api/v1", "base_url из настроек")
    hosts = llm._giga_hosts()
    case.check(
        hosts
        == ["https://gigachat.test/api/v1", "https://gigachat-fallback.test/api/v1"],
        f"порядок host-ов: {hosts}",
    )


def test_gigachat_host_fallback(case: Case) -> None:
    """Основной host отдал 403 → переключаемся на резервный и запоминаем рабочий."""

    class Forbidden(Exception):
        status_code = 403

    class HostGiga:
        def __init__(self, host: str) -> None:
            self.host = host
            self.achat = SimpleNamespace(create=self._create)

        async def _create(self, payload: Any) -> Any:
            hosts_calls.append(self.host)
            if self.host == llm.settings.gigachat_base_url:
                raise Forbidden("403")
            return _GigaResponse("ОК")

    hosts_calls: list[str] = []
    prepare(make_settings())
    llm._get_giga_async = _ORIG_GET_GIGA_ASYNC
    llm._get_giga_sync = _ORIG_GET_GIGA_SYNC
    llm._new_giga_client = lambda base_url: HostGiga(base_url)

    async def scenario() -> tuple[str, str]:
        first = await llm.gigachat_chat([{"role": "user", "content": "q"}])
        second = await llm.gigachat_chat([{"role": "user", "content": "q"}])
        return first, second

    first, second = asyncio.run(scenario())
    llm._new_giga_client = _ORIG_NEW_GIGA_CLIENT

    case.check(first == "ОК" and second == "ОК", "ответ получен с резервного host GigaChat")
    case.check(
        hosts_calls.count(llm.settings.gigachat_base_url) == 1,
        f"основной host пробуется один раз (вызовы: {hosts_calls})",
    )
    case.check(
        llm._giga_preferred_host == llm.settings.gigachat_fallback_base_url,
        f"рабочий host запомнен: {llm._giga_preferred_host}",
    )


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    case = Case()
    tests = [
        test_deepseek_success,
        test_contextvar_isolation,
        test_fallback_on_402,
        test_fallback_on_429,
        test_fallback_on_timeout,
        test_breaker_skips_primary,
        test_breaker_window_expires,
        test_gigachat_client_cached_per_loop,
        test_semaphore_serializes_gigachat,
        test_all_providers_failed,
        test_fallback_disabled,
        test_primary_without_key,
        test_stub_provider,
        test_sync_path_uses_thread_lock,
        test_llm_status_has_no_secrets,
        test_json_hint_for_gigachat,
        test_gigachat_kwargs,
        test_gigachat_host_fallback,
    ]
    try:
        for test in tests:
            print(f"--- {test.__name__}")
            test(case)
    finally:
        llm.settings = _ORIG_SETTINGS
        llm.reset_runtime_state()
        llm._get_giga_async = _ORIG_GET_GIGA_ASYNC
        llm._get_giga_sync = _ORIG_GET_GIGA_SYNC
        llm._new_giga_client = _ORIG_NEW_GIGA_CLIENT
        llm._backoff = _ORIG_BACKOFF
        httpx.AsyncClient = _ORIG_ASYNC_CLIENT
        httpx.Client = _ORIG_SYNC_CLIENT

    if case.failures:
        print(f"ИТОГ: FAIL ({case.failures})")
        return 1
    print(f"ИТОГ: OK ({len(tests)} тестов)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

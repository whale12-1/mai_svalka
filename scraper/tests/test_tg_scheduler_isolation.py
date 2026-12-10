"""Изоляция веб-планировщика от Telegram-источников (Фаза 3)."""
import inspect
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from scraper import repository
from scraper.db import session


def test_due_sources_sql_excludes_telegram():
    source = inspect.getsource(repository.due_sources)
    assert "source_type <> 'telegram'" in source, (
        "due_sources обязан исключать Telegram: иначе scheduler.tick() пойдёт "
        "обходить канал HTTP-краулером"
    )


def test_list_crawlable_sources_excludes_telegram():
    source = inspect.getsource(repository.list_crawlable_sources)
    assert "telegram" in source and "!=" in source


def test_cli_run_all_uses_crawlable_sources():
    from scraper import __main__ as cli

    assert "list_crawlable_sources" in inspect.getsource(cli.cmd_run)


def test_run_source_refuses_telegram_source():
    from scraper.crawler import run_source

    source = inspect.getsource(run_source)
    assert "tg_collector" in source or "telegram" in source


def test_due_sources_ignores_telegram_row_in_db():
    try:
        with session() as db:
            db.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 — тест интеграционный
        pytest.skip(f"БД недоступна: {exc}")

    source_id = repository.upsert_source(
        {
            "name": "SELFTEST tg source (due_sources)",
            "base_url": "https://t.me/selftest_due_sources",
            "source_type": "telegram",
            "adapter_name": "telethon",
            "crawl_interval_hours": 168,
            "max_pages": 1,
            "allowed_domains": [],
            "config_json": {},
            "is_active": True,
            "chat_ref": "@selftest_due_sources",
            "history_limit": 5,
            "run_requested_at": datetime.now(timezone.utc),
        }
    )
    try:
        due_ids = {int(item["id"]) for item in repository.due_sources(limit=100)}
        assert source_id not in due_ids, (
            "scheduler.tick() не должен брать Telegram-источник (его ведёт tg_collector)"
        )
        crawlable = {int(item["id"]) for item in repository.list_crawlable_sources()}
        assert source_id not in crawlable
    finally:
        with session() as db:
            db.execute(text("DELETE FROM web_sources WHERE id = :sid"), {"sid": source_id})

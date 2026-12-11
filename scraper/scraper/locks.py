"""Блокировки фоновых прогонов scraper.

Ночной оркестратор (`python -m scraper overnight`) пишет свой PID в
`/tmp/overnight.lock`. Планировщик в это время не делает обходов и не вызывает LLM —
это гарантирует строго один поток к бесплатному GigaChat (`GIGACHAT_API_PERS`)
и отсутствие двойного обхода одних и тех же сайтов.

Файл блокировки лежит ВНЕ репозитория (`/tmp`), в git ничего не попадает.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

DEFAULT_LOCK_PATH = "/tmp/overnight.lock"


def lock_path(path: str | os.PathLike[str] | None = None) -> Path:
    """Путь к lock-файлу (можно переопределить через SCRAPER_OVERNIGHT_LOCK)."""
    if path:
        return Path(path)
    return Path(os.getenv("SCRAPER_OVERNIGHT_LOCK") or DEFAULT_LOCK_PATH)


def read_lock_pid(path: str | os.PathLike[str] | None = None) -> int | None:
    """PID из lock-файла; None — файла нет или он битый."""
    try:
        raw = lock_path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    first = raw.split()[0] if raw else ""
    try:
        pid = int(first)
    except (TypeError, ValueError):
        return None
    return pid if pid > 0 else None


def process_alive(pid: int) -> bool:
    """Живой ли процесс (posix-сигнал 0 не убивает, только проверяет)."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # Процесс есть, но чужой — для нас это «жив».
        return True
    except OSError:
        return False
    return True


def overnight_pid(path: str | os.PathLike[str] | None = None) -> int | None:
    """PID активного ночного прогона или None (файла нет / процесс умер)."""
    pid = read_lock_pid(path)
    if pid is None:
        return None
    return pid if process_alive(pid) else None


def acquire(path: str | os.PathLike[str] | None = None) -> bool:
    """Ставит блокировку текущим процессом. False — уже занято живым процессом."""
    active = overnight_pid(path)
    if active is not None and active != os.getpid():
        return False
    target = lock_path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"{os.getpid()}\n", encoding="utf-8")
    except OSError as exc:  # noqa: BLE001 — блокировка не должна ронять прогон
        print(f"WARN: не удалось создать {target}: {exc}", file=sys.stderr, flush=True)
        return False
    return True


def release(path: str | os.PathLike[str] | None = None) -> None:
    """Снимает блокировку, только если она наша."""
    pid = read_lock_pid(path)
    if pid not in (None, os.getpid()):
        return
    try:
        lock_path(path).unlink()
    except OSError:
        pass

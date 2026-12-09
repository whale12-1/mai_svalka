"""Безопасные CSS-селекторы для конфигурируемых адаптеров."""
from __future__ import annotations

from bs4 import BeautifulSoup, Tag


def safe_select(container: BeautifulSoup | Tag | None, selector: str | None) -> list[Tag]:
    if container is None or not selector:
        return []
    try:
        return list(container.select(selector))
    except Exception:  # noqa: BLE001 — битый селектор не должен ронять прогон
        return []


def safe_first(container: BeautifulSoup | Tag | None, selector: str | None) -> Tag | None:
    found = safe_select(container, selector)
    return found[0] if found else None


def safe_text(container: BeautifulSoup | Tag | None, selector: str | None) -> str:
    node = safe_first(container, selector)
    if node is None:
        return ""
    return node.get_text(" ", strip=True)


def safe_attr(container: BeautifulSoup | Tag | None, selector: str | None, attr: str) -> str:
    node = safe_first(container, selector)
    if node is None:
        return ""
    return str(node.get(attr) or "").strip()

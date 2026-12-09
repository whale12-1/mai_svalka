"""Сбор ссылок со страницы: разделение на страницы и файлы."""
from __future__ import annotations

from bs4 import BeautifulSoup

from .urls import canonicalize_url, is_file_url

SKIP_PREFIXES = ("mailto:", "tel:", "javascript:", "data:")
MAX_LINKS_PER_PAGE = 300


def collect_links(soup: BeautifulSoup | None, base_url: str) -> list[tuple[str, str]]:
    """Возвращает [(canonical_url, anchor_text)] в порядке появления, без дублей."""
    if soup is None:
        return []

    seen: set[str] = set()
    result: list[tuple[str, str]] = []
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        if not href or href.lower().startswith(SKIP_PREFIXES):
            continue
        url = canonicalize_url(href, base_url)
        if not url or url in seen:
            continue
        seen.add(url)
        text = anchor.get_text(" ", strip=True)[:200]
        result.append((url, text))
        if len(result) >= MAX_LINKS_PER_PAGE:
            break
    return result


def split_links(links: list[tuple[str, str]]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Делит ссылки на (файлы, страницы)."""
    files: list[tuple[str, str]] = []
    pages: list[tuple[str, str]] = []
    for url, text in links:
        (files if is_file_url(url) else pages).append((url, text))
    return files, pages

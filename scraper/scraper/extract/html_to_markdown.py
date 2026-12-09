"""HTML → чистый Markdown без шапок, меню, футеров и рекламы."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup
from markdownify import markdownify

REMOVE_TAGS = (
    "script", "style", "noscript", "nav", "header", "footer", "aside",
    "form", "svg", "iframe", "button", "input",
)
REMOVE_SELECTORS = (
    ".menu", ".navbar", ".breadcrumbs", ".breadcrumb", ".cookie", ".cookies",
    ".sidebar", ".side-bar", ".nav", ".header", ".footer", ".advert", ".banner",
    ".social", ".share", ".pagination", ".subscribe",
)

_WS_RE = re.compile(r"[ \t\u00a0]+")
_BLANKS_RE = re.compile(r"\n{3,}")


def _pick_main(soup: BeautifulSoup):
    candidates = [
        soup.find("main"),
        soup.find("article"),
        soup.find(attrs={"role": "main"}),
    ]
    candidates = [c for c in candidates if c is not None]
    if candidates:
        return max(candidates, key=lambda c: len(c.get_text(" ", strip=True)))
    if soup.body is not None:
        return soup.body
    return soup


def extract_text(html: str) -> tuple[str, str]:
    """Возвращает (title, markdown)."""
    soup = BeautifulSoup(html, "lxml")
    title = ""
    if soup.title and soup.title.string:
        title = soup.title.string.strip()

    for tag in soup.find_all(REMOVE_TAGS):
        tag.decompose()
    for selector in REMOVE_SELECTORS:
        for element in soup.select(selector):
            element.decompose()

    root = _pick_main(soup)
    markdown = markdownify(str(root), heading_style="ATX")

    markdown = _WS_RE.sub(" ", markdown)
    markdown = "\n".join(line.strip() for line in markdown.splitlines())
    markdown = _BLANKS_RE.sub("\n\n", markdown).strip()
    return title, markdown


def content_hash(markdown: str) -> str:
    import hashlib

    return hashlib.sha256(markdown.encode("utf-8", "ignore")).hexdigest()

"""Универсальный адаптер: httpx + BeautifulSoup + markdownify."""
from __future__ import annotations

from ..fetching import FetchedPage
from .base import ArticleItem, BaseSiteAdapter

CATEGORY_KEYWORDS = (
    ("debts", ("долг", "задолженност", "академическ")),
    ("rules", ("пересдач", "сесси", "зачёт", "зачет", "отчислен", "регламент", "правил")),
    ("reviews", ("обзор", "кафедр", "отзыв", "институт")),
    ("guide", ("гайд", "как ", "инструкц", "совет", "лайфхак", "гайд")),
)

MIN_ARTICLE_CHARS = 700


def guess_category(title: str, markdown: str) -> str:
    haystack = f"{title} {markdown[:2000]}".lower()
    for category, keywords in CATEGORY_KEYWORDS:
        if any(keyword in haystack for keyword in keywords):
            return category
    return "other"


class UniversalWebAdapter(BaseSiteAdapter):
    """Лёгкий адаптер для любых сайтов без JS-рендеринга."""

    name = "universal"

    def seed_urls(self) -> list[str]:
        seeds = self.config.get("seed_urls") or []
        if not seeds:
            seeds = [self.source["base_url"]]
        return [str(url) for url in seeds]

    def extract_article(self, soup, markdown: str, title: str, url: str) -> ArticleItem | None:
        if not self.config.get("save_articles", True):
            return None
        if len(markdown) < int(self.config.get("min_article_chars", MIN_ARTICLE_CHARS)):
            return None
        return ArticleItem(
            url=url,
            title=(title or "Без названия")[:300],
            markdown=markdown,
            category=guess_category(title or "", markdown),
        )

    def parse(self, page: FetchedPage, markdown: str):
        parsed = super().parse(page, markdown)
        max_files = int(self.config.get("max_files_per_page", 20))
        parsed.files = parsed.files[:max_files]
        return parsed

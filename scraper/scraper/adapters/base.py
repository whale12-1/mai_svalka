"""Базовый интерфейс адаптера сайта."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..extract.html_to_markdown import extract_text
from ..extract.links import collect_links, split_links
from ..extract.urls import canonicalize_url, filename_from_url, is_file_url, same_site
from ..fetching import FetchedPage
from ..logging_setup import get_logger
from ..settings import Settings

logger = get_logger("adapter.base")


@dataclass(slots=True)
class TeacherCandidate:
    full_name: str
    department_code: str | None = None
    academic_degree: str | None = None
    official_url: str | None = None
    subjects: list[str] = field(default_factory=list)
    bio: str | None = None


@dataclass(slots=True)
class ReviewItem:
    teacher_name: str
    text: str
    rating: float | None = None
    review_date: date | None = None
    url: str = ""
    department_code: str | None = None
    subject: str | None = None


@dataclass(slots=True)
class FileCandidate:
    url: str
    filename: str
    anchor_text: str = ""
    page_url: str = ""


@dataclass(slots=True)
class ArticleItem:
    url: str
    title: str
    markdown: str
    category: str = "other"


@dataclass(slots=True)
class ParsedPage:
    url: str
    title: str
    markdown: str
    links: list[tuple[str, int]] = field(default_factory=list)
    files: list[FileCandidate] = field(default_factory=list)
    teachers: list[TeacherCandidate] = field(default_factory=list)
    reviews: list[ReviewItem] = field(default_factory=list)
    article: ArticleItem | None = None


class BaseSiteAdapter(ABC):
    """Базовый адаптер: общий парсинг текста, ссылок и файлов."""

    name = "base"
    max_links = 200

    def __init__(self, source: dict[str, Any], settings: Settings) -> None:
        self.source = source
        self.settings = settings
        self.config: dict[str, Any] = source.get("config_json") or {}
        self.allowed_domains: list[str] = list(source.get("allowed_domains") or [])
        self._follow_re: re.Pattern[str] | None = None
        self._seeds: set[str] | None = None
        self._compile_follow_regex()

    @abstractmethod
    def seed_urls(self) -> list[str]:
        """Стартовые URL обхода."""

    # --- ограничение обхода по URL (config_json.follow_link_regex) ---
    def _compile_follow_regex(self) -> None:
        """`follow_link_regex` — regex по КАНОНИЧЕСКОМУ URL целиком.

        Нужен на больших сайтах (mai.ru): без него `should_follow` пускает всю
        навигацию, и лимит `max_pages` сгорает на меню вместо карточек изданий.
        """
        pattern = self.config.get("follow_link_regex")
        if not pattern:
            return
        try:
            self._follow_re = re.compile(str(pattern), re.IGNORECASE)
        except re.error as exc:  # битый конфиг не должен ронять обход
            logger.warning("Некорректный follow_link_regex %r: %s", pattern, exc)

    def _canonical(self, url: str) -> str:
        return (
            canonicalize_url(
                url,
                self.source.get("base_url"),
                keep_trailing_slash=bool(self.config.get("keep_trailing_slash")),
            )
            or url
        )

    def _seed_set(self) -> set[str]:
        """Канонические стартовые URL: они обходятся всегда, минуя `follow_link_regex`."""
        if self._seeds is None:
            seeds = {self._canonical(url) for url in self.seed_urls()}
            seeds.discard("")
            self._seeds = seeds
        return self._seeds

    def should_follow(self, url: str) -> bool:
        if is_file_url(url):
            return False
        if not same_site(url, self.allowed_domains, allow_local=self.settings.allow_local_domains):
            return False
        if self._follow_re is None:
            return True
        canonical = self._canonical(url)
        if canonical in self._seed_set():
            return True
        return bool(self._follow_re.search(canonical))

    def parse(self, page: FetchedPage, markdown: str) -> ParsedPage:
        links = collect_links(page.soup, page.final_url)
        file_links, page_links = split_links(links)
        return ParsedPage(
            url=page.final_url,
            title=page.title,
            markdown=markdown,
            links=page_links[: self.max_links],
            files=[
                FileCandidate(
                    url=url, filename=filename_from_url(url), anchor_text=text, page_url=page.final_url
                )
                for url, text in file_links
            ],
            teachers=self.extract_teachers(page.soup, page.final_url),
            reviews=self.extract_reviews(page.soup, page.final_url),
            article=self.extract_article(page.soup, markdown, page.title, page.final_url),
        )

    def extract_teachers(self, soup, url: str) -> list[TeacherCandidate]:
        return []

    def extract_reviews(self, soup, url: str) -> list[ReviewItem]:
        return []

    def extract_article(self, soup, markdown: str, title: str, url: str) -> ArticleItem | None:
        return None

    # утилита для наследников
    @staticmethod
    def html_to_text(html: str) -> tuple[str, str]:
        return extract_text(html)

"""Базовый интерфейс адаптера сайта."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..extract.html_to_markdown import extract_text
from ..extract.links import collect_links, split_links
from ..extract.urls import filename_from_url, is_file_url, same_site
from ..fetching import FetchedPage
from ..settings import Settings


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

    @abstractmethod
    def seed_urls(self) -> list[str]:
        """Стартовые URL обхода."""

    def should_follow(self, url: str) -> bool:
        if is_file_url(url):
            return False
        return same_site(url, self.allowed_domains, allow_local=self.settings.allow_local_domains)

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

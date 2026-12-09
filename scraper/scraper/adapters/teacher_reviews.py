"""Конфигурируемый адаптер сайтов с отзывами о преподавателях.

Все правила задаются в `config_json` источника (CSS-селекторы), поэтому
подключение нового сайта отзывов не требует правки кода.
"""
from __future__ import annotations

from ..extract.dates import parse_date
from ..logging_setup import get_logger
from .base import ReviewItem
from .selectors import safe_attr, safe_select, safe_text
from .universal import UniversalWebAdapter

logger = get_logger("adapter.reviews")

MAX_REVIEWS_PER_PAGE = 100


class TeacherReviewsAdapter(UniversalWebAdapter):
    name = "teacher_reviews"

    def _selectors(self) -> dict[str, str]:
        return self.config.get("selectors") or {}

    def seed_urls(self) -> list[str]:
        urls = self.config.get("list_urls") or []
        page_limit = int(self.config.get("page_limit", 1))
        seeds: list[str] = []
        for pattern in urls:
            pattern = str(pattern)
            if "{n}" in pattern:
                seeds.extend(pattern.replace("{n}", str(page)) for page in range(1, page_limit + 1))
            else:
                seeds.append(pattern)
        if not seeds:
            seeds = [self.source["base_url"]]
        return seeds

    def extract_reviews(self, soup, url: str) -> list[ReviewItem]:
        if soup is None:
            return []

        selectors = self._selectors()
        container_selector = selectors.get("review_container")
        containers = safe_select(soup, container_selector)
        if container_selector and not containers:
            logger.warning("Селектор %s не найден на %s", container_selector, url)
            return []

        items = containers or [soup]
        reviews: list[ReviewItem] = []

        table_mode = self.config.get("name_mode") == "table"
        if table_mode:
            return self._extract_from_table(soup, url, selectors)

        for container in items[:MAX_REVIEWS_PER_PAGE]:
            teacher_name = safe_text(container, selectors.get("teacher_name"))
            text = safe_text(container, selectors.get("text"))
            if not teacher_name or len(text) < 15:
                continue

            rating_raw = safe_text(container, selectors.get("rating"))
            rating = None
            if rating_raw:
                digits = "".join(ch for ch in rating_raw.replace(",", ".") if ch.isdigit() or ch == ".")
                try:
                    rating = float(digits) if digits else None
                except ValueError:
                    rating = None
                if rating is not None and not (1 <= rating <= 5):
                    rating = None

            date_raw = safe_attr(container, selectors.get("date"), "datetime") or safe_text(
                container, selectors.get("date")
            )

            reviews.append(
                ReviewItem(
                    teacher_name=teacher_name,
                    text=text[:4000],
                    rating=rating,
                    review_date=parse_date(date_raw),
                    url=url,
                    department_code=safe_text(container, selectors.get("department")) or None,
                    subject=safe_text(container, selectors.get("subject")) or None,
                )
            )
        return reviews

    def _extract_from_table(self, soup, url: str, selectors: dict[str, str]) -> list[ReviewItem]:
        """Режим таблицы: строка = преподаватель (ФИО + агрегаты), без текста отзыва."""
        reviews: list[ReviewItem] = []
        row_selector = selectors.get("row") or "tr"
        for row in safe_select(soup, row_selector)[:MAX_REVIEWS_PER_PAGE]:
            teacher_name = safe_text(row, selectors.get("teacher_name"))
            if not teacher_name:
                continue
            text = safe_text(row, selectors.get("text"))
            reviews.append(
                ReviewItem(
                    teacher_name=teacher_name,
                    text=(text or "Агрегированные данные без текста отзыва")[:4000],
                    url=url,
                    department_code=safe_text(row, selectors.get("department")) or None,
                )
            )
        return reviews

"""Сохранение текстовых статей/гайдов в knowledge_articles."""
from __future__ import annotations

import hashlib

from .. import repository
from ..adapters.base import ArticleItem
from ..logging_setup import get_logger

logger = get_logger("pipeline.articles")


def save_article(article: ArticleItem, source_id: int | None) -> bool:
    content_hash = hashlib.sha256(article.markdown.encode("utf-8", "ignore")).hexdigest()
    try:
        created = repository.upsert_article(
            source_id=source_id,
            url=article.url,
            title=article.title,
            category=article.category,
            content_md=article.markdown,
            content_hash=content_hash,
        )
    except Exception as exc:  # noqa: BLE001 — ошибка БД не должна ронять обход
        logger.warning("Не удалось сохранить статью %s: %s", article.url, exc)
        return False
    if created:
        logger.info("Статья сохранена: %s (%s)", article.title[:60], article.category)
    return created

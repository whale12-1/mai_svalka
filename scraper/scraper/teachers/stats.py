"""Агрегаты по отзывам: детерминированный хэш и статистика."""
from __future__ import annotations

import hashlib
from typing import Any


def review_hash(*, source_url: str, teacher_name: str, text: str, review_date: Any = None) -> str:
    """Стабильный хэш отзыва: защита от дублей при повторных обходах."""
    payload = "|".join(
        [
            (source_url or "").strip(),
            (teacher_name or "").strip().lower().replace("ё", "е"),
            (text or "").strip()[:2000],
            str(review_date or ""),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8", "ignore")).hexdigest()


def average_rating(reviews: list[dict[str, Any]]) -> float | None:
    values = [float(r["rating"]) for r in reviews if r.get("rating") is not None]
    if not values:
        return None
    return round(sum(values) / len(values), 2)

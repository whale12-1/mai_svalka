"""Пороги полуавтоматической модерации Telegram-материалов (чистая логика).

Приоритет явный и без недостижимых ветвей:

1. `not is_educational` **или** `confidence < TG_REJECT_BELOW` → `rejected`
   (мусор/флуд, в админ-чат НЕ пишем — анти-спам);
2. `confidence >= TG_AUTO_APPROVE_CONFIDENCE` **и** предмет распознан → `approved`
   (сразу в библиотеку, карточка админу не отправляется);
3. всё остальное (средняя уверенность либо не определён предмет/преподаватель)
   → `pending` (карточка в `TG_ADMIN_CHAT_ID`).
"""
from __future__ import annotations

from typing import Any

STATUS_REJECTED = "rejected"
STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"

DEFAULT_AUTO_APPROVE = 0.80
DEFAULT_REJECT_BELOW = 0.45


def decide_moderation(
    classification: dict[str, Any],
    *,
    subject_resolved: bool,
    auto_threshold: float = DEFAULT_AUTO_APPROVE,
    reject_below: float = DEFAULT_REJECT_BELOW,
) -> tuple[str, str]:
    """Возвращает `(moderation_status, moderation_note)` для очереди."""
    try:
        confidence = float(classification.get("confidence") or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    is_educational = bool(classification.get("is_educational"))

    if not is_educational or confidence < reject_below:
        return STATUS_REJECTED, f"AI: не учебный материал (confidence {confidence:.2f})"

    if confidence >= auto_threshold and subject_resolved:
        return STATUS_APPROVED, f"AI auto-approve ({confidence:.2f})"

    return STATUS_PENDING, f"AI confidence {confidence:.2f} — нужна проверка"


def merged_findings(findings: dict[str, Any] | None) -> dict[str, Any]:
    """Накладывает ручные правки модератора поверх результата ИИ.

    В `ai_classification` ручные правки лежат в `manual_override` (их пишет
    `POST /scraper/moderation/{id}/resolve`), а ингест читает уже «эффективные»
    значения через эту функцию.
    """
    data = dict(findings or {})
    override = data.get("manual_override")
    if isinstance(override, dict):
        for key, value in override.items():
            if value not in (None, ""):
                data[key] = value
    return data


__all__ = [
    "DEFAULT_AUTO_APPROVE",
    "DEFAULT_REJECT_BELOW",
    "STATUS_APPROVED",
    "STATUS_PENDING",
    "STATUS_REJECTED",
    "decide_moderation",
    "merged_findings",
]

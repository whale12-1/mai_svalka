"""Entity Resolution: склейка вариантов ФИО в одну запись `teachers`."""
from __future__ import annotations

import difflib
import re
from typing import Any

from .. import repository
from ..logging_setup import get_logger
from .normalize import guess_department_code, normalize_fio

logger = get_logger("teachers.resolver")

MERGE_THRESHOLD = 0.86


def _initials_of(normalized_name: str) -> str:
    parts = (normalized_name or "").split(" ", 1)
    return parts[1] if len(parts) > 1 else ""


def _score(candidate: dict[str, Any], *, initials: str, normalized: str, department_id: int | None) -> float:
    score = 0.0
    candidate_initials = _initials_of(candidate.get("normalized_name") or "")

    if initials and candidate_initials:
        if initials == candidate_initials:
            score += 1.0
        elif initials.startswith(candidate_initials) or candidate_initials.startswith(initials):
            score += 0.6
        else:
            score -= 0.2
    elif initials and not candidate_initials:
        score += 0.55  # есть запись «Чечиков», пришло «Чечиков А.Б.» — обновляем её

    if department_id and candidate.get("department_id") == department_id:
        score += 0.45
    elif department_id and not candidate.get("department_id"):
        score += 0.10

    score += 0.3 * difflib.SequenceMatcher(
        None, normalized, candidate.get("normalized_name") or ""
    ).ratio()
    return score


def _merge_payload(
    candidate: dict[str, Any],
    *,
    initials: str,
    normalized: str,
    department_id: int | None,
    academic_degree: str | None,
    official_url: str | None,
    subjects: list[str],
    bio: str | None,
) -> dict[str, Any]:
    updates: dict[str, Any] = {}

    if official_url and not candidate.get("official_url"):
        updates["official_url"] = official_url[:600]
    if academic_degree and not candidate.get("academic_degree"):
        updates["academic_degree"] = academic_degree[:200]
    if bio and not candidate.get("bio_raw"):
        updates["bio_raw"] = bio[:20000]
    if department_id and not candidate.get("department_id"):
        updates["department_id"] = department_id

    if subjects:
        existing = list(candidate.get("subjects_json") or [])
        merged = existing + [item for item in subjects if item not in existing]
        if merged != existing:
            updates["subjects_json"] = merged[:50]

    # Повышаем точность ключа: «чечиков» → «чечиков аб»
    if initials and not _initials_of(candidate.get("normalized_name") or ""):
        updates["normalized_name"] = normalized

    return updates


def find_or_create_teacher(
    *,
    full_name: str,
    department_code: str | None = None,
    academic_degree: str | None = None,
    official_url: str | None = None,
    subjects: list[str] | None = None,
    bio: str | None = None,
    department_map: dict[str, int] | None = None,
) -> int | None:
    """Возвращает id преподавателя, склеивая дубликаты ФИО."""
    parts = normalize_fio(full_name)
    if parts is None:
        return None

    department_map = department_map or repository.department_ids_by_code()
    code = (department_code or "").upper().strip() or guess_department_code(full_name)
    if code and re.fullmatch(r"I\d{1,2}", code):
        # /foreign/staff-i11/ → «I11» (латиница) → код справочника «И-11».
        code = f"И-{code[1:]}"
    department_id = department_map.get(code) if code else None
    if code and department_id is None:
        # Институты №11/№12: их кафедр может не быть в справочнике — создаём по коду
        # (`1101` → институт №11), иначе преподаватель попадёт в «без кафедры».
        created = repository.ensure_department(code)
        if created:
            department_id = created
            department_map[code] = created

    candidates = repository.teacher_candidates(parts.surname, parts.normalized_name)
    best: dict[str, Any] | None = None
    best_score = 0.0
    for candidate in candidates:
        score = _score(
            candidate,
            initials=parts.initials,
            normalized=parts.normalized_name,
            department_id=department_id,
        )
        if score > best_score:
            best, best_score = candidate, score

    if best is not None and best_score >= MERGE_THRESHOLD:
        updates = _merge_payload(
            best,
            initials=parts.initials,
            normalized=parts.normalized_name,
            department_id=department_id,
            academic_degree=academic_degree,
            official_url=official_url,
            subjects=subjects or [],
            bio=bio,
        )
        if updates:
            try:
                repository.update_teacher_fields(int(best["id"]), updates)
            except Exception as exc:  # noqa: BLE001 — коллизия уникального ключа
                logger.debug("Не удалось обновить преподавателя %s: %s", best["id"], exc)
        return int(best["id"])

    payload = {
        "full_name": parts.full_name,
        "surname": parts.surname,
        "normalized_name": parts.normalized_name,
        "department_id": department_id,
        "academic_degree": academic_degree[:200] if academic_degree else None,
        "official_url": official_url[:600] if official_url else None,
        "subjects_json": (subjects or [])[:50],
        "bio_raw": bio[:20000] if bio else None,
    }
    try:
        return repository.insert_teacher(payload)
    except Exception as exc:  # noqa: BLE001 — гонка/уникальный ключ
        logger.debug("Вставка преподавателя не удалась (%s), ищу существующего", exc)
        for candidate in repository.teacher_candidates(parts.surname, parts.normalized_name):
            if candidate.get("normalized_name") == parts.normalized_name:
                return int(candidate["id"])
        return None

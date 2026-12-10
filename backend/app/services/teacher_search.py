"""Условия поиска преподавателей: «преподаватели предмета» для `/teachers` и `/directory/teachers`."""
from __future__ import annotations

from sqlalchemy import Text, cast, or_, select

from ..models import Material
from ..models_knowledge import Subject, Teacher


def subject_teacher_condition(subject: Subject):
    """Условие «преподаватель относится к предмету».

    Источники (как в `/tree/subjects/{id}/teachers`): кафедра предмета,
    привязка материалов к преподавателю, `teachers.subjects_json`.
    Отзывы (`teacher_reviews`) не содержат названия предмета — колонки `subject`
    в таблице нет, поэтому по ним фильтровать нечего.
    """
    conditions = []
    if subject.department_id is not None:
        conditions.append(Teacher.department_id == subject.department_id)
    conditions.append(
        Teacher.id.in_(
            select(Material.teacher_id).where(
                Material.subject_id == subject.id,
                Material.teacher_id.is_not(None),
            )
        )
    )
    conditions.append(
        cast(Teacher.subjects_json, Text).ilike(f"%{subject.canonical_name}%")
    )
    return or_(*conditions)

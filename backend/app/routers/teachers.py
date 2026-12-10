"""Досье преподавателей: поиск, карточка, ручная правка профиля."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Text, cast, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..db import get_db
from ..deps import require_admin
from ..models import Material
from ..models_knowledge import Department, Institute, Teacher
from ..services.teacher_context import normalize_aliases
from ..schemas_knowledge import (
    TeacherBriefOut,
    TeacherDetailOut,
    TeacherListOut,
    TeacherReviewOut,
    TeacherUpdateIn,
)

router = APIRouter(prefix="/teachers", tags=["teachers"])


def _brief(t: Teacher, dep: Department | None) -> TeacherBriefOut:
    return TeacherBriefOut(
        id=t.id,
        full_name=t.full_name,
        surname=t.surname,
        aliases=list(t.aliases or []),
        department_id=t.department_id,
        department_code=dep.code if dep else None,
        academic_degree=t.academic_degree,
        teaching_style=t.teaching_style,
        strictness_score=float(t.strictness_score) if t.strictness_score else None,
        reviews_count=t.reviews_count or 0,
        has_profile=t.profile_updated_at is not None,
    )


@router.get("", response_model=TeacherListOut)
async def list_teachers(
    q: str | None = None,
    department_code: str | None = None,
    institute_number: int | None = Query(default=None, ge=1, le=99),
    subject: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Teacher, Department, func.count().over().label("total")).outerjoin(
        Department, Teacher.department_id == Department.id
    )
    if institute_number:
        stmt = stmt.outerjoin(Institute, Department.institute_id == Institute.id).where(
            Institute.number == institute_number
        )
    if q and q.strip():
        norm = q.strip().lower().replace("ё", "е")
        stmt = stmt.where(
            or_(
                Teacher.normalized_name.like(f"{norm}%"),
                Teacher.full_name.ilike(f"%{q.strip()}%"),
            )
        )
    if department_code:
        stmt = stmt.where(Department.code == department_code)
    if subject:
        stmt = stmt.where(cast(Teacher.subjects_json, Text).ilike(f"%{subject.strip()}%"))

    stmt = stmt.order_by(Teacher.full_name).offset((page - 1) * page_size).limit(page_size)
    rows = (await db.execute(stmt)).all()

    items = [_brief(t, dep) for t, dep, _total in rows]
    total = rows[0][2] if rows else 0
    return TeacherListOut(items=items, total=total, page=page, page_size=page_size)


@router.get("/{teacher_id}", response_model=TeacherDetailOut)
async def get_teacher(teacher_id: int, db: AsyncSession = Depends(get_db)):
    stmt = (
        select(Teacher)
        .where(Teacher.id == teacher_id)
        .options(selectinload(Teacher.reviews), selectinload(Teacher.department))
    )
    teacher = (await db.execute(stmt)).scalar_one_or_none()
    if not teacher:
        raise HTTPException(404, "Teacher not found")

    reviews = sorted(
        teacher.reviews,
        key=lambda r: (r.review_date is not None, r.review_date, r.id),
        reverse=True,
    )[:50]

    material_rows = (
        await db.execute(
            select(Material.id, Material.title, Material.type, Material.discipline)
            .where(
                or_(
                    Material.teacher_id == teacher.id,
                    Material.teacher.ilike(f"%{teacher.surname}%"),
                    Material.teacher.ilike(f"%{teacher.full_name}%"),
                )
            )
            .order_by(Material.created_at.desc())
            .limit(10)
        )
    ).all()

    base = _brief(teacher, teacher.department)
    return TeacherDetailOut(
        **base.model_dump(),
        official_url=teacher.official_url,
        subjects_json=list(teacher.subjects_json or []),
        bio_raw=teacher.bio_raw,
        requirements_summary=teacher.requirements_summary,
        exam_tips=teacher.exam_tips,
        ai_assistant_instructions=teacher.ai_assistant_instructions,
        profile_updated_at=teacher.profile_updated_at,
        reviews=[
            TeacherReviewOut(
                id=r.id,
                source_url=r.source_url,
                raw_text=r.raw_text,
                rating=r.rating,
                review_date=r.review_date,
                created_at=r.created_at,
            )
            for r in reviews
        ],
        materials=[
            {"id": mid, "title": title, "type": mtype, "discipline": discipline}
            for mid, title, mtype, discipline in material_rows
        ],
    )


@router.patch("/{teacher_id}", response_model=TeacherDetailOut, dependencies=[Depends(require_admin)])
async def update_teacher(teacher_id: int, data: TeacherUpdateIn, db: AsyncSession = Depends(get_db)):
    teacher = await db.get(Teacher, teacher_id)
    if not teacher:
        raise HTTPException(404, "Teacher not found")

    payload = data.model_dump(exclude_unset=True)
    if "aliases" in payload:
        # Та же нормализация, что в ИИ-профилировщике: lower, ё→е, стоп-слова, dedupe.
        payload["aliases"] = normalize_aliases(payload["aliases"])

    for field, value in payload.items():
        setattr(teacher, field, value)

    # Явный updated_at: от него зависят in-memory индекс и ключ кэша /search/ai.
    await db.execute(update(Teacher).where(Teacher.id == teacher_id).values(updated_at=func.now()))

    await db.commit()
    return await get_teacher(teacher_id, db)

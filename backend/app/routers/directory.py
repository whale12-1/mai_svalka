"""Справочники МАИ: институты, кафедры, предметы."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..models_knowledge import Department, Institute, Subject
from ..schemas_knowledge import DepartmentOut, InstituteOut, SubjectOut

router = APIRouter(prefix="/directory", tags=["directory"])


@router.get("/institutes", response_model=list[InstituteOut])
async def list_institutes(db: AsyncSession = Depends(get_db)):
    stmt = select(Institute).order_by(Institute.number)
    return list((await db.execute(stmt)).scalars().all())


@router.get("/departments", response_model=list[DepartmentOut])
async def list_departments(
    institute_number: int | None = Query(default=None, ge=1, le=99),
    q: str | None = None,
    limit: int = Query(default=500, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Department, Institute.number).outerjoin(
        Institute, Department.institute_id == Institute.id
    )
    if institute_number:
        stmt = stmt.where(Institute.number == institute_number)
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(or_(Department.code.ilike(pattern), Department.name.ilike(pattern)))
    stmt = stmt.order_by(Department.code).limit(limit)

    rows = (await db.execute(stmt)).all()
    return [
        DepartmentOut(
            id=dep.id,
            code=dep.code,
            name=dep.name,
            institute_id=dep.institute_id,
            institute_number=inst_number,
        )
        for dep, inst_number in rows
    ]


@router.get("/subjects", response_model=list[SubjectOut])
async def list_subjects(
    q: str | None = None,
    department_code: str | None = None,
    limit: int = Query(default=500, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Subject)
    if department_code:
        stmt = stmt.join(Department, Subject.department_id == Department.id).where(
            Department.code == department_code
        )
    if q:
        pattern = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Subject.canonical_name).like(pattern),
                func.lower(cast(Subject.aliases, Text)).like(pattern),
            )
        )
    stmt = stmt.order_by(Subject.canonical_name).limit(limit)
    return list((await db.execute(stmt)).scalars().all())

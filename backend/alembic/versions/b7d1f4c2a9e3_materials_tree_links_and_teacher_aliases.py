"""materials tree links + teacher aliases

Revision ID: b7d1f4c2a9e3
Revises: 3e56f369acad
Create Date: 2026-12-10 09:30:00.000000

Расширение схемы под дерево «Институт → Предмет → Преподаватель → Категории»:
* `materials.institute_id/subject_id/teacher_id` — nullable FK (ON DELETE SET NULL),
  чтобы старые загрузки с текстовыми полями продолжали работать;
* составные B-Tree индексы под агрегаты дерева (`GROUP BY`/`count(*)` без Seq Scan);
* `teachers.aliases` — нормализованные студенческие прозвища (нижний регистр).
Тип материала `materials.type` расширяется значениями `homework`/`coursework`
без CHECK-констрейнта (обратная совместимость), допустимый набор — в комментарии колонки.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'b7d1f4c2a9e3'
down_revision: Union[str, None] = '3e56f369acad'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- materials: nullable FK-колонки на дерево знаний ---
    op.add_column('materials', sa.Column('institute_id', sa.Integer(), nullable=True))
    op.add_column('materials', sa.Column('subject_id', sa.Integer(), nullable=True))
    op.add_column('materials', sa.Column('teacher_id', sa.Integer(), nullable=True))
    op.create_foreign_key(
        'fk_materials_institute_id', 'materials', 'institutes',
        ['institute_id'], ['id'], ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_materials_subject_id', 'materials', 'subjects',
        ['subject_id'], ['id'], ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_materials_teacher_id', 'materials', 'teachers',
        ['teacher_id'], ['id'], ondelete='SET NULL',
    )

    # --- составные индексы под запросы /tree/* и фильтры /search/ai ---
    # (teacher_id, subject_id, type) — вкладки карточки преподавателя и список материалов.
    op.create_index(
        'ix_materials_teacher_subject_type',
        'materials',
        ['teacher_id', 'subject_id', 'type'],
        unique=False,
    )
    # (subject_id, teacher_id) — преподаватели предмета.
    op.create_index(
        'ix_materials_subject_teacher',
        'materials',
        ['subject_id', 'teacher_id'],
        unique=False,
    )
    # (institute_id, subject_id) — предметы института.
    op.create_index(
        'ix_materials_institute_subject',
        'materials',
        ['institute_id', 'subject_id'],
        unique=False,
    )

    # Допустимые значения типа материала (CHECK не вводим ради обратной совместимости).
    op.execute(
        "COMMENT ON COLUMN materials.type IS "
        "'lecture|lab|test|exam|report|homework|coursework|other'"
    )

    # --- teachers.aliases: студенческие прозвища (lower, ё→е) ---
    op.add_column(
        'teachers',
        sa.Column(
            'aliases',
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column('teachers', 'aliases')
    op.execute("COMMENT ON COLUMN materials.type IS NULL")
    op.drop_index('ix_materials_institute_subject', table_name='materials')
    op.drop_index('ix_materials_subject_teacher', table_name='materials')
    op.drop_index('ix_materials_teacher_subject_type', table_name='materials')
    op.drop_constraint('fk_materials_teacher_id', 'materials', type_='foreignkey')
    op.drop_constraint('fk_materials_subject_id', 'materials', type_='foreignkey')
    op.drop_constraint('fk_materials_institute_id', 'materials', type_='foreignkey')
    op.drop_column('materials', 'teacher_id')
    op.drop_column('materials', 'subject_id')
    op.drop_column('materials', 'institute_id')

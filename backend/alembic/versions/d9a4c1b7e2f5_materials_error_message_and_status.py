"""materials: error_message, CHECK статуса, индексы ленты и отзывов

Revision ID: d9a4c1b7e2f5
Revises: c4e7a91b2d38
Create Date: 2026-12-10

Зачем:
* `materials.error_message` — причина падения индексации или честная пометка
  («формат .doc не индексируется»). Раньше причина жила только в логах воркера,
  и 9 материалов в `failed` нельзя было диагностировать из БД/UI;
* CHECK `ck_materials_status` — в `status` попадали произвольные строки;
* `ix_materials_status` — каталог/лента фильтрует по статусу;
* `ix_reviews_teacher_date` — карточка преподавателя сортирует отзывы по дате
  (`ORDER BY review_date DESC`), был только индекс по `teacher_id`.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d9a4c1b7e2f5"
down_revision: Union[str, None] = "c4e7a91b2d38"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("materials", sa.Column("error_message", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_materials_status",
        "materials",
        "status IN ('processing', 'ready', 'failed')",
    )
    op.create_index("ix_materials_status", "materials", ["status"])
    op.create_index(
        "ix_reviews_teacher_date",
        "teacher_reviews",
        ["teacher_id", sa.text("review_date DESC")],
    )


def downgrade() -> None:
    op.drop_index("ix_reviews_teacher_date", table_name="teacher_reviews")
    op.drop_index("ix_materials_status", table_name="materials")
    op.drop_constraint("ck_materials_status", "materials", type_="check")
    op.drop_column("materials", "error_message")

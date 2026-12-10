"""telegram sources and moderation

Revision ID: c4e7a91b2d38
Revises: b7d1f4c2a9e3
Create Date: 2026-12-10 12:00:00.000000

Фаза 3: автосбор учебных материалов из Telegram-каналов/чатов.

* `web_sources` расширяется полями Telegram-источника (source_type='telegram'),
  чтобы переиспользовать очередь `scraped_items_queue`, журнал `crawl_runs`
  и существующую модерацию/API без переделки NOT NULL FK.
* `telegram_messages` — идемпотентность по `(chat_id, message_id)` и аудит:
  один и тот же конспект, пересланный в 3 чата, не даёт 3 карточки.
* `scraped_items_queue.notified_at` — анти-спам в админ-чате: карточка уходит
  один раз и только для `pending`.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'c4e7a91b2d38'
down_revision: Union[str, None] = 'b7d1f4c2a9e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- 1. web_sources: поля Telegram-источника -----------------------------
    op.add_column('web_sources', sa.Column('chat_ref', sa.String(length=300), nullable=True))
    op.add_column('web_sources', sa.Column('tg_chat_id', sa.BigInteger(), nullable=True))
    op.add_column(
        'web_sources',
        sa.Column('default_institute_id', sa.Integer(), nullable=True),
    )
    op.add_column(
        'web_sources',
        sa.Column('default_subject_id', sa.Integer(), nullable=True),
    )
    op.add_column('web_sources', sa.Column('last_message_id', sa.BigInteger(), nullable=True))
    op.add_column(
        'web_sources',
        sa.Column('history_limit', sa.Integer(), server_default='100', nullable=False),
    )
    op.add_column(
        'web_sources',
        sa.Column('last_sync_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_foreign_key(
        'fk_sources_default_institute',
        'web_sources',
        'institutes',
        ['default_institute_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_sources_default_subject',
        'web_sources',
        'subjects',
        ['default_subject_id'],
        ['id'],
        ondelete='SET NULL',
    )
    # Один и тот же чат нельзя завести дважды (после resolve @username -> numeric id).
    op.create_index(
        'uq_sources_tg_chat',
        'web_sources',
        ['tg_chat_id'],
        unique=True,
        postgresql_where=sa.text('tg_chat_id IS NOT NULL'),
    )

    # --- 2. Очередь модерации: факт отправки карточки в админ-чат -------------
    op.add_column(
        'scraped_items_queue',
        sa.Column('notified_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        'ix_queue_pending_notified',
        'scraped_items_queue',
        ['moderation_status', 'created_at'],
        unique=False,
        postgresql_where=sa.text("moderation_status = 'pending'"),
    )

    # --- 3. Идемпотентность сообщений Telegram --------------------------------
    op.create_table(
        'telegram_messages',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('source_id', sa.Integer(), nullable=False),
        sa.Column('chat_id', sa.BigInteger(), nullable=False),
        sa.Column('message_id', sa.BigInteger(), nullable=False),
        sa.Column('grouped_id', sa.BigInteger(), nullable=True),
        sa.Column('message_date', sa.DateTime(timezone=True), nullable=True),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('reason', sa.String(length=200), nullable=True),
        sa.Column('file_sha256', sa.String(length=64), nullable=True),
        sa.Column('file_size', sa.Integer(), nullable=True),
        sa.Column('queue_item_id', sa.Integer(), nullable=True),
        sa.Column(
            'processed_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(['queue_item_id'], ['scraped_items_queue.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['source_id'], ['web_sources.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('chat_id', 'message_id', name='uq_tg_message'),
    )
    op.create_index(
        'ix_tg_messages_source', 'telegram_messages', ['source_id', 'message_id'], unique=False
    )


def downgrade() -> None:
    op.drop_index('ix_tg_messages_source', table_name='telegram_messages')
    op.drop_table('telegram_messages')
    op.drop_index(
        'ix_queue_pending_notified',
        table_name='scraped_items_queue',
        postgresql_where=sa.text("moderation_status = 'pending'"),
    )
    op.drop_column('scraped_items_queue', 'notified_at')
    op.drop_index(
        'uq_sources_tg_chat',
        table_name='web_sources',
        postgresql_where=sa.text('tg_chat_id IS NOT NULL'),
    )
    op.drop_constraint('fk_sources_default_subject', 'web_sources', type_='foreignkey')
    op.drop_constraint('fk_sources_default_institute', 'web_sources', type_='foreignkey')
    op.drop_column('web_sources', 'last_sync_at')
    op.drop_column('web_sources', 'history_limit')
    op.drop_column('web_sources', 'last_message_id')
    op.drop_column('web_sources', 'default_subject_id')
    op.drop_column('web_sources', 'default_institute_id')
    op.drop_column('web_sources', 'tg_chat_id')
    op.drop_column('web_sources', 'chat_ref')

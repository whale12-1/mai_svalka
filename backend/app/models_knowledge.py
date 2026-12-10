"""ORM-модели подсистемы сбора знаний МАИ (scraper) и досье преподавателей.

Регистрируются в Base.metadata через import в app/models.py — это необходимо Alembic.
Источник истины по фактической схеме — соответствующая миграция Alembic.
"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Institute(Base):
    """Институт МАИ (номер 1..12)."""

    __tablename__ = "institutes"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(SmallInteger, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    short_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    departments: Mapped[list["Department"]] = relationship(back_populates="institute")


class Department(Base):
    """Кафедра МАИ (код вида 304, 806, И-11)."""

    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    institute_id: Mapped[int | None] = mapped_column(
        ForeignKey("institutes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    institute: Mapped[Institute | None] = relationship(back_populates="departments")
    teachers: Mapped[list["Teacher"]] = relationship(back_populates="department")


class Subject(Base):
    """Канонический предмет + алиасы (матан / матанализ / математический анализ)."""

    __tablename__ = "subjects"

    id: Mapped[int] = mapped_column(primary_key=True)
    canonical_name: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    aliases: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Teacher(Base):
    """Досье преподавателя."""

    __tablename__ = "teachers"
    __table_args__ = (
        UniqueConstraint("normalized_name", "department_id", name="uq_teachers_norm_dept"),
        Index(
            "uq_teachers_norm_nodept",
            "normalized_name",
            unique=True,
            postgresql_where=text("department_id IS NULL"),
        ),
        Index("ix_teachers_normalized", "normalized_name"),
        Index(
            "ix_teachers_normalized_pattern",
            "normalized_name",
            postgresql_ops={"normalized_name": "varchar_pattern_ops"},
        ),
        CheckConstraint("length(surname) >= 2", name="ck_teachers_surname_len"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    # Нормализованная фамилия (lower, ё→е) — для индексного поиска в /search/ai.
    surname: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    normalized_name: Mapped[str] = mapped_column(String(200), nullable=False)
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True
    )
    academic_degree: Mapped[str | None] = mapped_column(String(200), nullable=True)
    official_url: Mapped[str | None] = mapped_column(String(600), nullable=True)
    subjects_json: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # Студенческие прозвища в нижнем регистре («чеча»): источник — ИИ-профилировщик
    # и ручная правка через PATCH /teachers/{id}. Используются O(1)-индексом /search/ai.
    aliases: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    bio_raw: Mapped[str | None] = mapped_column(Text, nullable=True)

    teaching_style: Mapped[str | None] = mapped_column(String(60), nullable=True)
    strictness_score: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), nullable=True)
    requirements_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    exam_tips: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_assistant_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)

    reviews_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    reviews_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    profile_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    department: Mapped[Department | None] = relationship(back_populates="teachers")
    reviews: Mapped[list["TeacherReview"]] = relationship(
        back_populates="teacher", cascade="all, delete-orphan"
    )


class TeacherReview(Base):
    """Сырой отзыв о преподавателе с внешнего источника."""

    __tablename__ = "teacher_reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    teacher_id: Mapped[int] = mapped_column(
        ForeignKey("teachers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("web_sources.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    rating: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), nullable=True)
    review_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    review_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    teacher: Mapped[Teacher] = relationship(back_populates="reviews")


class WebSource(Base):
    """Реестр источников для парсера (сайты и Telegram-каналы)."""

    __tablename__ = "web_sources"
    __table_args__ = (
        Index("ix_sources_active", "is_active"),
        Index("ix_sources_type", "source_type"),
        Index("ix_sources_due", "is_active", "last_crawled_at"),
        # Один и тот же Telegram-чат нельзя завести дважды (после resolve username → id).
        Index(
            "uq_sources_tg_chat",
            "tg_chat_id",
            unique=True,
            postgresql_where=text("tg_chat_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    base_url: Mapped[str] = mapped_column(String(600), nullable=False)
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)
    adapter_name: Mapped[str] = mapped_column(String(60), nullable=False)
    crawl_interval_hours: Mapped[int] = mapped_column(Integer, nullable=False, server_default="168")
    max_pages: Mapped[int] = mapped_column(Integer, nullable=False, server_default="50")
    allowed_domains: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    config_json: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    last_crawled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Ручной запуск из API без брокера: scheduler видит метку и запускает источник.
    run_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # --- Фаза 3: Telegram-источник (source_type='telegram') ---
    # `@username`, ссылка t.me/... или numeric chat_id в виде строки.
    chat_ref: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Резолвнутый numeric id (уникален, защищает от дублей @username/ссылка).
    tg_chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Приоритетные подсказки дерева знаний для всех материалов канала.
    default_institute_id: Mapped[int | None] = mapped_column(
        ForeignKey("institutes.id", ondelete="SET NULL"), nullable=True
    )
    default_subject_id: Mapped[int | None] = mapped_column(
        ForeignKey("subjects.id", ondelete="SET NULL"), nullable=True
    )
    # Курсор прочитанного: id последнего обработанного сообщения.
    last_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    history_limit: Mapped[int] = mapped_column(Integer, nullable=False, server_default="100")
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    runs: Mapped[list["CrawlRun"]] = relationship(back_populates="source", cascade="all, delete-orphan")


class CrawlRun(Base):
    """Журнал запусков обхода источника."""

    __tablename__ = "crawl_runs"
    __table_args__ = (Index("ix_runs_source_started", "source_id", "started_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(
        ForeignKey("web_sources.id", ondelete="CASCADE"), nullable=False
    )
    trigger: Mapped[str] = mapped_column(String(20), nullable=False, server_default="schedule")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="running")
    pages_scanned: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    pages_changed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    items_created: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    items_skipped: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    source: Mapped[WebSource] = relationship(back_populates="runs")


class CrawledPage(Base):
    """Трекинг обойдённых URL: инкрементальность по content_hash."""

    __tablename__ = "crawled_pages"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(
        ForeignKey("web_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    url: Mapped[str] = mapped_column(String(1000), nullable=False, unique=True)
    title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    etag: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_modified: Mapped[str | None] = mapped_column(String(100), nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_crawled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ScrapedItem(Base):
    """Очередь найденных материалов: карантин / автопубликация."""

    __tablename__ = "scraped_items_queue"
    __table_args__ = (
        Index("ix_queue_status", "moderation_status", "created_at"),
        Index("ix_queue_source", "source_id"),
        # Фаза 3: бот выбирает только pending-карточки Telegram, которые ещё не отправлял.
        Index(
            "ix_queue_pending_notified",
            "moderation_status",
            "created_at",
            postgresql_where=text("moderation_status = 'pending'"),
        ),
        Index(
            "uq_queue_sha",
            "file_sha256",
            unique=True,
            postgresql_where=text("file_sha256 IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(
        ForeignKey("web_sources.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("crawl_runs.id", ondelete="SET NULL"), nullable=True
    )
    item_kind: Mapped[str] = mapped_column(String(20), nullable=False, server_default="material")
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    file_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    filename: Mapped[str | None] = mapped_column(String(300), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    file_md5: Mapped[str | None] = mapped_column(String(32), nullable=True)
    title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    payload_json: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    ai_classification: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    ai_confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    moderation_status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="pending"
    )
    moderation_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    material_id: Mapped[int | None] = mapped_column(
        ForeignKey("materials.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Фаза 3: когда бот отправил карточку в TG_ADMIN_CHAT_ID (анти-спам при бэкфилле).
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TelegramMessage(Base):
    """Идемпотентность сообщений Telegram: (chat_id, message_id) обрабатывается один раз.

    Также аудит: почему сообщение пропущено (видео/стикер/размер/дубль) и в какую
    строку очереди модерации оно попало.
    """

    __tablename__ = "telegram_messages"
    __table_args__ = (
        UniqueConstraint("chat_id", "message_id", name="uq_tg_message"),
        Index("ix_tg_messages_source", "source_id", "message_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(
        ForeignKey("web_sources.id", ondelete="CASCADE"), nullable=False
    )
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    grouped_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    message_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # document|album|cloud|text|other
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    # queued|duplicate|skipped|rejected|ingested|failed
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    queue_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("scraped_items_queue.id", ondelete="SET NULL"), nullable=True
    )
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class KnowledgeArticle(Base):
    """Полезные текстовые статьи/гайды о МАИ (не смешиваются с отзывами)."""

    __tablename__ = "knowledge_articles"
    __table_args__ = (
        Index("ix_articles_tsv", "search_tsv", postgresql_using="gin"),
        Index("ix_articles_category", "category"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("web_sources.id", ondelete="SET NULL"), nullable=True
    )
    url: Mapped[str] = mapped_column(String(1000), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False, server_default="other")
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    search_tsv = mapped_column(TSVECTOR, nullable=True)
    published_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )




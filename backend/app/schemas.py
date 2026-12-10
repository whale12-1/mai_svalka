from datetime import datetime
from pydantic import BaseModel, Field

class MaterialFileOut(BaseModel):
    id: int
    filename: str
    size: int
    mime_type: str
    url: str

class MaterialOut(BaseModel):
    id: int
    title: str
    description: str
    discipline: str
    institute: str
    course: int | None
    semester: int | None
    teacher: str
    type: str
    tags: list[str]
    score: int
    views: int
    downloads: int
    created_at: datetime
    # Привязка к дереву знаний (None у старых записей, загруженных только с текстом).
    institute_id: int | None = None
    subject_id: int | None = None
    teacher_id: int | None = None
    # Статус индексации: ready|processing|failed + честная причина/пометка.
    status: str = "ready"
    error_message: str | None = None
    updated_at: datetime | None = None
    files: list[MaterialFileOut] = []

class MaterialListOut(BaseModel):
    id: int
    title: str
    teacher: str = ""
    # Дисциплина может быть NULL в БД (материал без предмета) — не 500 на /search.
    discipline: str | None = None
    type: str
    tags: list[str]
    score: int
    created_at: datetime
    # Поля для карточек ленты/каталога (Фаза 4 UI).
    institute: str = ""
    course: int | None = None
    downloads: int = 0
    status: str = "ready"

class MaterialPageOut(BaseModel):
    """Пагинированный каталог материалов (`GET /materials`)."""

    items: list[MaterialListOut] = []
    total: int = 0
    page: int = 1
    page_size: int = 20

class VoteIn(BaseModel):
    value: int = Field(ge=-1, le=1)

class SearchResponse(BaseModel):
    items: list[MaterialListOut]
    total: int
    page: int
    page_size: int
    message: str | None = None # <-- ДОБАВИТЬ ЭТУ СТРОКУ

class PostCreate(BaseModel):
    content: str = Field(..., min_length=1)

class PostOut(BaseModel):
    id: int
    content: str
    created_at: datetime

class ThreadCreate(BaseModel):
    title: str = Field(..., max_length=300)
    category: str = "free"
    first_post: str = Field("", description="Текст первого сообщения")

class ThreadOut(BaseModel):
    id: int
    title: str
    category: str
    created_at: datetime
    updated_at: datetime
    posts: list[PostOut] = []
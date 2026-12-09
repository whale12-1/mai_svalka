# docs/02_MODULES_OVERVIEW.md — модули проекта

## backend (`backend/app`)
| Модуль | Ответственность |
|---|---|
| `main.py` | сборка FastAPI, подключение роутеров |
| `config.py` | настройки (env), `scraper_ingest_token`, `admin_api_token`, `ai_teacher_context` |
| `db.py` / `models.py` | async SQLAlchemy, ядро моделей (materials, forum, chunks) |
| `models_knowledge.py` | ORM новых таблиц (справочники, досье, парсер, статьи) |
| `ai_service.py` | локальные ML-модели (эмбеддинги, реранкер) + GigaChat |
| `worker.py` | Celery-задачи OCR/чанкинга/эмбеддингов |
| `storage.py` | MinIO |
| `auth.py` / `deps.py` | анонимный cookie-пользователь; `X-Ingest-Token`, `X-Admin-Token` |
| `services/materials_service.py` | единая точка создания материала (MinIO+БД+Celery) |
| `services/teacher_context.py` | падежный in-memory индекс фамилий, досье в промпт, статьи |
| `routers/materials.py` | пользовательская загрузка/скачивание/репроцессинг |
| `routers/search.py` | поиск, `/search/ai` (RAG + досье) |
| `routers/directory.py` | `/directory/institutes|departments|subjects` |
| `routers/teachers.py` | `/teachers`, `/teachers/{id}`, `PATCH /teachers/{id}` |
| `routers/scraper_admin.py` | `/scraper/sources`, `/scraper/runs`, `/scraper/moderation`, `/scraper/health` |
| `routers/ingest.py` | `POST /internal/ingest/material` (только docker-сеть) |
| `seeds/mai_directory.py` | идемпотентный сид институтов/кафедр/предметов |
| `routers/threads.py`, `votes.py`, `auth.py` | форум, голосования, пользователь |

## scraper (`scraper/scraper`)
| Модуль | Ответственность |
|---|---|
| `__main__.py` | CLI: `scheduler`, `run`, `seed`, `profile`, `reprofile`, `selftest` |
| `settings.py` | env → frozen dataclass, нормализация `DATABASE_URL` в psycopg2 |
| `db.py` | sync engine, короткие сессии |
| `models.py` | Core-описание таблиц (контракт для upsert) |
| `repository.py` | все SQL-операции: источники, прогоны, страницы, очередь, досье |
| `scheduler.py` | тики: due-источники, ручной запуск, профилирование, health-сервер |
| `crawler.py` | обход источника: frontier, robots, rate-limit, дедуп, файлы, ингест |
| `fetching.py` | httpx-клиент на прогон, retry/backoff, robots |
| `ratelimit.py` | пауза 1.5–3 с + джиттер на домен |
| `extract/urls.py` | `canonicalize_url`, `same_site`, детект файлов |
| `extract/html_to_markdown.py` | очистка HTML → Markdown, `content_hash` |
| `extract/links.py` | сбор/разделение ссылок |
| `extract/attachments.py` | потоковое скачивание (64 КБ, spool 1 МБ, лимит, sha256/md5) |
| `extract/dates.py` | парсинг дат (ru + ISO) |
| `adapters/base.py` | `BaseSiteAdapter`, dataclasses `ParsedPage`/`TeacherCandidate`/`ReviewItem` |
| `adapters/universal.py` | универсальный адаптер + эвристики статей |
| `adapters/mai_official.py` | структура МАИ: кафедры, преподаватели, степени |
| `adapters/teacher_reviews.py` | config-driven CSS-адаптер отзывов |
| `ai/client.py` | GigaChat JSON-клиент: retry, таймаут, ремонт JSON, stub |
| `ai/prompts.py` | промпты и стаб-ответы |
| `ai/schemas.py` | Pydantic-валидация ответов LLM |
| `ai/classifier.py` | классификация материалов + матчинг предметов |
| `ai/profiler.py` | досье преподавателя |
| `teachers/normalize.py` | ФИО → фамилия/инициалы |
| `teachers/resolver.py` | Entity Resolution (склейка дублей) |
| `teachers/stats.py` | `review_hash`, средние оценки |
| `pipeline/materials.py` | ингест файла в backend (потоком) |
| `pipeline/articles.py` | `knowledge_articles` |
| `pipeline/reviews.py` | отзывы + преподаватели |
| `http/health.py` | stdlib health-сервер |

## frontend (`frontend/src`)
React 18 + Vite + Tailwind. Страницы: `SearchPage` (библиотека), `MaterialPage`,
`UploadPage`, `ForumPage`, `CreateThreadPage`, `ThreadPage`.
Прокси `/api/*` → `http://backend:8000/*` (префикс `/api` срезается).
UI «Преподаватели» пока отсутствует — данные доступны через API/Swagger.

## bot (`backend/app/bot.py`)
aiogram 3: поиск/фильтры/загрузка файлов через HTTP API backend.

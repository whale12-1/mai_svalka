# docs/01_ARCHITECTURE.md — архитектура mai_svalka

## 1. Сервисы (docker compose)

| Сервис | Образ | Порт(ы) | RAM (факт) | Назначение |
|---|---|---|---|---|
| `db` | `Dockerfile.db` (pgvector/pgvector:pg16 + ru_RU локаль) | 5432 | ~60 MiB | PostgreSQL 16 + pgvector, русский FTS |
| `redis` | redis:7-alpine | 6379 | ~15 MiB | Celery broker/backend + кэш AI-ответов |
| `minio` | pgsty/silo | 9000/9001 | ~125 MiB | S3-хранилище файлов (`materials`) |
| `backend` | `backend/Dockerfile` | 8000 | ~1.2–2.5 GiB | FastAPI + локальные ML-модели (эмбеддинги + реранкер) |
| `worker` | `backend/Dockerfile` | — | ~2.8 GiB | Celery: OCR (Tesseract), чанкинг, эмбеддинги, метаданные |
| `frontend` | node:20-alpine | 5173 | ~130 MiB | React 18 + Vite 5 |
| `bot` | `backend/Dockerfile` | — | ~160 MiB | aiogram 3, ходит в `http://backend:8000` |
| `scraper` | `scraper/Dockerfile` (python:3.12-slim, без ML) | 9100 | **~90–150 MiB** | веб-парсинг, ИИ-классификация, досье преподавателей |

Бюджет памяти WSL в этой среде: **7.6 GiB** на все контейнеры.
`scraper` имеет `mem_limit: 512m` как предохранитель.

## 2. Потоки данных

### 2.1 Загрузка материала пользователем
`POST /materials` (frontend/bot) → `app/services/materials_service.py`
→ MinIO (`uuid/имя_файла`) + `materials` + `material_files` (sha256, legacy md5 тоже распознаётся)
→ для PDF `process_pdf_file.delay` → Celery worker → OCR/текст → чанки → эмбеддинги → `document_chunks`.

### 2.2 Сбор материалов парсером
`scraper` (планировщик) → обход источника → жёсткие фильтры файла (расширение, размер, sha256/md5)
→ ИИ-классификатор (GigaChat) → `scraped_items_queue`
→ если `approved` → `POST http://backend:8000/internal/ingest/material` (X-Ingest-Token)
→ тот же сервис `materials_service` → MinIO + Celery (без дублирования OCR-логики).

### 2.3 Досье преподавателей и `/search/ai`
Отзывы/официальные страницы → `teachers` + `teacher_reviews` (дедуп по `review_hash`)
→ при появлении новых отзывов: `teachers.reviews_hash` меняется
→ ИИ-профилировщик заполняет `requirements_summary`, `exam_tips`, `ai_assistant_instructions`.

При запросе пользователя:
`GET /search/ai?q=...` → `services/teacher_context.py`:
1. `dossier_version` = `count(*):max(updated_at)` по `teachers` (для версии кэша);
2. in-memory индекс фамилий (падежные основы) → O(1) поиск упоминаний;
3. `load_dossiers` — один запрос по найденным id;
4. FTS по `knowledge_articles`;
5. RAG по `document_chunks` (вектор + FTS + реранкер) → GigaChat с блоком досье в системном промпте;
6. кэш Redis `ai_answer:<md5(q)>:d<версия досье>`.

## 3. Схема БД (расширение scraper)

Новые таблицы: `institutes`, `departments`, `subjects`, `teachers`, `teacher_reviews`,
`web_sources`, `crawl_runs`, `crawled_pages`, `scraped_items_queue`, `knowledge_articles`.
Изменение существующей: `material_files.file_hash VARCHAR(32) → VARCHAR(64)` (SHA-256).
Миграция: `backend/alembic/versions/3e56f369acad_scraper_knowledge_base.py`.

Ключевые индексы:
* `ix_teachers_surname` (btree) — точный поиск фамилии;
* `ix_teachers_normalized_pattern` (varchar_pattern_ops) — prefix LIKE без Seq Scan;
* `uq_teachers_norm_dept` / `uq_teachers_norm_nodept` — уникальность ФИО+кафедра;
* `uq_queue_sha` (partial unique по `file_sha256`) — идемпотентность очереди;
* `ix_articles_tsv` (GIN) — FTS статей.

## 4. Кэш HuggingFace — критично

Модели (`deepvk/USER-bge-m3`, `DiTy/cross-encoder-russian-msmarco`, ~2–4.5 ГБ) лежат в
writable-слое контейнеров `backend`/`worker` (`/root/.cache/huggingface`).

**Можно:** `docker compose restart backend worker` (слой сохраняется),
правка кода в смонтированном `./backend:/app` (uvicorn `--reload`).

**Нельзя без подготовки:** `docker compose up -d` после изменения `.env` (compose
пересоздаёт контейнеры → кэш теряется), `up --build backend worker`, `down`.

### Безопасная процедура включения named volume `hf_cache`
```powershell
# 1) бэкап текущего кэша из контейнеров
docker compose cp backend:/root/.cache/huggingface ./.hf_cache_backup/backend
docker compose cp worker:/root/.cache/huggingface  ./.hf_cache_backup/worker
# 2) в docker-compose.yml раскомментировать volume hf_cache для backend и worker
# 3) пересоздать (том пока пустой)
docker compose up -d backend worker
# 4) вернуть кэш в тома
docker compose cp ./.hf_cache_backup/backend/. backend:/root/.cache/huggingface
docker compose cp ./.hf_cache_backup/worker/.  worker:/root/.cache/huggingface
# 5) проверить, что модели грузятся с диска (без скачивания)
docker compose logs worker --tail 30
```
`.hf_cache_backup/` нужно добавить в `.gitignore`.

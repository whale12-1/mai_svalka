# docs/05_CURRENT_STATE.md — фактическое состояние стенда

Дата снимка: **2026-12-10** (ветка `feature/scraper`, коммиты не делались).
Фаза 2 применена: миграция **`b7d1f4c2a9e3`** (дерево знаний + прозвища).

## 1. Контейнеры

| Сервис | Статус | RAM (факт, `docker stats --no-stream`) |
|---|---|---|
| `db` | Up | 69 MiB |
| `redis` | Up | 12 MiB |
| `minio` | Up | 124 MiB |
| `backend` | Up (`/health` → `{"ok":true}`) | 527 MiB в покое, до ~1.9 GiB под нагрузкой |
| `worker` | Up | 2.63 GiB |
| `frontend` | Up (HTTP 200) | 112 MiB |
| `bot` | Up (переподключения SOCKS-прокси, восстанавливается) | 156 MiB |
| **`scraper`** | **Up**, `/health` → `{"ok":true,...}` | **50 MiB** (limit 512 MiB) |

Итого ~3.7 GiB из 7.6 GiB WSL-лимита (до ~5 GiB при активной работе backend).


**Кэш HuggingFace теперь в named volume `hf_cache`** (`mai_svalka_hf_cache`), общий для
`backend` и `worker`. Проверено: после `docker compose up -d backend worker scraper`
(пересоздание контейнеров) обе модели загрузились с диска за секунды, в логах нет
`Downloading`/`Fetching` (в `worker` только предупреждение HF про rate limit).
Перенос кэша: `docker cp | docker cp` через detached `cmd`, том наполнен **до** старта
контейнеров, 60 файлов / 20 симлинков / 2 157 383 234 байт — совпало с контейнером.

## 2. БД

* `alembic current` → **`b7d1f4c2a9e3`** (materials tree links + teacher aliases);
* таблиц: 18 (8 старых + 10 новых), расширены `materials` и `teachers`;
* `materials`: `institute_id/subject_id/teacher_id` (nullable FK `ON DELETE SET NULL`),
  `type` допускает `lecture|lab|test|exam|report|homework|coursework|other`
  (набор зафиксирован комментарием колонки, CHECK нет — обратная совместимость);
* `teachers.aliases` — `JSONB NOT NULL DEFAULT '[]'` (студенческие прозвища, lower);
* `material_files.file_hash` = `varchar(64)` (SHA-256);
* индексы подтверждены `EXPLAIN` (с `SET enable_seqscan = off`):
  `Index Scan using ix_teachers_surname`, `Index Scan using ix_teachers_normalized_pattern`,
  `Index Only Scan` по `ix_materials_teacher_subject_type`, `ix_materials_subject_teacher`,
  `ix_materials_institute_subject` (Seq Scan отсутствует);
* данные: `materials=4` (id 1–2 — backfill `institute_id=8`, `subject_id=1`; id 3 — `homework`,
  id 4 — `lab`, оба с `teacher_id=5`), `institutes=12`, `subjects=24`, `departments=69`,
  `teachers=2`, `document_chunks=0`;
* демо-преподаватель: `teachers.id=5` «Чечиков А.Б.» (`surname='чечиков'`,
  `normalized_name='чечиков аб'`, кафедра 14/код 304, 2 отзыва, досье заполнено DeepSeek),
  **`aliases=["чеча"]`** (через `PATCH /teachers/5`).


## 3. LLM-провайдер

* `LLM_PROVIDER=deepseek` в локальном `.env` (ключ только там; в отчётах маскируется).
* `backend`: `app/llm_client.py` (httpx async/sync, retry 429/5xx/таймауты, откат на GigaChat);
  `ai_service.py` вызывает его, сигнатуры `ask_gigachat` / `extract_search_keywords` /
  `extract_metadata_sync` не изменились.
* `scraper`: `scraper/settings.py` резолвит `SCRAPER_LLM_MODE` → `LLM_PROVIDER` → `gigachat`;
  `ai/client.py` ходит в DeepSeek с `response_format={"type":"json_object"}`, `temperature=0.0`
  и гарантией слова `json` в промпте; ответ проходит `parse_llm_json` + Pydantic.
* Резерв: при сбое DeepSeek автоматически используется GigaChat (в логах
  `[llm] DeepSeek недоступен (...), резервный провайдер GigaChat`).

## 4. Что уже протестировано (факты)

| Проверка | Результат |
|---|---|
| Миграция + сид МАИ | `institutes=12, departments=69, subjects=24` (повторный запуск идемпотентен) |
| Миграция Фазы 2 | `alembic upgrade head` → `b7d1f4c2a9e3`; `backfill_material_links` 1-й прогон `{institute_by_number:2, subject:2, teacher:0}`, 2-й — все нули (идемпотентно) |
| Тесты scraper | **57 passed, 0 failed**: llm_schemas 11, profiler_nicknames + material_type_db + schema_parity + tree_indexes 18, adapters/dedup/normalize/no_ml/url 25, streaming_limit 3 |
| Тест backend `detect_teachers` | фамилия во всех падежах + прозвище «чеча/чечи/чече/чечу/чечей» → id 5; «чеченец», «чеченский язык», «лаба по матану» → `[]`; алиасы восстанавливаются после прогона |
| Тест backend `test_chunk_filters` | OK: типы (`ДЗ→homework`), лестница `full→without_type→without_institute→teacher_only→subject_only→global`, SQL-фрагменты, отсутствие ML-импортов |
| Тест backend `test_material_resolve` | OK: «Институт №8»→8, «матан»→предмет 1, «Чечиков А.Б.»→teacher 5, «Чечу»→5 (прозвище), неизвестное/несуществующие id → `None` |
| `/tree/*` живые прогоны | `/tree/institutes` (12, у И8 `materials_count=2`), `/tree/institutes/8/subjects` (10 предметов, у «Математического анализа» `m=2`), `/tree/subjects/1/teachers` → `[5,3]`, `/tree/teachers/5/card` → `aliases=["чеча"]`, `reviews=2`, `tabs=[lab:1, homework:1]`, `total=2`; `/tree/teachers/5/materials?type=homework` → `total=1`; несуществующие id → 404, неизвестный `type` → 400 |
| `PATCH /teachers/5` | `{"aliases":["Чеча"]}` → в БД `["чеча"]`, `updated_at` обновлён (версия кэша сменилась) |
| `/search/ai` без фильтров | `q=как сдать лабу чече` → `teachers=[5]` (по прозвищу), `context_fallback=none` |
| `/search/ai` с фильтрами | `?teacher_id=5&material_type=homework` → `applied_context` и `requested_context` содержат фильтры, `context_fallback=global` (чанков в БД нет); ключи Redis разные: `…:t5:mthomework:d…` и `…:tx:mtx:d…` |
| `EXPLAIN` составных индексов | `SET enable_seqscan=off` → `Index Only Scan using ix_materials_teacher_subject_type`, `…ix_materials_subject_teacher`, `…ix_materials_institute_subject`; Seq Scan нет |

| Офлайн E2E `python -m scraper selftest` | **OK**: 5 страниц, материал заведён в библиотеку, `teachers=2`, `teacher_reviews=3` |
| Entity resolution | «Чечиков А.Б.» + «Чечиков Александр Борисович» → одна запись (id=5), «Зверев Д.А.» → отдельная (id=3) |
| Досье через **DeepSeek** | `teaching_style=строгий теоретик`, `strictness_score=4.0`, 4 инструкции (SQL, нормальные формы, индексы/транзакции, аккуратное оформление) |
| DeepSeek sync-ветка (worker) | `python -c "from app.llm_client import chat_sync"` → «Москва» (без загрузки torch) |
| `/search/ai?q=как сдать лабу чечикову` | ответ сгенерирован по досье «Чечиков А.Б.» (кафедра 304, стиль + строгость 4.0/5, советы по SQL/индексам), `teachers=[{"id":5,"full_name":"Чечиков А.Б."}]`, статьи подтянулись |
| Кэш HF после `up -d` | модели загружены с диска, `du -sh` = 2.1G в обоих контейнерах |
| API | `/directory/*`, `/teachers`, `/teachers/{id}`, `/scraper/sources`, `PATCH`, `/sources/{id}/run`, `/scraper/runs`, `/scraper/moderation`, `/scraper/health`, **`/tree/*`** — работают; `openapi.json` содержит 5 путей `/tree/*` и 4 новых query-параметра `/search/ai` |
| Регресс | `/health` → `{"ok":true}`, `/search?q=demo` → `total=2`, `/materials/1` (200, FK-поля `null`), `PATCH /materials/4` (200), `/teachers` (`aliases` в ответе), frontend 5173 (200), scraper `:9100/health`, бот: SOCKS-ретраи → `Connection established` |


## 5. Известные ограничения и особенности

1. **Библиотека материалов почти пуста** (4 демо-материала, **0 чанков**). Поэтому `/search/ai`
   отвечает по досье преподавателей и статьям: реранкер и векторный поиск пропускаются при
   отсутствии чанков, а фильтры дерева честно отрабатывают лестницу фолбэка до `global`
   (заглушка возвращается только когда пусты чанки **и** досье **и** статьи).

2. **TLS `mai.ru`.** Цепочка подписана корневым сертификатом Минцифры, которого нет в контейнере.
   Для источников mai.ru стоит `config_json.verify_ssl: false`. Правильное решение — добавить
   корневой сертификат в образ и убрать флаг.
3. **JS-сайты.** Playwright/headless-браузер не используется (RAM). Контент, отрисованный
   только на клиенте, не собирается.
4. **Telegram-каналы** не парсятся (по условию задачи).
5. **Модуль ГДЗ/решателя** не реализован — заложен фундамент: досье + `ai_assistant_instructions`
   + явные фильтры контекста `/search/ai` (`institute_id/subject_id/teacher_id/material_type`).
6. **UI «Преподаватели»/«Дерево знаний»** отсутствует: всё доступно через API/Swagger (`/tree/*`);
   на фронтенде пока только добавлены типы `homework`/`coursework` в загрузку.
7. **Привязка к дереву у старых строк** появляется только после `backfill_material_links`
   или ручного `PATCH /materials/{id}` — текст и FK живут раздельно, если матч неоднозначный.

7. **Секреты.** `DEEPSEEK_API_KEY` хранится только в локальном `.env` (UTF-8, LF);
   в `.env.example` — пустой шаблон. Перед продом ключи и `SCRAPER_INGEST_TOKEN` сменить,
   задать `ADMIN_API_TOKEN`.
8. **Named volume** нельзя удалять (`docker compose down -v`) — иначе модели скачаются заново.

## 6. Следующие шаги

1. Добавить корневой сертификат Минцифры в образ `scraper` и включить проверку TLS.
2. UI дерева знаний на фронтенде: `/institutes` → предметы → преподаватели → вкладки
   (API `/tree/*` уже отдаёт готовые `tabs` только с непустыми категориями).
3. Наполнить базу реальными источниками (`mai.ru` кафедры, архивы методичек) и проверить
   качество ИИ-классификации на реальных PDF — в т.ч. категории `homework`/`coursework`.
4. Telegram-парсер каналов (Telethon/Pyrogram) — отдельный сервис по тем же принципам.
5. Модуль «ГДЗ/решатель» поверх досье и фильтров `/search/ai` (DeepSeek + досье + ветка дерева).
6. Пересмотреть набор индексов при росте библиотеки: при десятках тысяч материалов добавить
   `(teacher_id, created_at DESC)` и GIN на `teachers.aliases`, если появится SQL-поиск по алиасам.

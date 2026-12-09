# docs/05_CURRENT_STATE.md — фактическое состояние стенда

Дата снимка: **2026-12-10** (ветка `feature/scraper`, коммиты не делались).

## 1. Контейнеры

| Сервис | Статус | RAM (факт, `docker stats --no-stream`) |
|---|---|---|
| `db` | Up | 69 MiB |
| `redis` | Up | 11 MiB |
| `minio` | Up | 124 MiB |
| `backend` | Up (`/health` → `{"ok":true}`) | 993 MiB в покое, до ~1.9 GiB под нагрузкой |
| `worker` | Up | 2.63 GiB |
| `frontend` | Up (HTTP 200) | 111 MiB |
| `bot` | Up (переподключения SOCKS-прокси, восстанавливается) | 156 MiB |
| **`scraper`** | **Up**, `/health` → `{"ok":true,...}` | **55 MiB** (limit 512 MiB) |

Итого ~4.1 GiB из 7.6 GiB WSL-лимита (до ~5 GiB при активной работе backend).

**Кэш HuggingFace теперь в named volume `hf_cache`** (`mai_svalka_hf_cache`), общий для
`backend` и `worker`. Проверено: после `docker compose up -d backend worker scraper`
(пересоздание контейнеров) обе модели загрузились с диска за секунды, в логах нет
`Downloading`/`Fetching` (в `worker` только предупреждение HF про rate limit).
Перенос кэша: `docker cp | docker cp` через detached `cmd`, том наполнен **до** старта
контейнеров, 60 файлов / 20 симлинков / 2 157 383 234 байт — совпало с контейнером.

## 2. БД

* `alembic current` → **`3e56f369acad`** (scraper knowledge base);
* таблиц: 18 (8 старых + 10 новых);
* `material_files.file_hash` = `varchar(64)` (SHA-256);
* индексы подтверждены `EXPLAIN`: `Index Scan using ix_teachers_surname`,
  `Index Scan using ix_teachers_normalized_pattern` (Seq Scan отсутствует);
* демо-преподаватель: `teachers.id=5` «Чечиков А.Б.» (`surname='чечиков'`,
  `normalized_name='чечиков аб'`, кафедра 14/код 304, 2 отзыва, досье заполнено DeepSeek);
* старая запись «Чечеков» удалена вместе с отзывами, после `selftest` создана заново
  с корректными `review_hash`.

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
| Тесты scraper | **42 passed** (40 прежних + 2 новых: типы `дз`/`курсовая`, гарантия слова `json`) |
| Тест backend `detect_teachers` | все падежи («чечикову», «чечикова», «чечиковым», «Чечиков А.Б.») → id найден; «лаба по матану» → `[]`; тест не удаляет чужую запись |
| Офлайн E2E `python -m scraper selftest` | **OK**: 5 страниц, материал заведён в библиотеку, `teachers=2`, `teacher_reviews=3` |
| Entity resolution | «Чечиков А.Б.» + «Чечиков Александр Борисович» → одна запись (id=5), «Зверев Д.А.» → отдельная (id=3) |
| Досье через **DeepSeek** | `teaching_style=строгий теоретик`, `strictness_score=4.0`, 4 инструкции (SQL, нормальные формы, индексы/транзакции, аккуратное оформление) |
| DeepSeek sync-ветка (worker) | `python -c "from app.llm_client import chat_sync"` → «Москва» (без загрузки torch) |
| `/search/ai?q=как сдать лабу чечикову` | ответ сгенерирован по досье «Чечиков А.Б.» (кафедра 304, стиль + строгость 4.0/5, советы по SQL/индексам), `teachers=[{"id":5,"full_name":"Чечиков А.Б."}]`, статьи подтянулись |
| Кэш HF после `up -d` | модели загружены с диска, `du -sh` = 2.1G в обоих контейнерах |
| API | `/directory/*`, `/teachers`, `/teachers/{id}`, `/scraper/sources`, `PATCH`, `/sources/{id}/run`, `/scraper/runs`, `/scraper/moderation`, `/scraper/health` — работают |
| Регресс | `/health`, `/search?q=demo`, `/materials/1`, frontend 5173 (200), бот работает |

## 5. Известные ограничения и особенности

1. **Библиотека материалов почти пуста** (1 демо-материал, 0 чанков). Поэтому `/search/ai`
   отвечает по досье преподавателей и статьям: реранкер пропускается, если чанков нет
   (заглушка возвращается только когда пусты чанки **и** досье **и** статьи).
2. **TLS `mai.ru`.** Цепочка подписана корневым сертификатом Минцифры, которого нет в контейнере.
   Для источников mai.ru стоит `config_json.verify_ssl: false`. Правильное решение — добавить
   корневой сертификат в образ и убрать флаг.
3. **JS-сайты.** Playwright/headless-браузер не используется (RAM). Контент, отрисованный
   только на клиенте, не собирается.
4. **Telegram-каналы** не парсятся (по условию задачи).
5. **Модуль ГДЗ/решателя** не реализован — заложен фундамент (досье + `ai_assistant_instructions`).
6. **UI «Преподаватели»** отсутствует: проверка через Swagger/API.
7. **Секреты.** `DEEPSEEK_API_KEY` хранится только в локальном `.env` (UTF-8, LF);
   в `.env.example` — пустой шаблон. Перед продом ключи и `SCRAPER_INGEST_TOKEN` сменить,
   задать `ADMIN_API_TOKEN`.
8. **Named volume** нельзя удалять (`docker compose down -v`) — иначе модели скачаются заново.

## 6. Следующие шаги

1. Добавить корневой сертификат Минцифры в образ `scraper` и включить проверку TLS.
2. UI «Преподаватели» на фронтенде (`/teachers`, карточка с отзывами и советами).
3. Наполнить базу реальными источниками (`mai.ru` кафедры, архивы методичек) и проверить
   качество ИИ-классификации на реальных PDF (не только stub) — в т.ч. новые типы `дз`/`курсовая`.
4. Telegram-парсер каналов (Telethon/Pyrogram) — отдельный сервис по тем же принципам.
5. Модуль «ГДЗ/решатель» поверх досье преподавателей (DeepSeek + досье в промпте).

# docs/05_CURRENT_STATE.md — фактическое состояние стенда

Дата снимка: **2026-12-10** (ветка `feature/scraper`, коммиты не делались).

## 1. Контейнеры

| Сервис | Статус | RAM (факт, `docker stats --no-stream`) |
|---|---|---|
| `db` | Up | 69 MiB |
| `redis` | Up | 12 MiB |
| `minio` | Up | 128 MiB |
| `backend` | Up (`/health` → `{"ok":true}`) | 520 MiB сразу после старта, до ~1.9 GiB под нагрузкой |
| `worker` | Up | 2.44 GiB |
| `frontend` | Up (HTTP 200) | 118 MiB |
| `bot` | Up (переподключения SOCKS-прокси, восстанавливается) | 155 MiB |
| **`scraper`** | **Up**, `/health` → `{"ok":true,"db":true,"sources_active":2,"queue_pending":0,"teachers":2}` | **50.4 MiB** (limit 512 MiB) |

Итого ~3.5 GiB из 7.6 GiB WSL-лимита (до ~5 GiB при активной работе backend).
`docker compose restart backend` **не теряет** кэш HuggingFace — проверено: после рестарта
модели грузятся с диска мгновенно (в логах нет скачивания).

## 2. БД

* `alembic current` → **`3e56f369acad`** (scraper knowledge base);
* таблиц: 18 (8 старых + 10 новых);
* `material_files.file_hash` = `varchar(64)` (SHA-256);
* индексы подтверждены `EXPLAIN`: `Index Scan using ix_teachers_surname`,
  `Index Scan using ix_teachers_normalized_pattern` (Seq Scan отсутствует).

## 3. Что уже протестировано (факты)

| Проверка | Результат |
|---|---|
| Миграция + сид МАИ | `institutes=12, departments=69, subjects=24` (повторный запуск идемпотентен) |
| Тесты scraper | `37 passed` (unit) + `3 passed` (streaming/лимиты) = **40** |
| Тест backend `detect_teachers` | все падежи («чечекову», «чечекова», «чечековым», «Чечеков А.Б.») → id найден; «лаба по матану» → `[]` |
| Офлайн E2E `python -m scraper selftest` | **OK**: 5 страниц, материал заведён в библиотеку, `teachers=2`, `teacher_reviews=3` |
| Entity resolution | «Чечеков А.Б.» + «Чечеков Александр Борисович» → **одна** запись (id=2), «Зверев Д.А.» → отдельная (id=3) |
| Дедуп отзывов | повторный прогон не создаёт дублей (`review_hash` unique) |
| Досье через реальный GigaChat | `teaching_style=строгий теоретик`, `strictness_score=4.0`, `ai_assistant_instructions` = 3 пункта (специфичны для препода: SQL, нормальные формы) |
| Реальный обход `mai.ru` (`--max-pages 3`) | run #19: `pages=3, changed=3`, сохранено 3 статьи (`knowledge_articles`), status=ok |
| Инкрементальность | run #20 по тем же URL: `changed=0, skipped=2` (контент не менялся → LLM не вызывается) |
| `/search/ai?q=как сдать лабу чечекову` | ответ + `teachers:[{"id":2,"full_name":"Чечеков А.Б."}]` |
| `/search/ai?q=как закрыть долги по пересдаче` | `knowledge_articles:[{"id":1,"title":"Правила пересдач и закрытие долгов"}]` |
| API | `/directory/*`, `/teachers`, `/teachers/{id}`, `/scraper/sources`, `PATCH`, `/sources/{id}/run`, `/scraper/runs`, `/scraper/moderation`, `/scraper/health` — работают |
| Регресс | `/health`, `/search?q=demo` (1), `/materials/1`, frontend 5173 (200), бот работает |

## 4. Известные ограничения и особенности

1. **Кэш HuggingFace.** При `docker compose up -d` после правки `.env` контейнер `backend`
   был пересоздан и модели скачались заново (~2 ГБ). Кэш восстановлен, но named volume
   `hf_cache` пока **не включён** (отложено по согласованию). Процедура — `docs/01_ARCHITECTURE.md` §4.
2. **TLS `mai.ru`.** Цепочка подписана корневым сертификатом Минцифры, которого нет в контейнере.
   Для источников mai.ru стоит `config_json.verify_ssl: false`. Правильное решение на будущее —
   добавить корневой сертификат в образ и убрать флаг.
3. **JS-сайты.** Playwright/headless-браузер не используется (RAM). Контент, отрисованный только
   на клиенте, не собирается.
4. **Telegram-каналы** не парсятся (по условию задачи).
5. **Модуль ГДЗ/решателя** не реализован — заложен фундамент (досье + `ai_assistant_instructions`).
6. **UI «Преподаватели»** отсутствует: проверка через Swagger/API.
7. Библиотека материалов на стенде почти пуста (1 демо-материал, 0 чанков), поэтому полный
   RAG-ответ с досье в промпте проверен частично (ветка «нет чанков» + подстановка статей).
8. Локальный `.env`: добавлен `SCRAPER_INGEST_TOKEN=dev-ingest-token` (значение по умолчанию
   совпадает с backend). В проде токен нужно сменить и задать `ADMIN_API_TOKEN`.

## 5. Следующие шаги

1. Включить `hf_cache` named volume по безопасной процедуре (бэкап → пересоздание → восстановление).
2. Добавить корневой сертификат Минцифры в образ `scraper` и включить проверку TLS.
3. UI «Преподаватели» на фронтенде (`/teachers`, карточка с отзывами и советами).
4. Наполнить базу реальными источниками (`mai.ru` кафедры, архивы методичек) и проверить качество
   ИИ-классификации на реальных PDF (не только stub).
5. Telegram-парсер каналов (Telethon/Pyrogram) — отдельный сервис по тем же принципам.
6. Модуль «ГДЗ/решатель» поверх досье преподавателей.

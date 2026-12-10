# docs/05_CURRENT_STATE.md — фактическое состояние стенда

Дата снимка: **2026-12-10** (ветка `feature/scraper`, коммиты не делались).
Применены: миграция **`b7d1f4c2a9e3`** (дерево знаний + прозвища), **Фаза 2.5** (боевой сбор знаний МАИ),
**Фаза 2.6** — кафедра 313, реальные PDF-материалы МАИ, масштабирование mai-sten, `reprofile`,
**Фаза 3** — автосбор из Telegram (Telethon + полуавтоматическая модерация в боте) и
**Фаза 4.0** — доводка бэкенда/БД (форматы воркера, статусы, каталог, скачивание, кэш);
последняя миграция **`d9a4c1b7e2f5`** (`alembic current` → `d9a4c1b7e2f5 (head)`).

## 0.0 LLM-фолбэк DeepSeek ↔ GigaChat (2026-12-10)

Цепочка провайдеров: `LLM_PROVIDER` → `LLM_FALLBACK_PROVIDER` (дефолт `deepseek` → `gigachat`).
Автоматический переход на резерв при `401/402/403/429/5xx`, таймауте, сетевой ошибке и при
отсутствии ключа у основного провайдера; circuit-breaker (`LLM_COOLDOWN_SECONDS=300`) пропускает
провайдера после «жёсткой» ошибки. GigaChat вызывается **строго по одному запросу**:
`asyncio.Semaphore(1)` (на каждый event loop) в backend и `threading.Lock` в scraper.
Контейнеры `backend`, `worker`, `scraper` перезапущены (`restart`), образы не пересобирались,
`hf_cache` не трогался, `.env` не изменялся (только `.env.example`).

| Проверка | Результат |
|---|---|
| `python -m tests.test_llm_fallback` (backend) | **ИТОГ: OK (18 тестов)** — фолбэк, breaker, `contextvars`, `Semaphore(1)`/`Lock`, кэш SDK, host-фолбэк |
| `python -m pytest tests/test_llm_fallback.py -q` (scraper) | **17 passed** |
| `python -m pytest tests -q` (scraper, полный прогон) | **189 passed in 13.72s** (было 171) |
| `python -m tests.test_api_smoke` (backend) | **РЕЗУЛЬТАТ: OK** |
| `python -m scraper selftest` (scraper) | **РЕЗУЛЬТАТ: OK** (stub-режим, токены не тратятся) |
| Живой мини-запрос GigaChat (~20 токенов) | **OK**: ответ `OK`, host `https://api.giga.chat/v1`, модель `GigaChat-2`, scope `GIGACHAT_API_PERS` |
| `/health/ready` | `checks` = `db/redis/minio: ok` + новый блок `llm` (`primary`/`fallback`: `provider`, `configured`, `cooldown`) |
| `http://localhost:9100/health` | добавился блок `llm` (те же поля), счётчики планировщика не изменились |
| `/search/ai` | новое поле `llm_provider` — кто реально ответил в этом запросе (`deepseek`/`gigachat`/`null`) |
| RAM (`docker stats --no-stream`) | `scraper` **50.59 MiB / 512 MiB**, backend 504 MiB, worker 2.152 GiB |

**Известное ограничение (host GigaChat).** С текущими `GIGACHAT_CREDENTIALS` официальный
`https://gigachat.devices.sberbank.ru/api/v1` отвечает **403** (проверено и для `GIGACHAT_API_PERS`,
и для `B2B`/`CORP`; OAuth на `ngw.devices.sberbank.ru` при этом отвечает 200). Рабочий endpoint для
этих credentials — `https://api.giga.chat/v1`. Поэтому в коде есть **фолбэк host**:
`GIGACHAT_BASE_URL` (официальный) → `GIGACHAT_FALLBACK_BASE_URL` (по умолчанию `api.giga.chat`).
Переключение происходит только при `401/403`, рабочий host запоминается на процесс («липкий»),
поэтому лишних запросов нет. Когда официальный API станет доступен для ключа — он будет
использован первым, `GIGACHAT_FALLBACK_BASE_URL` можно опустить в `""`.


## 0.2 Фаза 4.1 — фронтенд: дизайн-система «MAI Aerospace UI» (2026-12-10)

Backend/БД/`.env`/`worker`/`scraper`/`docker-compose.yml` не изменялись. Контейнеры не
пересоздавались; `frontend` — dev-сервер Vite 5.4.21. Добавлен `lucide-react@^1.89.0`
(установка внутри контейнера падала на `EACCES`/`rename` Windows bind-mount, пакет поставлен
npm хоста в тот же `frontend/node_modules`).

| Проверка | Результат |
|---|---|
| `docker compose exec frontend npm run build` (`tsc && vite build`) | **EXIT 0**, `2244 modules transformed`, `✓ built in 19.32s`; `dist/index.html 1.22 kB`, CSS 29.33 kB, JS 234.64 kB |
| `tsc --noEmit` | 0 ошибок |
| `GET /`, `/library`, `/forum`, `/upload`, `/unknown-route` | **200** (SPA-fallback) |
| `GET /api/materials?page_size=5`, `/api/tree/institutes`, `/api/directory/institutes`, `/api/directory/subjects?limit=5`, `/api/threads` | **200** |
| `docker compose logs frontend --tail 40` | чисто, без ошибок HMR/TS |

Что закрыто из аудита Фазы 4.0:
1. **«Кнопки не нажимаются»**: мёртвый `Link to="/"` («Библиотека») заменён отдельным `/library`;
   битый `href="#search"` заменён прокруткой + фокусом инпута; после загрузки материала — переход
   на `/m/{id}` с toast (раньше материал «исчезал» на главной); добавлен `path="*"` → 404-экран.
2. **Белый экран** от `m.files.map` на `{detail: "Not Found"}` — `api.ts` проверяет `res.ok`,
   страница материала показывает аккуратную ошибку.
3. **Мигание**: `ThreadPage` не вызывает `setLoading(true)` при отправке ответа; `ForumPage`
   гасит список через `opacity-60` + `AbortController`; «Ничего не найдено» появляется только
   при `!loading && searched`.
4. **Лживый «0 ответов»** и дубли категорий — убраны, `FORUM_CATEGORIES` в `lib/labels.ts`.
5. **`position: sticky` шапки** починен (`overflow-x: clip` вместо `hidden`), favicon 404 закрыт
   inline SVG, PNG-hero (2.17 МБ) больше не вызывает скачка вёрстки.
6. **Стили**: удалены все 15 `!important`-правил; единые токены Tailwind + `.tech-*` классы.
7. **Устойчивость**: `ErrorBoundary`, toast-уведомления, скелетоны, отмена запросов.

Ограничения API, из-за которых UI сделан иначе, чем хотелось бы (правки бэкенда вне Фазы 4.1):
* `GET /search/ai` → `sources` — **только названия документов**, без `id`, поэтому плашки
  «Источники» не кликабельны (ссылка на `/m/:id` появится, когда API начнёт отдавать id);
* `teachers` в ответе ИИ — `{id, full_name, aliases}`, **кафедры нет** → чипсы без кафедры;
* `/directory/subjects` не фильтруется по институту (только `department_code`) → селект предметов
  глобальный;
* `GET /search` не принимает `institute_id/subject_id` → каталог и виджет работают через
  `GET /materials` (у него есть ID-фильтры и `total`), `searchMaterials()` сохранён в `api.ts`;
* `GET /search` отдаёт nullable `materials.discipline` в обязательное поле `discipline: str`
  (`schemas.py`) — потенциальный 500 на материале без дисциплины; фронт показывает toast, но
  исправление нужно в бэкенде.

Следующее по фронтенду: страницы `/teachers` и дерева знаний (`/tree/institutes` →
`/tree/institutes/{id}/subjects` → `/tree/subjects/{id}/teachers` → `/tree/teachers/{id}/card`),
кликабельные источники ИИ (после добавления `id` в `sources`).

## 0. Фаза 4.0 — доводка бэкенда и БД (2026-12-10)

Миграция **`d9a4c1b7e2f5`**: `materials.error_message`, CHECK `ck_materials_status`,
`ix_materials_status`, `ix_reviews_teacher_date`. Контейнеры `backend`/`worker` перезапущены
(`docker compose restart`), образы **не пересобирались**, том `hf_cache` не трогали, `.env` не изменялся.

| Проверка | Результат |
|---|---|
| `python -m tests.test_extractors` | **OK** (docx / plain / sanitizer / split / download_header / pdf) |
| `python -m tests.test_api_smoke` | **OK** — `/search?page=-1` → **422** (было 500), `GET /materials`, кириллический `Content-Disposition`, `/health/ready` |
| `test_chunk_filters` / `test_teacher_detect` / `test_moderation_view` / `test_material_resolve` | **OK** |
| `alembic current` / `heads` | `d9a4c1b7e2f5 (head)` / `d9a4c1b7e2f5 (head)` |
| `#6` (`.doc`) | `ready` + `error_message` «формат .doc не индексируется», **0 чанков**, файл скачивается |
| `#7` (`.docx`) | `ready`, **101 чанк** — stdlib-парсер (`python-docx` не нужен, образ не пересобирали) |
| `#12` (PDF, 209 стр., 111 NUL-байт) | `ready`, **834 чанка** — санитайзер вычистил NUL, падений нет |

Что исправлено:
1. **500 на `/search`** при `page<1` / `page_size<0` — добавлены `ge=1`/`le=100`.
2. Появился **`GET /materials`** (каталог: фильтры + `total/page/page_size`) — основа ленты UI.
3. `PATCH /materials/{id}` и `POST /materials/{id}/reprocess` закрыты `X-Admin-Token`.
4. Воркер индексирует **DOCX/TXT/MD** (стандартная библиотека) и честно помечает `.doc`;
   `status`/`error_message` теперь видны в API и в БД.
5. **`acks_late` + `reject_on_worker_lost`**: рестарт воркера больше не «съедает» задачи
   (именно так в декабре пропали 8 PDF).
6. Причина 9 `failed`: **NUL-байты в PDF** (у №12 — 111 шт., старый процесс воркера падал
   на `INSERT ... to_tsvector`) + потеря задач при рестарте. Санитайзер вычищает NUL,
   `error_message` сохраняет причину любого будущего падения.
7. Кэш `/search/ai` инвалидируется при появлении новых `ready`-материалов
   (в ключе Redis — версия библиотеки `count(*) + max(updated_at)`).
8. Многоавторные подписи разбираются (`split_authors`), а матч по одной фамилии теперь
   проверяется на инициалы («Одинцова Г.А.» больше не привязывается к «Одинцова Е.И.»).
   **Авторов физических пособий нет в `teachers`** (на кафедре 801 было 2 преподавателя),
   поэтому `python -m app.seeds.backfill_material_authors` (dry-run) показывает
   5 материалов и **0 кандидатов**, `--apply` → `linked=0, skipped=5`.
   Завести авторов можно только осознанно: `--apply --create-missing` (по умолчанию выключено).


## 0.1 Фаза 3 — что сделано и чем проверено

| Проверка | Результат |
|---|---|
| `python -m pytest tests -q` (scraper) | **171 passed** (было 86; +85 тестов Фазы 3, все офлайн — `TG_API_ID` не нужен) |
| `python -m tests.test_moderation_view` (backend) | **OK** (8 проверок: callback ≤64 байт, клавиатуры, карточка, `manual_override`, битый payload) |
| `python -m tests.test_chunk_filters` | **OK** (4 проверки, в т.ч. «нет ML-импортов») |
| `python -m tests.test_material_resolve` | **OK** (резолв по ФИО и прозвищу, временный преподаватель удалён) |
| `python -m tests.test_teacher_detect` | **OK** (падежи, прозвища, однофамильцы) |
| `python -m scraper tg probe` (без ключей) | `ready: false`, 5 понятных `problems`, «Режим ожидания», **exit 0** (не падает) |
| `tg_collector` в wait-mode | лог «Telegram-сборщик ждёт настройки: …», **50.9 MiB / 384 MiB** |
| `/openapi.json` | добавлены `/scraper/moderation/{item_id}/resolve` и `/scraper/moderation/{item_id}/notified`; `/scraper/moderation` принимает `source_type` и `notified` |
| Детерминированность PDF-альбомов | два прогона с паузой 1.1 с → **одинаковый sha256** (ключ к кросс-чатовому дедупу) |
| `docker stats --no-stream` | `scraper` **50 MiB** / 512 MiB, `bot` 157 MiB, `tg_collector` 51 MiB / 384 MiB, `worker` не пересоздавался |

**Порядок обновления контейнеров (Фаза 3).** `alembic upgrade head` →
`docker compose restart backend` → `docker compose build scraper` →
`docker compose up -d scraper bot` (подключение тома `tg_staging`).
`worker` и том `hf_cache` **не** пересоздавались, `docker compose down` не выполнялся.

## 1. Контейнеры (`docker stats --no-stream`)

| Сервис | Статус | RAM (факт, после Фазы 4.0) |
|---|---|---|
| `db` | Up | 123 MiB |
| `redis` | Up | 24 MiB |
| `minio` | Up | 166 MiB |
| `backend` | Up (`/health` + `/health/ready` → все зависимости `ok`), перезапущен `restart` | 767 MiB |
| `worker` | Up, **не пересоздавался** (только `restart`) | 2.45 GiB |
| `frontend` | Up (HTTP 200) | 101 MiB |
| `bot` | Up | 159 MiB |
| **`scraper`** | **Up** (планировщик + до-ингест из staging) | **69 MiB** (limit 512 MiB) |
| `tg_collector` | **остановлен** (`profiles: ["tg"]`); в wait-mode | ~51 MiB (limit 384 MiB) |

Кэш HuggingFace — во внешнем томе `mai_svalka_hf_cache`
(`hf_cache: external: true` в compose, `docker compose down -v` запрещён).
Новый том `tg_staging` (общий для `tg_collector`, `scraper`, `bot`) — обычный, не `external`.

## 2. БД (фактические данные)

| Таблица | Строк | Комментарий |
|---|---|---|
| `teachers` | **286** | было 191; +95 (mai-sten 01…12 + `languages` + `abc.html`, staff-316/317, кафедра 507) |
| `teacher_reviews` | **268** | было 45; mai-sten + studzona |
| `knowledge_articles` | **16** | mai.ru/press + mai-sten информбюро + кафедры |
| `crawled_pages` | 100+ | инкрементальный обход (`content_hash`) |
| `crawl_runs` | 25 | прогоны Фаз 2.5–2.6 (`status=ok`) |
| `web_sources` | **11** | см. §3 |
| `materials` | **12** | 6 `ready` (#5, #6, #7, #8, #12, #15), 6 `failed` (#9, #10, #11, #13, #14, #16) — добиваются `app.seeds.reprocess_failed` |
| `material_files` | 12 | 10 PDF + 1 DOC + 1 DOCX |
| `document_chunks` | **2 935** | #5 — 526, #8 — 802, #15 — 672, #7 (DOCX) — 101, **#12 (PDF с NUL) — 834**; управляющих символов в чанках — 0 |
| `scraped_items_queue` | 20 | 12 `approved` (все загружены), 8 `rejected` ИИ |
| `institutes` / `departments` / `subjects` | 12 / **70** / 24 | добавлена кафедра **313** («Кафедра 313», институт №3) |

Распределение преподавателей по кафедрам: 307 — 40, 304 — 37, 315 — 30, **313 — 28** (привязаны
`backfill_department_313`), 317 — 28, 301 — 27, 507 — 23, 305 — 23, 316 — 18, 309 — 4, 801 — 2,
**без кафедры — 12** (3 из studzona + 9 карточек mai-sten без строки «Кафедра»).

Привязка материалов к дереву: 10 из 12 имеют `institute_id = 8` (физика) и `subject_id = 5`;
2 материала (`Другое`) остались без института. `teacher_id` **всё ещё NULL у всех 12**, но причина
установлена и устранена в коде: (а) строка «Петербург А.И., Тычинский Ю.Д.» раньше матчилась целиком
(теперь `split_authors` + матч по каждому автору), (б) самих авторов физических пособий **нет**
в справочнике `teachers` — на кафедре 801 «Физика» было 2 преподавателя.
Массовая привязка — `python -m app.seeds.backfill_material_authors --apply` (без создания записей),
с созданием авторов — `--apply --create-missing` (по умолчанию выключено).

## 3. Боевые источники (`scraper/seed/sources.yaml`)

| id | Источник | Адаптер | `max_pages` | Интервал |
|---|---|---|---|---|
| 1 | МАИ — официальный сайт | `mai_official` | 12 | 168 ч |
| 2 | МАИ — студенческие материалы (edu_archive) | `universal` | 10 | 168 ч |
| 32 | МАИ СтЭн — отзывы (01…12 + `languages`) | `teacher_reviews` | 25 | 168 ч |
| 54 | МАИ СтЭн — алфавитный список (`/prepods/abc.html`) | `teacher_reviews` | 25 | 336 ч |
| 33 | МАИ СтЭн — информбюро (словарь и гайды) | `universal` | 10 | 168 ч |
| 34 | МАИ — кафедры института №3 (301/304/305/307/313/315/**316/317**) | `mai_official` | 12 | 168 ч |
| 57 | МАИ — институт №5: кафедра **507** | `mai_official` | 8 | 168 ч |
| 35 | МАИ — кафедра 305: учебные материалы | `universal` | 6 | 168 ч |
| 59 | МАИ — институт №3: файлы кафедр (`307-library`) — **выключен** | `universal` | 4 | 336 ч |
| 60 | МАИ — учебные пособия кафедр (`publications` → PDF) | `universal` | 20 | 336 ч |
| 36 | Studzona — отзывы о преподавателях МАИ | `teacher_reviews` | 10 | 168 ч |

Ограничения вежливости: `SCRAPER_DELAY_MIN/MAX = 1.5/3.0` с, `SCRAPER_MAX_INGEST_PER_RUN=5`,
ручные прогоны — `--max-pages 8…25`. `robots.txt` проверяется (`RobotsCache`) и для страниц,
и **для файлов**; целевые пути mai-sten.online и studzona.com разрешены.

**Источник 59 выключен осознанно**: все 7 файлов кафедры 307 (`gost_7.32-2017.pdf`, `pract.doc`,
`dp.zip`, `metod.zip`, `chiptest.zip`, `fanuc.pdf`, `UGO01.pdf`) лежат на `files.mai.ru`, а его
`robots.txt` = `User-agent: * / Disallow: /`. Включать только с письменным разрешением МАИ:
`is_active: true` + `config_json.robots_ignore_paths: ["/site/unit/control/"]`.

**Источник 60** — реальные PDF: список «Учебные пособия кафедры NNN» → карточки изданий →
файлы `https://mai.ru/upload/iblock/…pdf` (robots `mai.ru` это разрешает). `follow_link_regex`
не даёт краулеру уйти в навигацию сайта.
## 4. Что протестировано (факты)

| Проверка | Результат |
|---|---|
| `python -m pytest tests -q` (scraper, полный прогон) | **171 passed in 7.13s** (включая `test_schema_parity` после миграции `d9a4c1b7e2f5`) |
| `python -m tests.test_material_resolve` (backend) | **OK**, автономен: создаёт временного преподавателя с прозвищем, проверяет резолв по ФИО/прозвищу, удаляет в `finally` |
| `python -m tests.test_teacher_detect` (backend) | **OK**: падежи, нижний регистр, прозвища; однофамилец «Чечиков Ю.Б.» из кафедры 304 находится рядом и не мешает |
| Прогон 43 (mai-sten, 13 списков, `--max-pages 25`) | `status=ok`, 25 страниц, **+12 преподавателей** (191→203), **+36 отзывов** (45→81) |
| Прогон 44 (`/prepods/abc.html`, `--max-pages 25`) | `status=ok`, 24 страницы, отзывы добраны до **268** |
| Прогон 45 (кафедры института №3, 8 seed-URL) | `status=ok`, 8 страниц, +`staff-316`/`staff-317` (28 преподавателей обработано) |
| Прогон 46 (кафедра 507, `--max-pages 8`) | `status=ok`, 1 страница, **22 преподавателя** |
| Прогон 33 (информбюро) | `status=ok`, 10 страниц, **9 статей** (9 126–39 832 символов) |
| Прогон 34 (кафедры института №3, 6 страниц) | `status=ok`, **143 преподавателя** (34+23+28+28+30) + **40** с карточной вёрстки `307-staff` |
| Прогон 35 (кафедра 305) | `status=ok`, 1 страница → статья 10 577 символов (после фикса `keep_trailing_slash`) |
| Прогон 36 (studzona) | `status=ok`, 10 страниц, 3 преподавателя / 3 отзыва |
| Склейка ФИО между сайтами | «Афонин Александр Анатольевич» (mai-sten, 3 отзыва) + кафедра 305 (`institutes.mai.ru`) → одна запись: степень «Кандидат технических наук», `official_url` `ppc.php` |
| Досье DeepSeek | 7 из 7 преподавателей с отзывами; прозвища «арчи» (Артамонов), «светлый джедай» (Афонин) |
| Прогон 41/42 (публикации mai.ru, `--max-pages 20`) | `status=ok`, 17 страниц, **20 элементов в очереди** (12 `approved`, 8 `rejected`), 12 реальных файлов скачано и загружено в библиотеку |
| Реальные PDF в `materials` | «Тенденции и принципы проектирования сложных систем» (3.37 МБ), «Практический курс физики» (механика, оптика, квантовая, молекулярная), «Лабораторные работы по физике ч.1/ч.2», «Типовой лабораторный журнал» — все с `mai.ru/upload/iblock/…` |
| `worker` → `document_chunks` | материал №5 — **526 чанков** `ready`; материалы №8 и №15 пишутся пачками по 16 (видно в БД: 48 → рост) |
| `/search/ai?q=…паттерны проектирования` | ответ построен по чанкам реального PDF (`sources = ["Тенденции и принципы проектирования сложных систем"]`, rerank `0.92/0.91/0.87`) |
| `/search/ai?q=…лабораторные работы по физике, часть 1` | ответ по чанкам PDF «Лабораторные работы по физике, ч. 1…» (`sources` = этот документ, rerank `0.95/0.95/0.95`) |
| `reprofile --limit 25 --min-reviews 1` | **38** досье с `profile_updated_at` = все преподаватели с отзывами (30 из них имеют ≥3 отзыва), провайдер DeepSeek |
| `/tree/institutes` | 12 институтов; институт №3 → `departments_count=12`, **`teachers_count=236`**; институт №5 → `teachers_count=24` |
| `/tree/teachers/26/card` | полное досье: кафедра 305, институт 3, `aliases=["светлый джедай"]`, `strictness_score=4.0`, 4 пункта `ai_assistant_instructions`, 3 отзыва |
| `/search/ai?q=что спрашивает афонин на экзамене` | преподаватель найден (`id=26`), ответ построен по досье + статье «Кафедра 305. Учебно-методические материалы» |
| `decode_html` | `windows-1251` (mai-sten) читается верно и при charset в заголовке, и только в `<meta>` |
| RAM `scraper` | 59 MiB при обходе (лимит 512 MiB) |

## 5. Известные ограничения и особенности

1. **`professorrating.org` недоступен**: `/ru/university/137` → **403** для UA проекта, `curl` и Chrome;
   200 отдаётся только при подмене UA на Googlebot. UA не подделываем (этика + контракт краулера).
   Разметка снята и записана в комментарии `scraper/seed/sources.yaml` — источник можно включить,
   если появится разрешение или рабочий способ доступа.
2. **Кафедра 313 добавлена** (`departments = 70`): полное название МАИ не публикует, в справочнике
   стоит «Кафедра 313»; 28 преподавателей привязаны идемпотентным
   `python -m app.seeds.backfill_department_313` (по `normalized_name`, только при `department_id IS NULL`).
3. **TLS `mai.ru` / `institutes.mai.ru`**: цепочка подписана корневым сертификатом Минцифры, которого нет
   в контейнере → у этих источников `config_json.verify_ssl: false`. Дополнительно `ingest_approved`
   качает файл доверенного домена отдельным клиентом `verify=False` (иначе загрузка «чужих» элементов
   падала с `CERTIFICATE_VERIFY_FAILED`). Правильное решение — добавить корневой сертификат в образ.
4. **Завершающий слэш значим**: `institutes.mai.ru/control/staff-304` (без `/`) отдаёт страницу института.
   Для таких источников включён `config_json.keep_trailing_slash: true`.
5. **JS-сайты** не собираются (Playwright не используется — RAM). Контент, отрисованный на клиенте, теряется.
6. **`files.mai.ru` закрыт robots** (`User-agent: * / Disallow: /`) — 7 методичек кафедры 307
   (`307-library`) не скачиваются; источник 59 держим `is_active: false`. Реальные PDF берём с
   `mai.ru/upload/iblock/…` (robots разрешает).
7. **Воркер и форматы (Фаза 4.0)**: индексируются PDF (с OCR-фолбэком на первые 5 страниц),
   DOCX/TXT/MD (стандартная библиотека, `python-docx` не требуется); `.doc` (Word 97-2003)
   не индексируется — материал получает `ready` + `error_message` и остаётся доступен для
   скачивания. `.zip`/картинки — `ready` + пометка «формат не индексируется».
8. **Скорость эмбеддингов**: поштучный `get_embedding` давал ~14 с/чанк (реальный PDF = часы) →
   перешли на батчи по 16 (`get_embeddings`): ~0.7–1 с/чанк. Полная индексация 10 PDF кафедры 801
   занимает десятки минут, поэтому прогоны делаем порциями и следим за `docker stats`.
9. **Длинная транзакция воркера устранена**: раньше `UPDATE materials` держался всё время эмбеддингов
   (`idle in transaction`) и блокировал `backfill_material_links`; теперь метаданные коммитятся сразу,
   чанки пишутся пачками по 16 (прогресс виден в БД, лок не держится).
10. **`teacher_id` у материалов**: разбор многоавторных подписей исправлен (`split_authors`,
    `AUTO_LINK_FIRST_AUTHOR=true` — привязывается первый найденный автор), но у физических PDF
    авторов нет в `teachers`. Решение: `python -m app.seeds.backfill_material_authors` (dry-run),
    затем `--apply` (только существующие) или `--apply --create-missing` (завести авторов
    в кафедре предмета; по умолчанию выключено, чтобы не засорять справочник).
11. **Даты отзывов с mai-sten — только год** («Опубликовано: 2020 г.») → нормализуется в 1 января.
12. **Досье обновляет планировщик** (`SCRAPER_PROFILE_BATCH=2` за тик) при изменении `reviews_hash`
   и `reviews_count >= SCRAPER_MIN_REVIEWS=3`; вручную — `python -m scraper profile --teacher {id}`.
13. **Кэш справочника материалов** (`materials_service._CACHE`) живёт 60 с — свежесозданные преподаватели
   видны резолву после истечения TTL (в тесте кэш сбрасывается явно).
14. **Секреты**: `DEEPSEEK_API_KEY` только в локальном `.env`; перед продом сменить ключи и
    `SCRAPER_INGEST_TOKEN`, задать `ADMIN_API_TOKEN`.

## 6. Следующие шаги

1. Догрузить остальные методички кафедр (в источнике 60 пока пять seed-страниц публикаций).
   Оставшиеся `failed` PDF доиндексируются одной командой:
   `docker compose exec backend python -m app.seeds.reprocess_failed` (по одному, с `--limit N`).
2. `teacher_id` у материалов: прогнать `backfill_material_authors` (dry-run → `--apply`) и решить,
   заводить ли авторов физических пособий (`--create-missing`).
3. `.doc` (Word 97-2003): при необходимости — конвертер в образ (сейчас честная пометка вместо чанков).
4. Корневой сертификат Минцифры в образы `scraper`/`backend` → убрать `verify_ssl: false`
   и `verify=False` в `ingest_approved`.
5. Письменное разрешение МАИ на `files.mai.ru` → включить источник 59 (`robots_ignore_paths`).
6. UI дерева знаний и досье на фронтенде (`/tree/*` уже отдаёт готовые данные): в Фазе 4.1
   сделаны библиотека-каталог и ИИ-виджет; остались страницы `/teachers` и
   «институт → предмет → преподаватель → материалы».
7. ГИБРИД: при росте библиотеки — GIN на `teachers.aliases`, индексы `(teacher_id, created_at DESC)`,
   пересмотр размера чанков (600 символов даёт 500–900 чанков на пособие).
8. **GigaChat**: официальный host `gigachat.devices.sberbank.ru/api/v1` для текущих
   `GIGACHAT_CREDENTIALS` отвечает 403 → работает host-фолбэк на `api.giga.chat/v1`.
   Когда доступ к официальному API откроют (или появится сертификат Минцифры), проверить
   `docker compose exec backend python -m tests.test_llm_fallback` и убрать
   `GIGACHAT_FALLBACK_BASE_URL`; при переходе на платный тариф — поднять `GIGACHAT_MODEL`
   до `GigaChat-2-Pro`/`GigaChat-2-Max`.

### Фаза 3 — что осталось включить руками

1. **Ключи Telegram**: заполнить в локальном `.env` `TG_API_ID`, `TG_API_HASH`,
   `TG_SESSION_STRING` (`docker compose exec scraper python -m scraper tg login`) и
   `TG_ADMIN_CHAT_ID`; затем `TG_COLLECTOR_ENABLED=true` и
   `docker compose --profile tg up -d tg_collector`. До этого сервис в wait-mode
   (~51 МБ) и ничего не делает — это ожидаемое поведение, а не ошибка.
   При блокировке Telegram — раскомментировать `TG_PROXY=socks5://host.docker.internal:10808`
   (тот же прокси, что у `bot`).
2. **Источники**: `python -m scraper seed --file seed/telegram_sources.yaml`
   (шаблон `is_active: false`), затем включить нужные каналы и `python -m scraper tg probe`
   для проверки резолва.
3. **Живая проверка антибана** возможна только с реальной сессией: смотреть
   `docker compose logs tg_collector` на `FloodWait` и `telegram_messages.reason`.
4. **Приватные чаты** (`t.me/+hash`) осознанно не поддерживаются: сборщик не вступает
   по инвайтам (политика read-only). Для закрытых чатов нужен аккаунт, который уже
   состоит в них, и numeric `chat_id` в `chat_ref`.
5. **OCR/чанки Telegram-материалов**: `.doc/.docx/.zip` попадают в библиотеку
   (`material_files`), но чанков не дают — нужен DOCX-парсер (см. п. 3 выше).
6. **Уведомление об авто-одобренных** намеренно не отправляется (анти-спам при бэкфилле);
   если нужен отчёт, добавлять отдельную команду бота, а не карточку на каждый файл.

# docs/04_SCRAPER_SPEC.md — спецификация подсистемы сбора знаний

## 1. Как добавить новый сайт за 10 секунд

### Вариант A. Через API (Swagger `/docs`)
```http
POST /scraper/sources
{
  "name": "Кафедра 806 — материалы",
  "base_url": "https://mai.ru/",
  "source_type": "edu_archive",
  "adapter_name": "universal",
  "crawl_interval_hours": 168,
  "max_pages": 20,
  "allowed_domains": ["mai.ru"],
  "config_json": {
    "seed_urls": ["https://mai.ru/education/"],
    "max_depth": 2,
    "save_articles": true,
    "max_files_per_page": 10
  },
  "is_active": true
}
```
`source_type`: `official_mai | department | teacher_reviews | edu_archive | wiki_guide`;
`adapter_name`: `universal | mai_official | teacher_reviews`.

Запуск: `POST /scraper/sources/{id}/run` (планировщик подхватит в течение тика) или сразу:
`docker compose exec scraper python -m scraper run --source {id} --max-pages 3 --force`.

### Вариант B. Декларативно (`scraper/seed/sources.yaml`)
```yaml
sources:
  - name: "Мой сайт"
    base_url: "https://site.ru/"
    source_type: teacher_reviews
    adapter_name: teacher_reviews
    crawl_interval_hours: 72
    max_pages: 20
    allowed_domains: ["site.ru"]
    is_active: true
    config_json: { }
```
```bash
docker compose exec scraper python -m scraper seed --file seed/sources.yaml
```
Сид идемпотентен: ключ — `name` (обновляет конфиг, не плодит дубли).

## 2. Выбор адаптера

| `adapter_name` | Когда использовать | Что извлекает |
|---|---|---|
| `universal` | любой сайт без JS-рендеринга | Markdown, ссылки, файлы, статьи |
| `mai_official` | `mai.ru`, страницы институтов/кафедр | кафедры, ФИО, степень, профиль, дисциплины |
| `teacher_reviews` | сайты/каталоги отзывов | имя, кафедра, предмет, текст, оценка, дата |

> JS-рендеринг (Playwright) **не используется**: тяжёлый headless-браузер несовместим с
> лимитом RAM. Если сайт отдаёт контент только через JS — данные не собираются (осознанно).

## 3. Формат `config_json`

### universal
| Ключ | Тип | По умолчанию | Смысл |
|---|---|---|---|
| `seed_urls` | list[str] | `[base_url]` | стартовые URL |
| `max_depth` | int | 2 | глубина обхода |
| `save_articles` | bool | true | сохранять текстовые страницы в `knowledge_articles` |
| `min_article_chars` | int | 700 | минимальная длина статьи |
| `max_files_per_page` | int | 20 | лимит файлов со страницы |

### mai_official (дополнительно)
| Ключ | Смысл |
|---|---|
| `teacher_link_pattern` | подстрока ссылки на профиль (например `/employees/`) |
| `department_code_regex` | regex кода кафедры, например `\((\d{3})\)` |
| `teacher_card_selector` | CSS карточек преподавателей (по умолчанию `tr`, `.employee`, `.person`, `li`) |

### teacher_reviews
| Ключ | Смысл |
|---|---|
| `list_urls` | список URL, `{n}` — номер страницы |
| `page_limit` | сколько страниц подставить вместо `{n}` |
| `selectors.review_container` | контейнер отзыва |
| `selectors.teacher_name`, `rating`, `date`, `text`, `subject`, `department` | CSS-селекторы полей |
| `name_mode` | `table` — если страница это таблица преподавателей |

Если селектор не найден — источник получает `last_status=partial`, мусор в БД не пишется.

## 4. Модерация и карантин

1. **жёсткие фильтры**: расширение (`.pdf .docx .doc .pptx .ppt .zip .txt .md`),
   размер ≤ `SCRAPER_MAX_FILE_MB` (25), `Content-Type` не HTML;
2. **дедуп**: `sha256` + `md5` против `material_files.file_hash` и `scraped_items_queue.file_sha256`;
3. **ИИ-классификатор** → `is_educational`, `confidence`, `material_type`,
   `canonical_subject`, `course`, `institute_number`;
4. `moderation_status`:
   * `approved` — `is_educational && confidence >= 0.75 && material_type != 'другое'`
     → сразу ингест (лимит `SCRAPER_MAX_INGEST_PER_RUN=5` за прогон);
   * `pending` — на ручное решение;
   * `rejected` — ИИ считает, что это не учебный материал;
5. Ручные решения: `POST /scraper/moderation/{id}/approve|reject`; одобренные ингестятся
   на следующем тике (файл скачивается повторно потоком).

Типы материалов → `materials.type`: конспект→lecture, лаба→lab, контрольная/типовик→test,
билеты→exam, **дз→homework**, **курсовая→coursework**, отчёт→report, методичка/другое→other.
Типы классификатора (`дз`, `курсовая`) распознаются и по алиасам: «домашнее задание»,
«домашка», «курсовая работа», «курсовой проект», «курсовик».

При ингесте scraper передаёт и явные ID дерева знаний, если определил их однозначно:
`institute_id` (по `institute_number` из классификатора) и `subject_id` (по каноническому
названию предмета из `subjects`). `teacher_id` резолвит backend по текстовому полю `teacher`
(по фамилии/ФИО/прозвищу); при однофамильцах привязки нет.


## 5. Досье преподавателей

1. Отзывы собираются адаптером `teacher_reviews`, `mai_official` добавляет ФИО/степень/кафедру.
2. Entity Resolution: `Чечиков` + `Чечиков А.Б.` + `Чечиков Александр Борисович` → одна запись
   (`surname='чечиков'`, `normalized_name='чечиков аб'`); порог слияния 0.86
   (инициалы + кафедра + похожесть строк).
3. Когда `reviews_hash` меняется и отзывов ≥ `SCRAPER_MIN_REVIEWS` (3), планировщик запускает
   ИИ-профилировщик: `teaching_style`, `strictness_score`, `requirements_summary`, `exam_tips`,
   `ai_assistant_instructions` (2–4 пункта для системного промпта) и `nicknames` (прозвища).
4. **Прозвища (`teachers.aliases`).** Профилировщик извлекает до 5 прозвищ, только если они явно
   встречаются в отзывах (ничего не выдумывает). Нормализация: lower, `ё→е`, без пунктуации,
   длина 3..30, отсев стоп-слов («препод», «преподаватель», «дед», «мужик», «дядька»,
   «женщина», «бабка» и т.п.). Сохранение — union с уже существующими алиасами
   (`jsonb_agg(DISTINCT)`) + явный `updated_at = now()`; ручные правки через
   `PATCH /teachers/{id}` не затираются. В `/search/ai` прозвище ловится во всех падежах
   («чеча», «чечи», «чече», «чечу», «чечей») благодаря O(1)-индексу.
5. Ручной запуск: `docker compose exec scraper python -m scraper profile --teacher {id}`.
6. В `/search/ai` досье подмешивается в системный промпт, если в вопросе есть фамилия/прозвище
   либо передан `?teacher_id=` (см. `docs/01_ARCHITECTURE.md` §2.3, §2.5). Кэш ответов
   версионируется по `teachers.updated_at`.


## 6. Переменные окружения

| Переменная | По умолчанию | Смысл |
|---|---|---|
| `SCRAPER_INGEST_TOKEN` | `dev-ingest-token` | токен `/internal/ingest/material` (общий с backend) |
| `SCRAPER_INGEST_URL` | `http://backend:8000/internal/ingest/material` | адрес ингеста |
| `SCRAPER_LLM_MODE` | — (пусто) | явный override провайдера: `stub` — детерминированные ответы для тестов, `deepseek`/`gigachat` — принудительно |
| `LLM_PROVIDER` | `gigachat` | общий провайдер LLM (`deepseek` основной, `gigachat` резерв); используется, если `SCRAPER_LLM_MODE` пуст |
| `DEEPSEEK_API_KEY` | — | ключ DeepSeek (только в локальном `.env`, в репозиторий не попадает) |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | базовый URL OpenAI-совместимого API |
| `DEEPSEEK_MODEL` | `deepseek-chat` | модель DeepSeek |
| `SCRAPER_LLM_MODEL` | по провайдеру | явный override модели (`GigaChat-2` / `deepseek-chat`) |
| `SCRAPER_LLM_TIMEOUT` / `SCRAPER_LLM_RPS` | 60 / 0.5 | таймаут и троттлинг LLM |
| `SCRAPER_DELAY_MIN` / `SCRAPER_DELAY_MAX` | 1.5 / 3.0 | пауза между запросами к домену |
| `SCRAPER_MAX_FILE_MB` | 25 | лимит размера файла |
| `SCRAPER_MAX_INGEST_PER_RUN` | 5 | лимит ингестов за прогон (защита worker) |
| `SCRAPER_AUTO_APPROVE_CONFIDENCE` | 0.75 | порог автопубликации |
| `SCRAPER_TICK_SECONDS` | 60 | период планировщика |
| `SCRAPER_MIN_REVIEWS` | 3 | минимум отзывов для досье |
| `SCRAPER_PROFILE_BATCH` | 2 | сколько досье обновлять за тик |
| `SCRAPER_ALLOW_LOCAL_DOMAINS` | false | разрешить localhost (только selftest) |
| `ADMIN_API_TOKEN` (backend) | пусто | включает проверку `X-Admin-Token` |

## 7. Троублшутинг

| Симптом | Что смотреть |
|---|---|
| источник не обходится | `SELECT * FROM web_sources WHERE is_active`; `last_status`, `last_error` |
| `status=partial` | `crawl_runs.error_summary` (например `ingest failures: N`) |
| нет новых элементов | `crawled_pages.content_hash` не менялся → инкрементальный обход работает |
| отзывы не пишутся | селекторы в `config_json` не совпадают с разметкой сайта |
| досье не появляется | `teachers.reviews_count`, `SCRAPER_MIN_REVIEWS`, доступность GigaChat |
| ошибки `ON CONFLICT` | `docker compose exec scraper python -m pytest tests/test_schema_parity.py` |
| RAM scraper растёт | `docker stats`; лимит `mem_limit: 512m`, файлы читаются потоково |


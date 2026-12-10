"""`follow_link_regex` / `detail_link_regex`: границы обхода и извлечение файлов.

Проверяем реальные конфиги из `scraper/seed/sources.yaml` (Фаза 2.6):
* `mai.ru/publications/index.php?ID=…` — карточки изданий обходятся, навигация нет;
* `mai-sten.online` — карточки в нецифровых разделах (`/prepods/languages/`) не теряются,
  а `/prepods/abc.html` и `/info/...` не считаются карточками;
* PDF-ссылка со страницы-карточки попадает в `parsed.files` (значит уйдёт в `_handle_file`).
"""
from pathlib import Path

import yaml
from bs4 import BeautifulSoup

from scraper.adapters.universal import UniversalWebAdapter
from scraper.extract.urls import canonicalize_url
from scraper.settings import get_settings

SEED_FILE = Path(__file__).resolve().parent.parent / "seed" / "sources.yaml"
CARD_URL = "https://mai.ru/publications/index.php?ID=41226"
PDF_URL = "https://mai.ru/upload/iblock/b90/b90dc84fd15d6d5fdc91b11441b04bdb.pdf"
PDF_PATH = "/upload/iblock/b90/b90dc84fd15d6d5fdc91b11441b04bdb.pdf"

CARD_HTML = f"""
<html><head><title>Тенденции и принципы проектирования сложных систем</title></head>
<body>
<nav><a href="/education/">Образование</a><a href="/science/publications/">Наука</a></nav>
<article>
  <h1>Тенденции и принципы проектирования сложных систем</h1>
  <p>Учебное пособие для студентов, обучающихся по направлению 24.03.02.</p>
  <a href="{PDF_PATH}">Скачать PDF (3.2 МБ)</a>
</article>
</body></html>
"""


def _sources() -> dict[str, dict]:
    data = yaml.safe_load(SEED_FILE.read_text(encoding="utf-8"))
    return {item["name"]: item for item in data["sources"]}


def _adapter(name: str, **config_override) -> UniversalWebAdapter:
    source = dict(_sources()[name])
    source.setdefault("id", 1)
    if config_override:
        config = dict(source.get("config_json") or {})
        config.update(config_override)
        source["config_json"] = config
    return UniversalWebAdapter(source, get_settings())


def _page(html: str, url: str, title: str = ""):
    class _Page:
        pass

    page = _Page()
    page.soup = BeautifulSoup(html, "lxml")
    page.final_url = url
    page.url = url
    page.title = title
    return page


# --- канонизация и follow_link_regex ---------------------------------------

def test_canonical_keeps_publication_query() -> None:
    """`?ID=41226` не должен теряться: иначе карточка не отличима от индекса."""
    assert canonicalize_url(CARD_URL) == CARD_URL
    # трекинг-параметр снимается, ID остаётся
    assert canonicalize_url("https://mai.ru/publications/index.php?utm_source=x&ID=41226") == CARD_URL


def test_follow_regex_limits_mai_ru_crawl() -> None:
    adapter = _adapter("МАИ — учебные пособия кафедр (публикации, PDF)")
    assert adapter.should_follow(CARD_URL)
    assert adapter.should_follow("https://mai.ru/publications/norm_docs/")
    # навигация сайта не обходится — иначе max_pages сгорает на меню
    assert not adapter.should_follow("https://mai.ru/education/")
    assert not adapter.should_follow("https://mai.ru/science/publications/")
    # чужой домен отсекается allowed_domains
    assert not adapter.should_follow("https://institutes.mai.ru/control/staff-304/")


def test_seeds_pass_through_follow_regex() -> None:
    """Стартовые URL обходятся всегда, даже если регекс их не матчит."""
    adapter = _adapter("МАИ — учебные пособия кафедр (публикации, PDF)", follow_link_regex="^$")
    # стартовые URL источника
    assert adapter.should_follow("https://mai.ru/publications/index.php?ID=9184")
    assert adapter.should_follow("https://mai.ru/publications/norm_docs/")
    # не стартовый URL и не подходит под регекс — не обходим
    assert not adapter.should_follow(CARD_URL)
    assert not adapter.should_follow("https://mai.ru/education/")


# --- detail_link_regex для mai-sten ---------------------------------------

def test_mai_sten_detail_regex_covers_non_numeric_sections() -> None:
    import re
    from urllib.parse import urlsplit

    config = _sources()["МАИ СтЭн — отзывы о преподавателях"]["config_json"]
    pattern = re.compile(config["detail_link_regex"])

    def matches(url: str) -> bool:
        return bool(pattern.search(urlsplit(canonicalize_url(url)).path or "/"))

    assert matches("https://mai-sten.online/prepods/03/abgaryan")
    assert matches("https://mai-sten.online/prepods/languages/english")
    assert matches("https://mai-sten.online/prepods/kometa/ivanov")
    # не карточки:
    assert not matches("https://mai-sten.online/prepods/abc.html")
    assert not matches("https://mai-sten.online/info/handbook/")
    assert not matches("https://mai-sten.online/prepods/03")


# --- файлы со страницы-карточки -------------------------------------------

def test_pdf_from_card_page_goes_to_files() -> None:
    """Файл карточки (глубина 1) попадает в `parsed.files` → `_handle_file`."""
    adapter = _adapter("МАИ — учебные пособия кафедр (публикации, PDF)")
    page = _page(CARD_HTML, CARD_URL, "Тенденции и принципы проектирования сложных систем")
    parsed = adapter.parse(page, "Учебное пособие для студентов.")

    assert [candidate.url for candidate in parsed.files] == [PDF_URL]
    assert parsed.files[0].page_url == CARD_URL
    assert parsed.files[0].anchor_text.startswith("Скачать PDF")
    # сама карточка — страница, а не файл
    assert PDF_URL not in [link for link, _ in parsed.links]

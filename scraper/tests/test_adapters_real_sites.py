"""Адаптеры на реальной вёрстке МАИ: фикстуры сняты с живых страниц (Фаза 2.5)."""
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup

from scraper.adapters.mai_official import MaiOfficialAdapter
from scraper.adapters.teacher_reviews import TeacherReviewsAdapter
from scraper.extract.dates import parse_date
from scraper.fetching import decode_html
from scraper.settings import get_settings

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"

MAI_STEN_CARD = "https://mai-sten.online/prepods/08/abgaryan"
MAI_STEN_LIST = "https://mai-sten.online/prepods/03"
STUDZONA_LIST = "https://studzona.com/teacher/univer/1199"
STUDZONA_CARD = "https://studzona.com/teacher/3258"
INSTITUTES_STAFF = "https://institutes.mai.ru/control/staff-304"


def _read(relative: str) -> str:
    return (FIXTURES / relative).read_text(encoding="utf-8")


def _page(html: str, url: str, title: str = ""):
    class _Page:
        pass

    page = _Page()
    page.soup = BeautifulSoup(html, "lxml")
    page.final_url = url
    page.url = url
    page.title = title
    return page


def _mai_sten_source() -> dict:
    """Конфиг как в scraper/seed/sources.yaml (mai-sten.online)."""
    return {
        "id": 10,
        "name": "МАИ СтЭн — отзывы о преподавателях",
        "base_url": "https://mai-sten.online/",
        "adapter_name": "teacher_reviews",
        "allowed_domains": ["mai-sten.online"],
        "config_json": {
            "list_urls": [
                "https://mai-sten.online/prepods/03/",
                "https://mai-sten.online/prepods/08/",
            ],
            "max_depth": 1,
            "detail_link_regex": r"^/prepods/\d+/[a-z0-9_-]+$",
            "review_mode": "meta_blocks",
            "page_teacher_selector": "big font b",
            "page_teacher_name_order": "surname_last",
            "page_department_selector": "small font",
            "department_code_regex": r"Кафедра:\s*(\d{2,3})",
            "meta_date_regex": r"(19|20)\d{2}",
            "min_text_chars": 40,
        },
    }


def _studzona_source() -> dict:
    return {
        "id": 11,
        "name": "Studzona — отзывы о преподавателях МАИ",
        "base_url": "https://studzona.com/",
        "adapter_name": "teacher_reviews",
        "allowed_domains": ["studzona.com"],
        "config_json": {
            "list_urls": ["https://studzona.com/teacher/univer/1199"],
            "max_depth": 1,
            "detail_link_regex": r"^/teacher/\d+$",
            "page_teacher_selector": "h1",
            "selectors": {
                "review_container": "div.ks-review",
                "text": ".ks-text",
                "date": ".ks-review-meta",
            },
            "meta_date_regex": r"(19|20)\d{2}",
        },
    }


def _institutes_source(**extra) -> dict:
    config = {
        "teachers_container": "article",
        "teacher_link_pattern": "ppc.php",
        "department_code_regex": r"staff-(\d{3})|(\d{3})-staff",
    }
    config.update(extra)
    return {
        "id": 12,
        "name": "МАИ — кафедры института №3 (преподаватели)",
        "base_url": "https://institutes.mai.ru/",
        "adapter_name": "mai_official",
        "allowed_domains": ["institutes.mai.ru"],
        "config_json": config,
    }
# --- mai-sten.online: двухуровневый обход и legacy-блоки отзывов ---


def test_mai_sten_should_follow_keeps_seeds_and_details_only():
    adapter = TeacherReviewsAdapter(_mai_sten_source(), get_settings())

    # Стартовые страницы из list_urls проходят всегда (canonicalize снимает «/»).
    assert adapter.should_follow("https://mai-sten.online/prepods/03")
    assert adapter.should_follow("https://mai-sten.online/prepods/08")
    # Карточки преподавателей — да.
    assert adapter.should_follow(MAI_STEN_CARD)
    # Посторонние разделы и чужие домены — нет.
    assert not adapter.should_follow("https://mai-sten.online/info/handbook")
    assert not adapter.should_follow("https://mai-sten.online/community/forum")
    assert not adapter.should_follow("https://mai-sten.online/prepods/08/abgaryan/extra")
    assert not adapter.should_follow("https://example.com/prepods/08/abgaryan")


def test_mai_sten_remembers_fio_from_list_page():
    adapter = TeacherReviewsAdapter(_mai_sten_source(), get_settings())
    adapter.parse(_page(_read("mai_sten/list_faculty_03.html"), MAI_STEN_LIST), "x" * 900)

    assert "Алещенко Алла Степановна" in adapter._link_titles.values()
    # ссылки на чужие разделы не кэшируются как карточки
    assert all(url.startswith("https://mai-sten.online/prepods/03/") for url in adapter._link_titles)


def test_mai_sten_meta_blocks_extracts_reviews():
    adapter = TeacherReviewsAdapter(_mai_sten_source(), get_settings())
    parsed = adapter.parse(_page(_read("mai_sten/card_abgaryan.html"), MAI_STEN_CARD), "x" * 900)

    assert len(parsed.reviews) >= 4
    first = parsed.reviews[0]
    # порядок «Имя Отчество Фамилия» на сайте → приводим к «Фамилия Имя Отчество»
    assert first.teacher_name == "Абгарян Каринэ Карленовна"
    assert first.department_code == "806"
    assert first.review_date == date(2020, 1, 1)
    assert "Милейшая женщина" in first.text
    # комментарии-маркеры subscribeBegin/End не должны попадать в текст
    assert "subscribe" not in first.text.lower()
    assert all(len(review.text) >= 40 for review in parsed.reviews)
    assert {review.url for review in parsed.reviews} == {MAI_STEN_CARD}


def test_mai_sten_card_without_name_does_not_write_garbage():
    source = _mai_sten_source()
    source["config_json"].pop("page_teacher_selector")
    adapter = TeacherReviewsAdapter(source, get_settings())

    parsed = adapter.parse(_page(_read("mai_sten/card_abgaryan.html"), MAI_STEN_CARD), "x" * 900)

    assert parsed.reviews == []


# --- studzona.com: контейнерный режим ---


def test_studzona_should_follow_and_reviews():
    adapter = TeacherReviewsAdapter(_studzona_source(), get_settings())
    assert adapter.should_follow(STUDZONA_LIST)
    assert adapter.should_follow(STUDZONA_CARD)
    assert not adapter.should_follow("https://studzona.com/books")

    adapter.parse(_page(_read("studzona/list_univer_1199.html"), STUDZONA_LIST), "x" * 900)
    parsed = adapter.parse(_page(_read("studzona/card_malik.html"), STUDZONA_CARD), "x" * 900)

    assert len(parsed.reviews) == 1
    review = parsed.reviews[0]
    assert review.teacher_name == "Малик Анатолий Махтеевич"
    assert review.text == "Строг, но справедлив. Хороший Мужик"
    assert review.review_date == date(2007, 1, 1)


# --- institutes.mai.ru: таблица кафедры ---


def test_institutes_staff_table_extracts_teachers():
    adapter = MaiOfficialAdapter(_institutes_source(), get_settings())
    parsed = adapter.parse(_page(_read("institutes/staff304.html"), INSTITUTES_STAFF), "x" * 900)

    assert len(parsed.teachers) == 34
    kim = parsed.teachers[0]
    assert kim.full_name == "Ким Роман Валерьевич"
    assert kim.department_code == "304"
    assert kim.academic_degree == "Кандидат технических наук"
    assert kim.official_url.startswith("https://mai.ru/education/studies/schedule/ppc.php?guid=")
    assert "Чечиков Юрий Борисович" in {teacher.full_name for teacher in parsed.teachers}


def test_institutes_static_department_code_has_priority():
    adapter = MaiOfficialAdapter(_institutes_source(department_code="305"), get_settings())
    parsed = adapter.parse(_page(_read("institutes/staff304.html"), INSTITUTES_STAFF), "x" * 900)

    assert {teacher.department_code for teacher in parsed.teachers} == {"305"}


# --- кодировки и даты ---


def test_decode_html_windows_1251_from_meta_only():
    html = '<html><head><meta charset="windows-1251"></head><body><b>Чечиков</b></body></html>'
    raw = html.encode("cp1251")

    decoded = decode_html(raw, "text/html")

    assert "Чечиков" in decoded
    assert BeautifulSoup(decoded, "lxml").find("b").get_text() == "Чечиков"


def test_decode_html_windows_1251_from_header_charset():
    raw = "<p>Кафедра 806</p>".encode("cp1251")
    assert decode_html(raw, "text/html; charset=windows-1251") == "<p>Кафедра 806</p>"


def test_decode_html_utf8_without_declaration():
    raw = "<p>Математический анализ</p>".encode("utf-8")
    assert decode_html(raw, "text/html") == "<p>Математический анализ</p>"


def test_parse_date_supports_year_only():
    assert parse_date("2020 г.") == date(2020, 1, 1)
    assert parse_date("весна 2007") == date(2007, 1, 1)
    assert parse_date("12.03.2024") == date(2024, 3, 12)
    assert parse_date("2024-03-12") == date(2024, 3, 12)
    assert parse_date("нет даты") is None
    assert parse_date(None) is None
# --- инкрементальный обход: неизменённый список всё равно отдаёт карточки ---


def test_enqueue_links_from_unchanged_list_page():
    from collections import deque

    from scraper.crawler import _enqueue_links

    adapter = TeacherReviewsAdapter(_mai_sten_source(), get_settings())
    page = _page(_read("mai_sten/list_faculty_03.html"), MAI_STEN_LIST)
    frontier: deque = deque()
    seen: set[str] = set()

    added = _enqueue_links(adapter, page, frontier, seen, 0, 1)

    assert added > 0
    assert added == len(frontier) == len(seen)
    # только карточки преподавателей, без навигации/форума
    assert all(url.startswith("https://mai-sten.online/prepods/03/") for url in seen)
    assert not any("/community/" in url or "/info/" in url for url in seen)
    assert all(depth == 1 for _url, depth in frontier)


def test_enqueue_links_respects_max_depth():
    from collections import deque

    from scraper.crawler import _enqueue_links

    adapter = TeacherReviewsAdapter(_mai_sten_source(), get_settings())
    page = _page(_read("mai_sten/list_faculty_03.html"), MAI_STEN_LIST)
    frontier: deque = deque()

    assert _enqueue_links(adapter, page, frontier, set(), 1, 1) == 0
    assert not frontier

def test_mai_sten_strips_nickname_in_parentheses():
    """«Акбаров Сергей Саидмузафарович («Михайлович»)» → чистое ФИО."""
    adapter = TeacherReviewsAdapter(_mai_sten_source(), get_settings())
    adapter.parse(_page(_read("mai_sten/list_faculty_03.html"), MAI_STEN_LIST), "x" * 900)

    values = set(adapter._link_titles.values())
    assert "Акбаров Сергей Саидмузафарович" in values
    assert not any("(" in value for value in values)

def test_mai_sten_department_skips_navigation_blocks():
    """Первый <small><font> на живой странице — навигация; кафедра ищется дальше."""
    html = (
        "<html><body>"
        "<small><font color=\"#666666\"><b>МАИ</b> Меню сайта</font></small>"
        "<table><tr><td>"
        "<big><font color=\"#006699\"><b>Каринэ Карленовна Абгарян</b></font></big>"
        "<small><font color=\"#666666\"><b>Факультет:</b> № 8<br/>"
        "<b>Кафедра:</b> 806, «Вычислительная математика и программирование»</font></small>"
        "</td></tr></table></body></html>"
    )
    adapter = TeacherReviewsAdapter(_mai_sten_source(), get_settings())

    assert adapter._page_department_code(BeautifulSoup(html, "lxml")) == "806"

def test_institutes_card_layout_with_headings():
    """Карточная вёрстка /control/307-staff/: ФИО в заголовке, а не в таблице."""
    html = (
        "<html><body><article>"
        "<h1>Преподаватели</h1>"
        "<div><h3>Бараковский Фёдор Алексеевич</h3>"
        "<p>Старший преподаватель. Проводит лабораторные работы по курсам.</p></div>"
        "<div><h3>Иванов Иван Иванович</h3><p>Доцент, кандидат технических наук.</p></div>"
        "</article></body></html>"
    )
    adapter = MaiOfficialAdapter(_institutes_source(), get_settings())

    parsed = adapter.parse(
        _page(html, "https://institutes.mai.ru/control/307-staff/"), "x" * 900
    )

    names = [teacher.full_name for teacher in parsed.teachers]
    assert names == ["Бараковский Фёдор Алексеевич", "Иванов Иван Иванович"]
    assert {teacher.department_code for teacher in parsed.teachers} == {"307"}
    assert parsed.teachers[1].academic_degree == "кандидат технических наук"
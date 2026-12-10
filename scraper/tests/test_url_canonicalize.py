"""Канонизация URL: дубли, трекинг-параметры, слэши, IDN."""
from scraper.extract.urls import canonicalize_url, file_extension, is_file_url, same_site


def test_removes_fragment_and_tracking():
    url = "https://Mai.RU/education/#section?utm_source=vk&fbclid=abc"
    assert canonicalize_url(url) == "https://mai.ru/education"


def test_sorts_query_and_drops_utm():
    url = "https://mai.ru/search?b=2&utm_medium=x&a=1&yclid=9"
    assert canonicalize_url(url) == "https://mai.ru/search?a=1&b=2"


def test_collapses_slashes_and_trailing():
    assert canonicalize_url("http://example.com//a///b//") == "http://example.com/a/b"
    assert canonicalize_url("http://example.com/") == "http://example.com/"


def test_default_ports_and_scheme_case():
    assert canonicalize_url("HTTPS://Example.com:443/a") == "https://example.com/a"
    assert canonicalize_url("http://example.com:80/a") == "http://example.com/a"
    assert canonicalize_url("http://example.com:8080/a") == "http://example.com:8080/a"


def test_relative_links_resolved_against_base():
    base = "https://mai.ru/education/page.html"
    assert canonicalize_url("../studies/./institutes/", base) == "https://mai.ru/studies/institutes"
    assert canonicalize_url("sub/?utm_campaign=1", base) == "https://mai.ru/education/sub"


def test_rejects_non_http():
    assert canonicalize_url("mailto:test@example.com") == ""
    assert canonicalize_url("javascript:void(0)") == ""
    assert canonicalize_url("/no-base") == ""


def test_idn_to_punycode():
    result = canonicalize_url("https://маи.рф/абитуриенту")
    assert result.startswith("https://xn--")


def test_file_detection():
    assert is_file_url("https://mai.ru/files/method.pdf")
    assert file_extension("https://mai.ru/files/method.PDF") == ".pdf"
    assert not is_file_url("https://mai.ru/education/")


def test_same_site_limits():
    allowed = ["mai.ru"]
    assert same_site("https://mai.ru/education/", allowed)
    assert same_site("https://priem.mai.ru/list", allowed)
    assert not same_site("https://example.com/", allowed)
    assert same_site("http://127.0.0.1:8123/", ["127.0.0.1"], allow_local=True)
    assert not same_site("http://127.0.0.1:8123/", ["mai.ru"])


def test_keep_trailing_slash_option():
    """institutes.mai.ru отдаёт разный контент для `/staff-304` и `/staff-304/`."""
    url = "https://institutes.mai.ru/control/staff-304/"

    assert canonicalize_url(url) == "https://institutes.mai.ru/control/staff-304"
    assert canonicalize_url(url, keep_trailing_slash=True) == url
    # без слэша в исходнике опция ничего не добавляет
    assert (
        canonicalize_url("https://institutes.mai.ru/control/staff-304", keep_trailing_slash=True)
        == "https://institutes.mai.ru/control/staff-304"
    )
    assert canonicalize_url("https://institutes.mai.ru/", keep_trailing_slash=True) == "https://institutes.mai.ru/"
"""robots.txt для файлов: `files.mai.ru` закрыт (`Disallow: /`).

Краулер проверяет robots не только для страниц, но и для вложений; осознанное
исключение задаётся в источнике через `config_json.robots_ignore_paths`.
"""
from types import SimpleNamespace

from scraper.crawler import _file_allowed

FILES_MAI_PDF = "https://files.mai.ru/site/unit/control/307/files/UGO01.pdf"
MAI_PDF = "https://mai.ru/upload/iblock/b90/posobie.pdf"


class _Robots:
    """Заглушка RobotsCache: правило по хосту либо фиксированный ответ."""

    def __init__(self, allowed) -> None:
        self._allowed = allowed

    def allowed(self, url: str) -> bool:
        if callable(self._allowed):
            return self._allowed(url)
        return bool(self._allowed)


def _ctx(robots, ignore_paths=None):
    return SimpleNamespace(robots=robots, ignored_robot_paths=list(ignore_paths or []))


def test_files_mai_ru_blocked_by_robots() -> None:
    ctx = _ctx(_Robots(lambda url: "files.mai.ru" not in url))
    assert _file_allowed(ctx, FILES_MAI_PDF) is False
    assert _file_allowed(ctx, MAI_PDF) is True


def test_without_robots_cache_files_allowed() -> None:
    """Без RobotsCache (юнит-вызовы, selftest) поведение не меняется."""
    assert _file_allowed(_ctx(None), FILES_MAI_PDF) is True


def test_ignore_paths_override_enables_explicit_exception() -> None:
    """Явное разрешение в источнике: путь из `robots_ignore_paths` качается."""
    ctx = _ctx(_Robots(False), ["/site/unit/control/"])
    assert _file_allowed(ctx, FILES_MAI_PDF) is True
    # остальные пути того же хоста по-прежнему закрыты
    assert _file_allowed(ctx, "https://files.mai.ru/site/other/secret.pdf") is False


def test_respect_robots_false_allows_everything() -> None:
    """`respect_robots: false` (доверенные учебные разделы МАИ) отключает проверку."""
    ctx = SimpleNamespace(
        robots=_Robots(False), ignored_robot_paths=[], respect_robots=False
    )
    assert _file_allowed(ctx, FILES_MAI_PDF) is True
    assert _file_allowed(ctx, "https://files.mai.ru/site/other/secret.pdf") is True

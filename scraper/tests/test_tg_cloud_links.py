"""Распознавание облачных ссылок в тексте поста (Яндекс / Google / GitHub)."""
from scraper.tg.cloud.detect import (
    HOST_GDRIVE,
    HOST_GITHUB,
    HOST_YANDEX,
    classify_cloud_url,
    detect_cloud_links,
)


def test_yandex_disk_link():
    link = classify_cloud_url("https://disk.yandex.ru/d/AbCdEf123")
    assert link is not None
    assert link.host == HOST_YANDEX
    assert link.ref == "AbCdEf123"

    public_key = classify_cloud_url("https://disk.yandex.ru/d/xyz?public_key=SomeKey")
    assert public_key is not None and public_key.ref == "SomeKey"

    assert classify_cloud_url("http://yadi.sk/d/qwerty").host == HOST_YANDEX


def test_google_drive_links():
    file_link = classify_cloud_url("https://drive.google.com/file/d/1AbCdEfGhIjKlMn/view?usp=sharing")
    assert file_link is not None
    assert file_link.host == HOST_GDRIVE
    assert file_link.ref == "1AbCdEfGhIjKlMn"

    open_link = classify_cloud_url("https://drive.google.com/open?id=1XyZ")
    assert open_link is not None and open_link.ref == "1XyZ"

    folder = classify_cloud_url("https://drive.google.com/drive/folders/1FolderId")
    assert folder is not None and folder.kind == "folder"


def test_github_links():
    repo = classify_cloud_url("https://github.com/owner/repo")
    assert repo is not None and repo.host == HOST_GITHUB and repo.kind == "repo"

    blob = classify_cloud_url("https://github.com/owner/repo/blob/main/lab1.cpp")
    assert blob is not None and blob.kind == "blob"

    raw = classify_cloud_url("https://raw.githubusercontent.com/owner/repo/main/README.md")
    assert raw is not None and raw.kind == "raw"

    gist = classify_cloud_url("https://gist.github.com/user/abcdef")
    assert gist is not None and gist.kind == "gist"


def test_detect_links_from_post_text_and_dedupe():
    text = (
        "Конспект по матану: https://disk.yandex.ru/d/AAA, "
        "лабы тут https://github.com/owner/repo/tree/main/labs "
        "и ещё раз https://disk.yandex.ru/d/AAA"
    )
    links = detect_cloud_links(text)
    assert len(links) == 2
    assert {link.host for link in links} == {HOST_YANDEX, HOST_GITHUB}


def test_foreign_hosts_and_invites_are_ignored():
    text = (
        "чат: https://t.me/+AbCdEfGhIjK "
        "мусор: https://example.com/file.pdf "
        "своё: https://mai.ru/upload/iblock/1.pdf"
    )
    assert detect_cloud_links(text) == []


def test_trailing_punctuation_is_stripped():
    link = classify_cloud_url("https://disk.yandex.ru/d/AAA).")
    assert link is not None and link.ref == "AAA"


def test_limit_is_respected():
    text = " ".join(f"https://disk.yandex.ru/d/{index}" for index in range(10))
    assert len(detect_cloud_links(text, limit=3)) == 3

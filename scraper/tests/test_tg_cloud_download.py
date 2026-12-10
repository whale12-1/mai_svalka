"""Скачивание облачных файлов: лимиты, HTML вместо файла, allowlist, GitHub."""
import httpx
import pytest

from scraper.tg.cloud import gdrive, github, stream, yandex
from scraper.tg.cloud.detect import classify_cloud_url


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def test_yandex_file_resolves_to_href_and_downloads(tmp_path):
    href = "https://downloader.disk.yandex.ru/disk/abc/file.pdf"
    payload = b"%PDF-1.4 test"

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "public/resources/download" in url:
            return httpx.Response(200, json={"href": href, "method": "GET"})
        if url.startswith(href):
            return httpx.Response(
                200,
                content=payload,
                headers={
                    "content-type": "application/pdf",
                    "content-disposition": 'attachment; filename="metodichka.pdf"',
                },
            )
        return httpx.Response(404)

    link = classify_cloud_url("https://disk.yandex.ru/d/AbCdEf")
    with _client(handler) as client:
        files = yandex.resolve(client, link)
        assert len(files) == 1 and files[0].url == href
        downloaded = stream.download(
            client, files[0].url, tmp_path, max_bytes=10 * 1024 * 1024, allowed_ext=(".pdf",)
        )
    assert downloaded.filename == "metodichka.pdf"
    assert downloaded.size == len(payload)


def test_content_length_over_limit_is_rejected(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"x" * 64,
            headers={"content-type": "application/pdf", "content-length": str(50 * 1024 * 1024)},
        )

    with _client(handler) as client:
        with pytest.raises(stream.CloudFileTooLarge):
            stream.download(
                client,
                "https://codeload.github.com/owner/repo/zip/refs/heads/main",
                tmp_path,
                max_bytes=1024,
                allowed_ext=(".zip",),
                filename_hint="repo.zip",
            )


def test_html_instead_of_file_is_error(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>confirm</html>", headers={"content-type": "text/html"})

    with _client(handler) as client:
        with pytest.raises(stream.HtmlInsteadOfFile):
            stream.download(
                client,
                "https://drive.usercontent.google.com/download?id=abc",
                tmp_path,
                max_bytes=1024,
                allowed_ext=(".pdf",),
            )


def test_foreign_host_is_rejected(tmp_path):
    with pytest.raises(stream.CloudHostNotAllowed):
        stream.download(
            httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))),
            "https://evil.example.com/file.pdf",
            tmp_path,
            max_bytes=1024,
            allowed_ext=(".pdf",),
        )


def test_google_drive_confirm_flow_retried(tmp_path):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "confirm=t" in str(request.url) and "uuid=" not in str(request.url):
            body = (
                b'<form><input type="hidden" name="id" value="FILEID"/>'
                b'<input type="hidden" name="uuid" value="UUID123"/>'
                b'<input type="hidden" name="confirm" value="t"/></form>'
            )
            return httpx.Response(200, content=body, headers={"content-type": "text/html"})
        return httpx.Response(
            200,
            content=b"%PDF-1.4",
            headers={"content-type": "application/pdf", "content-disposition": 'filename="dz.pdf"'},
        )

    with _client(handler) as client:
        files = gdrive.resolve(client, classify_cloud_url("https://drive.google.com/file/d/FILEID/view"))
        assert files and files[0].ref == "FILEID"
        downloaded = gdrive.download(
            client, files[0], tmp_path, max_bytes=1024 * 1024, allowed_ext=(".pdf",)
        )
    assert downloaded.filename == "dz.pdf"
    assert any("uuid=UUID123" in url for url in calls)


def test_github_blob_becomes_raw():
    link = classify_cloud_url("https://github.com/owner/repo/blob/main/lab1.cpp")
    files = github.resolve(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))), link)
    assert files[0].url == "https://github.com/owner/repo/raw/main/lab1.cpp"


def test_github_repo_becomes_codeload_zip():
    def handler(request: httpx.Request) -> httpx.Response:
        assert "/repos/owner/repo" in str(request.url)
        return httpx.Response(200, json={"default_branch": "master"})

    with _client(handler) as client:
        files = github.resolve(client, classify_cloud_url("https://github.com/owner/repo"))
    assert files[0].url == "https://codeload.github.com/owner/repo/zip/refs/heads/master"
    assert files[0].filename_hint == "repo-master.zip"


def test_extension_not_allowed_after_download(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"MZ...",
            headers={"content-type": "application/octet-stream", "content-disposition": 'filename="setup.exe"'},
        )

    with _client(handler) as client:
        with pytest.raises(stream.CloudError):
            stream.download(
                client,
                "https://raw.githubusercontent.com/owner/repo/main/setup.exe",
                tmp_path,
                max_bytes=1024,
                allowed_ext=(".pdf",),
            )

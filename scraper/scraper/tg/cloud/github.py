"""GitHub: ZIP-архив репозитория и raw-файлы без обязательного токена.

* `raw.githubusercontent.com/...` — как есть;
* `github.com/<owner>/<repo>/blob/...` — через `/raw/` (GitHub сам редиректит);
* `github.com/<owner>/<repo>[/tree/<branch>]` — ZIP через `codeload.github.com`
  (ветка по умолчанию определяется через публичный API, `GITHUB_TOKEN` опционален);
* `gist.github.com/<user>/<id>` — `/download` (ZIP).
"""
from __future__ import annotations

from urllib.parse import urlsplit

import httpx

from ...logging_setup import get_logger
from .base import CloudFile
from .detect import CloudLink

logger = get_logger("tg.cloud.github")

API_REPO = "https://api.github.com/repos/{owner}/{repo}"
CODELOAD_ZIP = "https://codeload.github.com/{owner}/{repo}/zip/refs/heads/{branch}"
DEFAULT_BRANCH = "main"


def _api_headers(token: str) -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        # Заголовок с токеном не логируется и не попадает в тексты ошибок.
        headers["Authorization"] = f"Bearer {token}"
    return headers


def default_branch(client: httpx.Client, owner: str, repo: str, *, token: str = "") -> str:
    try:
        response = client.get(
            API_REPO.format(owner=owner, repo=repo),
            headers=_api_headers(token),
            timeout=15.0,
        )
    except httpx.HTTPError as exc:
        logger.info("GitHub API недоступен (%s), беру ветку %s", exc, DEFAULT_BRANCH)
        return DEFAULT_BRANCH
    if response.status_code != 200:
        return DEFAULT_BRANCH
    return str((response.json() or {}).get("default_branch") or DEFAULT_BRANCH)


def resolve(
    client: httpx.Client,
    link: CloudLink,
    *,
    token: str = "",
) -> list[CloudFile]:
    url = link.url
    parts = urlsplit(url)
    segments = [item for item in parts.path.split("/") if item]

    if link.kind == "raw":
        return [CloudFile(host="github", url=url, kind="file")]

    if link.kind == "gist":
        return [CloudFile(host="github", url=url.rstrip("/") + "/download", kind="file")]

    if link.kind == "blob":
        # github.com/<owner>/<repo>/blob/<ref>/<path> -> /raw/ отдаёт содержимое файла.
        return [CloudFile(host="github", url=url.replace("/blob/", "/raw/", 1), kind="file")]

    if link.kind == "file":
        return [CloudFile(host="github", url=url, kind="file")]

    if len(segments) < 2:
        return []
    owner, repo = segments[0], segments[1]
    branch = ""
    if link.kind == "tree" and len(segments) >= 4:
        branch = segments[3]
    if not branch:
        branch = default_branch(client, owner, repo, token=token)
    return [
        CloudFile(
            host="github",
            url=CODELOAD_ZIP.format(owner=owner, repo=repo, branch=branch),
            filename_hint=f"{repo}-{branch}.zip",
            kind="file",
            ref=f"{owner}/{repo}@{branch}",
        )
    ]


__all__ = ["API_REPO", "CODELOAD_ZIP", "DEFAULT_BRANCH", "default_branch", "resolve"]

"""Минимальный S3-клиент для удаления объектов MinIO — без зависимости `minio`.

Scraper намеренно лёгкий (без `minio`/`boto3`/ML), поэтому DELETE-запрос к
S3-совместимому хранилищу подписывается вручную (AWS Signature V4) стандартной
библиотекой. Используется только для очистки тестовых материалов `selftest`/CLI.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

import httpx

from .logging_setup import get_logger

logger = get_logger("storage")

REGION = (os.getenv("MINIO_REGION") or "us-east-1").strip()
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()


def _config() -> tuple[str, str, str, str] | None:
    """(scheme, host, access_key, secret_key) из env или None, если не настроено."""
    raw = (os.getenv("MINIO_ENDPOINT") or "").strip()
    access = (os.getenv("MINIO_ACCESS_KEY") or "").strip()
    secret = (os.getenv("MINIO_SECRET_KEY") or "").strip()
    if not raw or not access or not secret:
        return None
    if raw.startswith(("http://", "https://")):
        parts = urlsplit(raw)
        scheme = parts.scheme or "http"
        host = parts.netloc or parts.path
    else:
        scheme, host = "http", raw
    return scheme, host.rstrip("/"), access, secret


def bucket() -> str:
    return (os.getenv("MINIO_BUCKET") or "materials").strip() or "materials"


def _uri_encode(value: str) -> str:
    return quote(value, safe="-_.~")


def _hmac(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def delete_object(key: str) -> bool:
    """Удаляет объект из bucket. True — удалён (или уже отсутствовал).

    Ошибки сети/прав доступа не бросаются: возвращается False и пишется предупреждение —
    очистка тестового мусора не должна ломать `selftest`.
    """
    target = (key or "").strip().lstrip("/")
    if not target:
        return False

    config = _config()
    if config is None:
        logger.warning("MINIO_* не заданы — объект %s не удалён", target)
        return False
    scheme, host, access, secret = config

    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    scope = f"{date_stamp}/{REGION}/s3/aws4_request"
    canonical_uri = "/" + "/".join(
        [_uri_encode(bucket()), *(_uri_encode(part) for part in target.split("/"))]
    )

    canonical_headers = f"host:{host}\nx-amz-content-sha256:{EMPTY_SHA256}\nx-amz-date:{amz_date}\n"
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = "\n".join(
        ["DELETE", canonical_uri, "", canonical_headers, signed_headers, EMPTY_SHA256]
    )
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    key_date = _hmac(f"AWS4{secret}".encode("utf-8"), date_stamp)
    key_region = _hmac(key_date, REGION)
    key_service = _hmac(key_region, "s3")
    key_signing = _hmac(key_service, "aws4_request")
    signature = hmac.new(
        key_signing, string_to_sign.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    headers = {
        "Host": host,
        "x-amz-content-sha256": EMPTY_SHA256,
        "x-amz-date": amz_date,
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={access}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        ),
    }
    url = f"{scheme}://{host}/{bucket()}/{quote(target, safe='/')}"
    try:
        with httpx.Client(timeout=20) as client:
            response = client.delete(url, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("MinIO недоступен при удалении %s: %s", target, exc)
        return False

    if response.status_code in (200, 204, 404):
        logger.info("Объект MinIO удалён: %s", target)
        return True
    logger.warning(
        "MinIO отказал в удалении %s: HTTP %s %s",
        target,
        response.status_code,
        (response.text or "")[:200],
    )
    return False

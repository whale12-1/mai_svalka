"""Склейка фото-альбома в PDF: страницы, размер, ДЕТЕРМИНИРОВАННОСТЬ sha256."""
import hashlib
import io
import time

from PIL import Image

from scraper.tg.merge import normalize_page, page_count, photos_to_pdf


def _jpeg(width: int = 640, height: int = 480, color=(200, 30, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


def _png(width: int = 320, height: int = 240) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 120, 200)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_album_becomes_multipage_pdf():
    pages = [_jpeg(), _jpeg(color=(30, 200, 30)), _jpeg(color=(30, 30, 200))]
    pdf = photos_to_pdf(pages, max_pages=12, title="Конспект")
    assert pdf.startswith(b"%PDF")
    assert page_count(pdf) == 3


def test_pdf_is_deterministic_across_calls_with_time_gap():
    """Два прогона с разницей во времени ОБЯЗАНЫ дать одинаковый sha256.

    Иначе кросс-чатовый дедуп по `uq_queue_sha` не сработает: один и тот же
    конспект, пересланный в 3 чата, превратится в 3 материала.
    """
    pages = [_jpeg(), _jpeg(color=(1, 2, 3))]
    first = hashlib.sha256(photos_to_pdf(pages)).hexdigest()
    time.sleep(1.1)
    second = hashlib.sha256(photos_to_pdf(pages)).hexdigest()
    assert first == second, "PDF содержит timestamp/случайный /ID — сломает дедуп"


def test_pdf_has_no_date_metadata():
    pdf = photos_to_pdf([_jpeg()])
    for marker in (b"/CreationDate", b"/ModDate"):
        assert marker not in pdf, f"в PDF попал {marker!r} — сломает дедуп"


def test_pdf_id_is_normalized_and_content_bound():
    """`/ID` в trailer должен быть детерминированным, но зависеть от содержимого."""
    first = photos_to_pdf([_jpeg(color=(10, 20, 30))])
    second = photos_to_pdf([_jpeg(color=(10, 20, 30))])
    other = photos_to_pdf([_jpeg(color=(200, 100, 50))])

    assert b"/ID" in first
    assert first == second, "/ID должен быть детерминированным"
    assert first != other, "разные альбомы не должны давать идентичный PDF"


def test_max_pages_is_respected():
    pages = [_jpeg() for _ in range(5)]
    pdf = photos_to_pdf(pages, max_pages=2)
    assert page_count(pdf) == 2


def test_png_is_converted_to_jpeg_page():
    pdf = photos_to_pdf([_png()])
    assert page_count(pdf) == 1
    normalized = normalize_page(_png())
    assert normalized.startswith(b"\xff\xd8"), "ожидался JPEG (SOI marker)"


def test_oversized_image_is_downscaled():
    big = _jpeg(width=4000, height=3000)
    normalized = normalize_page(big, max_side=1600)
    with Image.open(io.BytesIO(normalized)) as image:
        assert max(image.size) <= 1600

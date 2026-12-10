"""Тесты извлечения текста, санитайзера и заголовков скачивания — без torch и БД.

Запуск: `docker compose exec backend python -m tests.test_extractors`

Проверяем то, что нельзя проверить HTTP-прогоном и что раньше ломалось:
* DOCX читается стандартной библиотекой (python-docx в образе нет);
* TXT в utf-8 и cp1251;
* санитайзер вырезает NUL/C0 (из-за них 9 материалов упали в `failed`);
* нарезка на чанки и перекрытие;
* `Content-Disposition` с кириллицей (RFC 6266: `filename*` + ASCII-фолбэк);
* (если доступен PyMuPDF) реальный PDF → текст.
"""
import io
import sys
import zipfile
from urllib.parse import unquote

from app.services import extractors
from app.services.downloads import ascii_fallback_filename, content_disposition

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _docx_bytes(paragraphs: list[str], header: str | None = None) -> bytes:
    def para(text: str) -> str:
        return f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'

    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W_NS}"><w:body>'
        + "".join(para(item) for item in paragraphs)
        + "</w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document)
        if header:
            head = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w:hdr xmlns:w="{W_NS}">' + para(header) + "</w:hdr>"
            )
            archive.writestr("word/header1.xml", head)
    return buffer.getvalue()


def check_docx() -> bool:
    ok = True
    data = _docx_bytes(["Первый абзац", "Второй абзац"], header="Колонтитул журнала")
    text = extractors.extract_docx_text(data)
    for fragment in ("Первый абзац", "Второй абзац", "Колонтитул журнала"):
        if fragment not in text:
            print(f"FAIL docx: нет фрагмента {fragment!r}")
            ok = False
    if "\n\n" not in text:
        print("FAIL docx: параграфы не разделены пустой строкой")
        ok = False
    if extractors.detect_kind("журнал.docx", "application/msword", data) != extractors.KIND_DOCX:
        print("FAIL docx: detect_kind должен доверять расширению, а не MIME")
        ok = False
    if extractors.detect_kind(None, None, data) != extractors.KIND_DOCX:
        print("FAIL docx: sniff_kind не узнал DOCX по магическим байтам")
        ok = False
    return ok


def check_plain() -> bool:
    ok = True
    utf = "Правила оформления\nжурнала\r\n\r\nРаздел 2".encode("utf-8")
    cp = "Отчёт по лабораторной работе".encode("cp1251")

    text = extractors.extract_plain_text(utf)
    if "Правила оформления" not in text or "Раздел 2" not in text:
        print(f"FAIL plain(utf-8): {text[:80]!r}")
        ok = False
    if "\r" in text or "\n\n\n" in text:
        print("FAIL plain(utf-8): не нормализованы переводы строк")
        ok = False

    text_cp = extractors.extract_plain_text(cp)
    if "Отчёт по лабораторной" not in text_cp:
        print(f"FAIL plain(cp1251): {text_cp[:80]!r}")
        ok = False

    if extractors.detect_kind("README.md", None, None) != extractors.KIND_TXT:
        print("FAIL plain: .md должен считаться текстом")
        ok = False
    return ok


def check_sanitizer() -> bool:
    ok = True
    raw = "ФизикаМеханика\x00 Нулевой\x0bбайт\u00a0и\u00adмягкий\n\n\n\nКонец"
    clean = extractors.clean_extracted_text(raw)
    for bad, label in (("\x00", "NUL"), ("\x0b", "VT"), ("\u00ad", "мягкий перенос")):
        if bad in clean:
            print(f"FAIL sanitizer: остался {label}")
            ok = False
    if "Физика Механика" not in clean:
        print(f"FAIL sanitizer: не разделены склеенные слова: {clean[:60]!r}")
        ok = False
    if "\n\n\n" in clean:
        print("FAIL sanitizer: остались тройные переводы строк")
        ok = False
    if extractors.clean_extracted_text("") != "":
        print("FAIL sanitizer: пустая строка должна оставаться пустой")
        ok = False
    return ok


def check_split() -> bool:
    ok = True
    if extractors.split_text("") != []:
        print("FAIL split: пустой текст должен давать пустой список")
        ok = False

    long_paragraph = "физика " * 300  # ~2100 символов
    chunks = extractors.split_text(f"короткий абзац\n\n{long_paragraph.strip()}")
    if not chunks or chunks[0] != "короткий абзац":
        print(f"FAIL split: первый чанк = {chunks[0][:40]!r}" if chunks else "FAIL split: пусто")
        ok = False
    if len(chunks) < 4:
        print(f"FAIL split: ожидалось ≥4 чанка, получено {len(chunks)}")
        ok = False
    if any(len(chunk) > 600 for chunk in chunks):
        print(f"FAIL split: чанк длиннее 600 символов ({max(len(c) for c in chunks)})")
        ok = False
    # Перекрытие: конец второго окна должен встречаться в начале третьего.
    if len(chunks) >= 3:
        tail = chunks[1][-40:]
        if tail not in chunks[2]:
            print("FAIL split: нет перекрытия между окнами длинного абзаца")
            ok = False
    return ok


def check_download_header() -> bool:
    ok = True
    filename = "Лабораторная работа №1.pdf"
    header = content_disposition(filename)
    if not header.startswith("inline; "):
        print(f"FAIL header: {header!r}")
        ok = False
    if 'filename="' not in header:
        print("FAIL header: нет ASCII-фолбэка filename=")
        ok = False
    if "filename*=UTF-8''" not in header:
        print("FAIL header: нет filename*=UTF-8''")
        ok = False
    encoded = header.rsplit("UTF-8''", 1)[-1]
    if unquote(encoded) != filename:
        print(f"FAIL header: кириллица повреждена → {unquote(encoded)!r}")
        ok = False
    if not content_disposition(filename, inline=False).startswith("attachment; "):
        print("FAIL header: inline=False должен давать attachment")
        ok = False
    if ascii_fallback_filename("журнал.docx") != "zhurnal.docx":
        print(f"FAIL fallback: {ascii_fallback_filename('журнал.docx')!r}")
        ok = False
    if ascii_fallback_filename(None) != "download.bin":
        print("FAIL fallback: пустое имя должно давать download.bin")
        ok = False
    return ok


def check_pdf_roundtrip() -> bool:
    try:
        import fitz  # noqa: PLC0415 — PyMuPDF есть в образе, но тест не должен падать без него
    except ImportError:
        print("SKIP pdf: PyMuPDF недоступен")
        return True

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Test PDF text for extractor")
    data = doc.tobytes()
    doc.close()

    text = extractors.extract_pdf_text(data)
    if "Test PDF text" not in text:
        print(f"FAIL pdf: {text[:80]!r}")
        return False
    if extractors.detect_kind(None, None, data) != extractors.KIND_PDF:
        print("FAIL pdf: sniff_kind не узнал PDF")
        return False
    return True


def main() -> int:
    results = {
        "docx": check_docx(),
        "plain": check_plain(),
        "sanitizer": check_sanitizer(),
        "split": check_split(),
        "download_header": check_download_header(),
        "pdf": check_pdf_roundtrip(),
    }
    for name, passed in results.items():
        print(f"{'OK  ' if passed else 'FAIL'} {name}")
    if "torch" in sys.modules:
        print("FAIL: тест не должен тянуть torch")
        results["no_torch"] = False
    ok = all(results.values())
    print("РЕЗУЛЬТАТ:", "OK" if ok else "FAIL")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())

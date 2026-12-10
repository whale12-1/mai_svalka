"""Staging-каталог: безопасные пути, дедуп по sha, LRU-очистка."""
import os
import time

from scraper.tg import staging


def test_staged_relative_is_sharded_by_sha():
    relative = staging.staged_relative("abcdef1234567890", "конспект.pdf")
    assert relative.startswith("incoming/ab/")
    assert relative.endswith("abcdef1234567890-конспект.pdf")


def test_path_traversal_is_rejected(tmp_path):
    assert staging.is_safe_relative("../etc/passwd") is False
    assert staging.is_safe_relative("/etc/passwd") is False
    assert staging.is_safe_relative("") is False
    assert staging.is_safe_relative("incoming/ab/file.pdf") is True
    assert staging.safe_join(tmp_path, "../../secret.txt") is None
    assert staging.resolve_file(tmp_path, "../secret.txt") is None


def test_store_and_resolve_roundtrip(tmp_path):
    source = tmp_path / "tmp" / "upload.bin"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"payload")

    stored, relative = staging.store_file(tmp_path, "a" * 64, "file.pdf", source)
    assert stored.is_file()
    assert not source.exists(), "файл должен быть перемещён, а не скопирован"

    resolved = staging.resolve_file(tmp_path, relative)
    assert resolved is not None and resolved.read_bytes() == b"payload"

    assert staging.remove_file(tmp_path, relative) is True
    assert staging.resolve_file(tmp_path, relative) is None


def test_cleanup_removes_oldest_files_first(tmp_path):
    incoming, _tmp = staging.ensure_dirs(tmp_path)
    now = time.time()
    for index in range(5):
        path = incoming / f"old-{index}.bin"
        path.write_bytes(b"x" * 1024)
        os.utime(path, (now - (10 - index) * 60, now - (10 - index) * 60))

    removed = staging.cleanup(tmp_path, max_bytes=2 * 1024)
    assert removed == 3
    assert staging.total_size(tmp_path) <= 2 * 1024
    assert (incoming / "old-4.bin").exists(), "самый свежий файл должен остаться"


def test_cleanup_keeps_everything_when_under_limit(tmp_path):
    incoming, _tmp = staging.ensure_dirs(tmp_path)
    (incoming / "one.bin").write_bytes(b"x" * 100)
    assert staging.cleanup(tmp_path, max_bytes=1024 * 1024) == 0
    assert (incoming / "one.bin").exists()

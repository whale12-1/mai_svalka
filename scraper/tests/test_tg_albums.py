"""Буферизация фото-альбомов по grouped_id (таймаут, порядок, drain)."""
from scraper.tg.albums import AlbumAccumulator
from scraper.tg.types import KIND_ALBUM, KIND_DOCUMENT, KIND_PHOTO, TgMessage


def _photo(message_id: int, grouped_id: int | None = 900) -> TgMessage:
    return TgMessage(
        chat_id=-100123,
        chat_title="МАИ",
        message_id=message_id,
        grouped_id=grouped_id,
        kind=KIND_ALBUM if grouped_id else KIND_PHOTO,
    )


def test_single_message_is_ready_immediately():
    clock = [0.0]
    accumulator = AlbumAccumulator(2.5, now=lambda: clock[0])
    ready = accumulator.add(
        TgMessage(chat_id=-1, chat_title="", message_id=1, kind=KIND_DOCUMENT)
    )
    assert len(ready) == 1
    assert ready[0][0].message_id == 1


def test_album_waits_for_timeout_and_keeps_order():
    clock = [0.0]
    accumulator = AlbumAccumulator(2.5, now=lambda: clock[0])

    assert accumulator.add(_photo(3)) == []
    assert accumulator.add(_photo(1)) == []
    assert accumulator.add(_photo(2)) == []

    # Таймаут ещё не истёк — группа не готова.
    clock[0] = 2.0
    assert accumulator.pop_ready() == []

    clock[0] = 3.0
    ready = accumulator.pop_ready()
    assert len(ready) == 1
    assert [item.message_id for item in ready[0]] == [1, 2, 3]
    assert accumulator.pending() == 0


def test_different_albums_do_not_mix():
    clock = [0.0]
    accumulator = AlbumAccumulator(1.0, now=lambda: clock[0])
    accumulator.add(_photo(10, grouped_id=1))
    accumulator.add(_photo(11, grouped_id=2))
    clock[0] = 2.0
    ready = accumulator.pop_ready()
    assert sorted(len(group) for group in ready) == [1, 1]


def test_drain_returns_everything():
    clock = [0.0]
    accumulator = AlbumAccumulator(5.0, now=lambda: clock[0])
    accumulator.add(_photo(20, grouped_id=7))
    accumulator.add(_photo(21, grouped_id=7))
    drained = accumulator.drain()
    assert len(drained) == 1
    assert [item.message_id for item in drained[0]] == [20, 21]
    assert accumulator.pending() == 0

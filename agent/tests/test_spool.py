import itertools
import os

import pytest
from spool import DiskSpool, SpoolConfig


@pytest.fixture
def make_spool(tmp_path, monkeypatch):
    def make(**limits):
        spool = DiskSpool(SpoolConfig(spool_dir=str(tmp_path), **limits))
        # Give each batch its own millisecond, so the order is always the same.
        clock = itertools.count(1000)
        monkeypatch.setattr(spool, "_now_ms", lambda: next(clock))
        return spool

    return make


def saved_numbers(spool):
    return [spool.load_batch(path)[0]["n"] for path in spool.list_batches_oldest_first()]


def test_saved_batch_loads_back_the_same(make_spool, tmp_path):
    spool = make_spool()
    batch = [{"message": "Привет, 世界"}, {"message": "two\nlines", "count": 2}]

    path = spool.persist_batch(batch)

    assert spool.load_batch(path) == batch
    # Only the finished file is left, no temporary one.
    assert os.listdir(tmp_path) == [os.path.basename(path)]


def test_batches_are_listed_oldest_first(make_spool):
    spool = make_spool()

    paths = [spool.persist_batch([{"n": n}]) for n in range(3)]

    assert spool.list_batches_oldest_first() == paths


def test_delete_removes_only_that_batch(make_spool):
    spool = make_spool()
    first = spool.persist_batch([{"n": 1}])
    second = spool.persist_batch([{"n": 2}])

    spool.ack_delete(first)

    assert spool.list_batches_oldest_first() == [second]


def test_deleting_a_missing_batch_does_not_crash(make_spool):
    spool = make_spool()
    path = spool.persist_batch([{"n": 1}])

    spool.ack_delete(path)
    spool.ack_delete(path)

    assert spool.list_batches_oldest_first() == []


# Each saved batch here is 8 bytes, so three of them fit exactly into 24.
@pytest.mark.parametrize(
    "limits", [{"max_spool_files": 3}, {"max_spool_bytes": 24}, {"max_spool_bytes": 31}]
)
def test_spool_stays_within_its_limits_after_every_save(make_spool, limits):
    spool = make_spool(**limits)

    for n in range(8):
        spool.persist_batch([{"n": n}])

        # The newest three stay, the oldest are dropped.
        assert saved_numbers(spool) == list(range(n + 1))[-3:]


def test_batch_that_is_too_big_by_itself_is_saved(make_spool, caplog):
    spool = make_spool(max_spool_bytes=24)
    spool.persist_batch([{"n": 1}])
    big = [{"n": 2, "message": "x" * 100}]

    path = spool.persist_batch(big)

    assert spool.list_batches_oldest_first() == [path]
    assert spool.load_batch(path) == big
    assert "bigger than the spool limit" in caplog.text


def test_batch_sent_while_making_room_is_not_counted(make_spool, monkeypatch):
    spool = make_spool(max_spool_files=3)
    for n in range(3):
        spool.persist_batch([{"n": n}])

    # The sending thread deletes the oldest batch just before the spool does.
    def already_sent(path):
        os.unlink(path)
        raise FileNotFoundError(path)

    monkeypatch.setattr(os, "remove", already_sent)
    spool.persist_batch([{"n": 3}])

    assert saved_numbers(spool) == [1, 2, 3]

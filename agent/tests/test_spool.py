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


# Each saved batch here is 8 bytes.
@pytest.mark.parametrize("limits", [{"max_spool_files": 3}, {"max_spool_bytes": 24}])
def test_going_over_a_limit_drops_the_oldest(make_spool, limits):
    spool = make_spool(**limits)

    for n in range(8):
        spool.persist_batch([{"n": n}])

    # Don't check the exact number kept, only that the newest ones stay.
    kept = saved_numbers(spool)
    assert 0 < len(kept) < 8
    assert kept == list(range(8))[-len(kept):]

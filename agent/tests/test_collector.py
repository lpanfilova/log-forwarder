from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import collector
import pytest
from position import Position

# The long line is split into three parts with the same time, as Docker does.
LOG = [
    "2026-01-01T00:00:01.100000000Z one",
    "2026-01-01T00:00:02.100000000Z two",
    "2026-01-01T00:00:02.200000000Z long-1",
    "2026-01-01T00:00:02.200000000Z long-2",
    "2026-01-01T00:00:02.200000000Z long-3",
    "2026-01-01T00:00:03.100000000Z last",
]


@pytest.fixture
def collect(monkeypatch):
    # Read LOG from a fake container that handles "since" like Docker.
    def run(start, container_id="abc"):
        def logs(stream, follow, timestamps, since=0):
            for line in LOG:
                if datetime.fromisoformat(line[:19] + "+00:00").timestamp() >= since:
                    yield f"{line}\n".encode()

        client = Mock()
        client.containers.get.return_value = SimpleNamespace(id=container_id, logs=logs)
        monkeypatch.setattr(collector.docker, "DockerClient", Mock(return_value=client))
        cfg = SimpleNamespace(run_mode="docker", target_container="demo-app")
        return list(collector.iter_events(cfg, start))

    return run


def messages(items):
    return [event["message"] for event, _ in items]


def test_without_a_position_reads_from_the_beginning(collect):
    assert messages(collect(None)) == LOG


# Includes stopping in the middle of the split long line.
@pytest.mark.parametrize("stored", range(1, len(LOG) + 1))
def test_continues_after_the_last_stored_log(collect, stored):
    position = collect(None)[stored - 1][1]

    assert messages(collect(position)) == LOG[stored:]


def test_positions_stay_right_after_a_restart(collect):
    everything = collect(None)

    # Restart in the middle of the split long line.
    after_restart = collect(everything[2][1])

    assert [p for _, p in after_restart] == [p for _, p in everything[3:]]


def test_recreated_container_is_read_from_the_beginning(collect):
    position = Position("old-id", "2026-01-01T00:00:02.200000000Z", 1)

    assert messages(collect(position, container_id="new-id")) == LOG

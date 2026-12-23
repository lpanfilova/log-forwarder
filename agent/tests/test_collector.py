from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import collector
import pytest
from docker.errors import DockerException, NotFound
from docker.utils.socket import SocketError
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


class NoMoreConnections(Exception):
    pass


def container(lines=LOG, container_id="abc", breaks_with=None):
    # A fake container that handles "since" like Docker.
    def logs(stream, follow, timestamps, since=0):
        for line in lines:
            if datetime.fromisoformat(line[:19] + "+00:00").timestamp() >= since:
                yield f"{line}\n".encode()
        if breaks_with:
            raise breaks_with

    return SimpleNamespace(id=container_id, status="running", logs=logs)


@pytest.fixture
def pauses(monkeypatch):
    # Record the pauses instead of waiting.
    seconds = []
    monkeypatch.setattr(collector.time, "sleep", seconds.append)
    return seconds


@pytest.fixture
def collect(monkeypatch, pauses):
    # Each connection is a container, or the error Docker answers with.
    def run(start, connections=None):
        client = Mock()
        client.containers.get.side_effect = [*(connections or [container()]), NoMoreConnections()]
        monkeypatch.setattr(collector.docker, "DockerClient", Mock(return_value=client))
        cfg = SimpleNamespace(run_mode="docker", target_container="demo-app")
        items = []
        with pytest.raises(NoMoreConnections):
            items.extend(collector.iter_events(cfg, start))
        return items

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

    assert messages(collect(position, [container(container_id="new-id")])) == LOG


def test_restarted_container_continues_without_duplicates(collect):
    connections = [container(LOG[:3]), container(LOG[:3]), container(LOG)]

    assert messages(collect(None, connections)) == LOG


def test_recreated_container_is_read_after_reconnecting(collect):
    new_log = ["2026-01-01T00:00:09.100000000Z new"]
    connections = [container(LOG), NotFound("gone"), container(new_log, "new-id")]

    assert messages(collect(None, connections)) == LOG + new_log


def test_waits_for_a_container_that_does_not_exist_yet(collect):
    connections = [NotFound("missing"), NotFound("missing"), container()]

    assert messages(collect(None, connections)) == LOG


@pytest.mark.parametrize(
    "error", [DockerException("broken"), ConnectionResetError(), SocketError("broken")]
)
def test_broken_connection_continues_without_duplicates(collect, error):
    connections = [container(LOG[:4], breaks_with=error), container(LOG)]

    assert messages(collect(None, connections)) == LOG


def test_pauses_grow_and_start_again_after_new_logs(collect, pauses):
    missing = NotFound("missing")

    collect(None, [missing] * 6 + [container(), missing])

    assert pauses == [1, 2, 4, 8, 10, 10, 1, 2]


def test_warns_at_once_and_then_once_a_minute(collect, pauses, caplog):
    collect(None, [NotFound("missing")] * 14)

    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    # The first warning comes at once, the second one after a minute.
    assert 60 < sum(pauses) < 120
    assert len(warnings) == 2
    assert "target_container=demo-app" in warnings[0]


def test_stops_if_docker_cannot_be_reached_at_startup(monkeypatch):
    monkeypatch.setattr(
        collector.docker, "DockerClient", Mock(side_effect=DockerException("no docker"))
    )
    cfg = SimpleNamespace(run_mode="docker", target_container="demo-app")

    with pytest.raises(DockerException, match="no docker"):
        next(collector.iter_events(cfg, None))

import queue
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests
import shipper
from position import Position, load_position

import agent

STOP = object()
TIME = "2026-01-01T00:00:00.000000000Z"


def ok(*args, **kwargs):
    response = requests.Response()
    response.status_code = 200
    return response


def wait_until(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def running_agent(tmp_path, monkeypatch):
    # Run the real agent with a fake log stream and a fake backend.
    logs = queue.Queue()
    post = Mock(side_effect=requests.exceptions.ConnectionError())
    threads = []

    def iter_events(cfg, start):
        count = 0
        while (item := logs.get()) is not STOP:
            count += 1
            yield {"message": item}, Position("id", TIME, count)

    monkeypatch.setattr(agent, "iter_events", iter_events)
    monkeypatch.setattr(agent, "SEND_PAUSE_SECONDS", 0.01)
    monkeypatch.setattr(shipper.requests, "post", post)

    def start(max_events=100, flush_seconds=0.2):
        cfg = SimpleNamespace(
            backend_url="http://backend.test",
            target_container="demo-app",
            batch_max_events=max_events,
            batch_flush_seconds=flush_seconds,
            shipper_timeout_seconds=1,
            shipper_max_attempts=1,
            shipper_backoff_initial_seconds=0,
            shipper_backoff_max_seconds=0,
            log_level="INFO",
            spool_dir=str(tmp_path),
            spool_max_files=100,
            spool_max_bytes=1_000_000,
        )
        monkeypatch.setattr(agent, "load_config", lambda: cfg)
        thread = threading.Thread(target=agent.run, daemon=True)
        thread.start()
        threads.append(thread)
        return thread

    yield SimpleNamespace(
        start=start,
        log=logs.put,
        post=post,
        position=lambda: load_position(str(tmp_path)),
        saved=lambda: len(list(tmp_path.glob("batch_*.jsonl"))),
    )

    logs.put(STOP)
    for thread in threads:
        thread.join(5)


def test_logs_are_saved_on_time_when_no_new_logs_arrive(running_agent):
    running_agent.start()
    running_agent.log("last log")

    assert wait_until(lambda: running_agent.saved() == 1)


def test_full_batch_is_saved_without_waiting(running_agent):
    running_agent.start(max_events=2, flush_seconds=60)
    running_agent.log("one")
    running_agent.log("two")

    assert wait_until(lambda: running_agent.saved() == 1)


def test_position_covers_only_saved_logs(running_agent):
    running_agent.start(max_events=2, flush_seconds=60)
    for message in ["one", "two", "not saved yet"]:
        running_agent.log(message)

    assert wait_until(running_agent.position)
    assert running_agent.position() == Position("id", TIME, 2)


def test_saved_batch_is_sent_when_the_backend_is_back(running_agent):
    running_agent.start()
    running_agent.log("last log")
    assert wait_until(lambda: running_agent.saved() == 1 and running_agent.post.called)

    running_agent.post.side_effect = ok

    assert wait_until(lambda: running_agent.saved() == 0)
    assert running_agent.post.call_args.kwargs["json"] == {"events": [{"message": "last log"}]}


def test_slow_backend_does_not_delay_saving(running_agent):
    backend_answers = threading.Event()

    def slow(*args, **kwargs):
        backend_answers.wait(10)
        return ok()

    running_agent.post.side_effect = slow
    running_agent.start()
    try:
        running_agent.log("one")
        assert wait_until(lambda: running_agent.post.called)
        running_agent.log("two")
        assert wait_until(lambda: running_agent.saved() == 2)
    finally:
        backend_answers.set()


def test_sending_goes_on_after_an_unexpected_error(running_agent):
    running_agent.post.side_effect = [RuntimeError("unexpected"), ok()]
    running_agent.start()
    running_agent.log("one")

    assert wait_until(lambda: running_agent.post.call_count == 2 and running_agent.saved() == 0)


def test_agent_stops_when_the_log_stream_ends(running_agent):
    thread = running_agent.start()
    running_agent.log(STOP)

    thread.join(5)
    assert not thread.is_alive()


def test_reading_error_reaches_the_main_loop(monkeypatch):
    def broken(cfg, start):
        raise ValueError("cannot read logs")
        yield

    monkeypatch.setattr(agent, "iter_events", broken)
    events = queue.Queue()

    agent.read_events(None, events, None)

    with pytest.raises(ValueError, match="cannot read logs"):
        agent.save_batches(None, events, spool=None)

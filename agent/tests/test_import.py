import importlib
from pathlib import Path

import prometheus_client

SRC = Path(__file__).resolve().parents[1] / "src"


def test_agent_imports(monkeypatch):
    # Importing the agent starts the metrics server, so replace it with a fake.
    ports = []
    monkeypatch.setattr(prometheus_client, "start_http_server", ports.append)
    monkeypatch.syspath_prepend(SRC)

    agent = importlib.import_module("agent")

    assert callable(agent.run)
    assert ports == [9000]

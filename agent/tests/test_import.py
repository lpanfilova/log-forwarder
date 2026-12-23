import prometheus_client

import agent


def test_agent_imports():
    assert callable(agent.run)
    # conftest.py replaces the real metrics server with a fake.
    prometheus_client.start_http_server.assert_called_once_with(9000)

from unittest.mock import Mock

import pytest
import requests
import shipper
from shipper import SendResult, is_retryable_exception, send_with_retry


def response(status_code):
    result = requests.Response()
    result.status_code = status_code
    return result


def http_error(status_code):
    return requests.exceptions.HTTPError(response=response(status_code))


@pytest.fixture
def send(monkeypatch):
    # Send one batch with fake backend answers, no network and no waiting.
    def run(answers, max_attempts=3):
        post = Mock(side_effect=answers)
        monkeypatch.setattr(shipper.requests, "post", post)
        monkeypatch.setattr(shipper.time, "sleep", Mock())
        result = send_with_retry(
            server_url="http://backend.test",
            batch=[{"n": 1}],
            timeout_seconds=1,
            max_attempts=max_attempts,
            backoff_initial=1,
            backoff_max=1,
        )
        return result, post.call_count

    return run


@pytest.mark.parametrize(
    "error", [requests.exceptions.Timeout(), requests.exceptions.ConnectionError()]
)
def test_network_errors_are_retried(error):
    assert is_retryable_exception(error) is True


# 418 stands for any code the agent doesn't list.
@pytest.mark.parametrize("status_code", [429, 500, 502, 503, 504, 418])
def test_these_status_codes_are_retried(status_code):
    assert is_retryable_exception(http_error(status_code)) is True


@pytest.mark.parametrize("status_code", [400, 401, 403, 404, 422])
def test_these_status_codes_are_not_retried(status_code):
    assert is_retryable_exception(http_error(status_code)) is False


def test_error_without_status_code_is_not_retried():
    assert is_retryable_exception(requests.exceptions.RequestException()) is False


def test_sending_stops_after_a_success(send):
    assert send([response(503), response(200)]) == (SendResult.DELIVERED, 2)


def test_sending_stops_after_an_error_that_is_not_retried(send):
    answers = [response(400), response(200)]
    assert send(answers) == (SendResult.FAILED_NON_RETRYABLE, 1)


def test_sending_stops_when_attempts_run_out(send):
    answers = [response(503)] * 5
    assert send(answers, max_attempts=3) == (SendResult.FAILED_RETRYABLE, 3)

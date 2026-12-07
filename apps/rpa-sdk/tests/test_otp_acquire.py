import threading

import pytest
import requests

from rpa_sdk import OtpClient, OtpError


class Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr("rpa_sdk.otp.time.monotonic", lambda: clock.now)
    monkeypatch.setattr("rpa_sdk.otp.time.sleep", clock.sleep)
    return clock


class Transport:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def respond(self, method, path, body=None):
        self.calls.append((method, path, body))
        response = next(self.responses)
        if isinstance(response, BaseException):
            raise response
        return response() if callable(response) else response

    def post(self, path, payload):
        return self.respond("POST", path, payload)

    def get(self, path):
        return self.respond("GET", path)

    def delete(self, path):
        return self.respond("DELETE", path)


CREATED = (201, {"sessionId": "session-a", "channelId": "channel-a"})
BUSY = (409, {"code": "CHANNEL_BUSY"})


def test_busy_waits_before_caller_sends_and_consumes_without_duplicate_close(clock):
    transport = Transport([
        BUSY, (409, {"code": "PHONE_BUSY"}), CREATED,
        (200, {"content": "验证码 123456"}),
    ])
    sent = []
    with OtpClient(transport).acquire(channel="channel-a", retry_interval=2) as session:
        sent.append(clock.now)
        assert session.wait_code(timeout=20) == "123456"
    assert sent == [4]
    assert [c[0] for c in transport.calls] == ["POST", "POST", "POST", "GET"]
    bodies = [c[2] for c in transport.calls[:3]]
    assert bodies[0] == bodies[1] == bodies[2]
    assert bodies[0]["requestId"]


def test_acquire_budget_exhaustion_never_enters_send_block(clock):
    from rpa_sdk import OtpAcquireTimeout, OtpTimeout

    transport = Transport([BUSY] * 3)
    with pytest.raises(OtpAcquireTimeout, match="OTP_ACQUIRE_TIMEOUT") as error:
        with OtpClient(transport).acquire(channel="channel-a", acquire_timeout=5, retry_interval=2):
            pytest.fail("must not send a code without owning a Session")
    assert isinstance(error.value, OtpTimeout)
    assert clock.now == 5
    assert clock.sleeps == [2, 2, 1]
    assert len(transport.calls) == 3


def test_zero_budget_permits_one_immediate_attempt(clock):
    transport = Transport([CREATED, (204, {})])
    with OtpClient(transport).acquire(channel="channel-a", acquire_timeout=0):
        pass
    assert [c[0] for c in transport.calls] == ["POST", "DELETE"]


def test_zero_budget_busy_fails_without_sleeping(clock):
    from rpa_sdk import OtpAcquireTimeout

    transport = Transport([BUSY])
    with pytest.raises(OtpAcquireTimeout):
        with OtpClient(transport).acquire(channel="channel-a", acquire_timeout=0):
            pytest.fail("busy")
    assert clock.sleeps == []


def test_send_failure_closes_session_and_preserves_original_error(clock):
    transport = Transport([CREATED, requests.ConnectionError("close failed")])
    with pytest.raises(ValueError, match="send failed") as error:
        with OtpClient(transport).acquire(channel="channel-a"):
            raise ValueError("send failed")
    assert transport.calls[-1][0] == "DELETE"
    assert any("Session" in note for note in error.value.__notes__)


def test_cleanup_failure_without_body_error_is_reported(clock):
    transport = Transport([CREATED, (500, {"code": "CLOSE_FAILED"})])
    with pytest.raises(OtpError, match="CLOSE_FAILED"):
        with OtpClient(transport).acquire(channel="channel-a"):
            pass


@pytest.mark.parametrize("response", [(404, {"code": "CHANNEL_NOT_FOUND"}), requests.ConnectionError("offline")])
def test_non_busy_failures_are_not_retried(clock, response):
    transport = Transport([response])
    with pytest.raises((OtpError, requests.ConnectionError)):
        with OtpClient(transport).acquire(channel="channel-a"):
            pytest.fail("request failed")
    assert len(transport.calls) == 1
    assert clock.sleeps == []


def test_cancellation_before_acquire_does_not_make_requests(clock):
    from rpa_sdk import OtpCancelled

    transport = Transport([])
    with pytest.raises(OtpCancelled, match="OTP_CANCELLED"):
        with OtpClient(transport).acquire(channel="channel-a", cancelled=lambda: True):
            pytest.fail("cancelled")
    assert transport.calls == []


def test_cancellation_interrupts_busy_wait(clock):
    from rpa_sdk import OtpCancelled

    transport = Transport([BUSY])
    with pytest.raises(OtpCancelled):
        with OtpClient(transport).acquire(
            channel="channel-a", retry_interval=10, cancelled=lambda: clock.now >= 0.2
        ):
            pytest.fail("cancelled")
    assert clock.now <= 0.3
    assert len(transport.calls) == 1


def test_cancellation_after_acquisition_releases_before_send(clock):
    from rpa_sdk import OtpCancelled

    stop = threading.Event()
    def acquired():
        stop.set()
        return CREATED
    transport = Transport([acquired, (204, {})])
    with pytest.raises(OtpCancelled):
        with OtpClient(transport).acquire(channel="channel-a", cancelled=stop.is_set):
            pytest.fail("must not send after cancellation")
    assert [c[0] for c in transport.calls] == ["POST", "DELETE"]


def test_cancellation_is_inherited_by_wait_code(clock):
    from rpa_sdk import OtpCancelled

    transport = Transport([CREATED, (408, {"code": "OTP_TIMEOUT"}), (204, {})])
    with pytest.raises(OtpCancelled):
        with OtpClient(transport).acquire(channel="channel-a", cancelled=lambda: clock.now >= 0.2) as session:
            session.wait_code()
    assert [c[0] for c in transport.calls] == ["POST", "GET", "DELETE"]


def test_wait_transport_error_releases_session(clock):
    transport = Transport([CREATED, requests.ConnectionError("wait failed"), (204, {})])
    with pytest.raises(requests.ConnectionError, match="wait failed"):
        with OtpClient(transport).acquire(channel="channel-a") as session:
            session.wait_code()
    assert [c[0] for c in transport.calls] == ["POST", "GET", "DELETE"]


def test_wait_budget_override_times_out_and_closes_once(clock):
    from rpa_sdk import OtpTimeout

    transport = Transport([CREATED, (408, {}), (408, {}), (204, {})])
    with pytest.raises(OtpTimeout):
        with OtpClient(transport).acquire(channel="channel-a") as session:
            session.wait_code(timeout=1)
    assert clock.now == 1
    assert [c[0] for c in transport.calls] == ["POST", "GET", "GET", "DELETE"]


def test_late_acquire_response_is_released_without_sending(clock):
    from rpa_sdk import OtpAcquireTimeout

    def late():
        clock.now = 5
        return CREATED
    transport = Transport([late, (204, {})])
    with pytest.raises(OtpAcquireTimeout):
        with OtpClient(transport).acquire(channel="channel-a", acquire_timeout=2):
            pytest.fail("budget expired during request")
    assert transport.calls[-1][0] == "DELETE"


def test_each_acquire_generates_a_separate_idempotency_key(clock):
    transport = Transport([CREATED, (204, {}), CREATED, (204, {})])
    client = OtpClient(transport)
    for _ in range(2):
        with client.acquire(channel="channel-a"):
            pass
    assert transport.calls[0][2]["requestId"] != transport.calls[2][2]["requestId"]


def test_shared_login_helper_sends_once_after_ownership(clock):
    transport=Transport([BUSY,CREATED,(200,{'content':'验证码 654321'})])
    sent=[]
    code=OtpClient(transport).send_and_wait_code(channel='channel-a',send_code=lambda:sent.append(clock.now),timeout_seconds=30)
    assert code=='654321'
    assert sent==[1]


@pytest.mark.parametrize("kwargs", [
    {"acquire_timeout": -1}, {"acquire_timeout": float("inf")},
    {"retry_interval": 0}, {"retry_interval": float("nan")},
    {"timeout_seconds": 0}, {"timeout_seconds": 601}, {"timeout_seconds": True},
])
def test_invalid_acquire_options_do_not_contact_server(clock, kwargs):
    transport = Transport([])
    with pytest.raises(ValueError):
        with OtpClient(transport).acquire(channel="channel-a", **kwargs):
            pass
    assert transport.calls == []

import pytest

from rpa_sdk.otp import (
    OtpChannelBusy,
    OtpClient,
    OtpPhoneBusy,
    OtpSessionExpired,
    OtpTimeout,
    RequestsTransport,
    extract_code,
)


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, path, payload):
        self.calls.append(("POST", path, payload))
        return self.responses.pop(0)

    def get(self, path):
        self.calls.append(("GET", path))
        return self.responses.pop(0)

    def delete(self, path):
        self.calls.append(("DELETE", path))
        return self.responses.pop(0)


def test_open_session_then_wait_code():
    transport = FakeTransport([
        (201, {"sessionId": "session-1", "channelId": "ch-1"}),
        (200, {"messageId": "msg-1", "content": "【拼多多】验证码：609992，拼多多管理后台登录。"}),
    ])

    session = OtpClient(transport).open_session(channel="ch-1", timeout_seconds=0)
    assert session.wait_code() == "609992"
    assert transport.calls[0][2]["channelId"] == "ch-1"


def test_extract_code_from_complete_sms_body():
    assert extract_code("【抖店】验证码 445159，用于手机验证码 5分钟有效") == "445159"


def test_requests_transport_calls_configured_otp_api():
    class Response:
        status_code = 201
        def json(self):
            return {"sessionId": "session-1"}

    class Session:
        def __init__(self):
            self.call = None
        def post(self, url, **kwargs):
            self.call = (url, kwargs)
            return Response()

    http = Session()
    status, payload = RequestsTransport("http://127.0.0.1:8000/", session=http).post("/api/v1/otp/sessions", {"channelId": "ch-1"})

    assert (status, payload) == (201, {"sessionId": "session-1"})
    assert http.call == ("http://127.0.0.1:8000/api/v1/otp/sessions", {"json": {"channelId": "ch-1"}, "timeout": 130})


def test_channel_busy_is_stable_sdk_error():
    transport = FakeTransport([(409, {"code": "CHANNEL_BUSY"})])

    with pytest.raises(OtpChannelBusy):
        OtpClient(transport).open_session(channel="ch-1")


def test_wait_timeout_is_stable_sdk_error():
    transport = FakeTransport([
        (201, {"sessionId": "session-1", "channelId": "ch-1"}),
        (408, {"code": "OTP_TIMEOUT"}),
        (204, {}),
    ])

    session = OtpClient(transport).open_session(channel="ch-1", timeout_seconds=0)
    with pytest.raises(OtpTimeout):
        session.wait_code()
    assert transport.calls[-1] == ("DELETE", "/api/v1/otp/sessions/session-1")


def test_wait_code_polls_until_sms_arrives(monkeypatch):
    transport = FakeTransport([
        (201, {"sessionId": "session-1", "channelId": "ch-1"}),
        (408, {"code": "OTP_TIMEOUT"}),
        (200, {"messageId": "msg-1", "content": "【抖店】验证码 445159，用于登录"}),
    ])
    monkeypatch.setattr("rpa_sdk.otp.time.sleep", lambda _: None)

    session = OtpClient(transport).open_session(channel="ch-1", timeout_seconds=1)

    assert session.wait_code() == "445159"
    assert [call[0] for call in transport.calls] == ["POST", "GET", "GET"]


def test_create_queue_sends_message_ttl_minutes():
    transport = FakeTransport([(201, {
        "queueId": "queue-1", "queueName": "登录验证码", "consumeOrder": "FIFO",
        "remark": "", "messageTtlMinutes": 15,
    })])

    queue = OtpClient(transport).create_queue(name="登录验证码", message_ttl_minutes=15)

    assert queue.message_ttl_minutes == 15
    assert transport.calls[0][2]["messageTtlMinutes"] == 15


def test_close_session_calls_release_endpoint_once():
    transport = FakeTransport([
        (201, {"sessionId": "session-1", "channelId": "ch-1"}),
        (204, {}),
    ])
    session = OtpClient(transport).open_session(channel="ch-1")

    session.close()
    session.close()

    assert transport.calls == [
        (
            "POST",
            "/api/v1/otp/sessions",
            {"channelId": "ch-1", "executionId": "current", "timeoutSeconds": 120},
        ),
        ("DELETE", "/api/v1/otp/sessions/session-1"),
    ]


def test_wait_timeout_releases_session():
    transport = FakeTransport([
        (201, {"sessionId": "session-1", "channelId": "ch-1"}),
        (408, {"code": "OTP_TIMEOUT"}),
        (204, {}),
    ])
    session = OtpClient(transport).open_session(channel="ch-1", timeout_seconds=0)

    with pytest.raises(OtpTimeout):
        session.wait_code()

    assert transport.calls[-1] == ("DELETE", "/api/v1/otp/sessions/session-1")


def test_phone_busy_is_stable_sdk_error_without_sending_code():
    transport = FakeTransport([(409, {"code": "PHONE_BUSY"})])

    with pytest.raises(OtpPhoneBusy, match="PHONE_BUSY"):
        OtpClient(transport).open_session(channel="ch-1")

    # Only the session request was made; no wait/consume/send flow is triggered.
    assert transport.calls == [
        ("POST", "/api/v1/otp/sessions", {"channelId": "ch-1", "executionId": "current", "timeoutSeconds": 120}),
    ]


def test_channel_busy_remains_compatible():
    transport = FakeTransport([(409, {"code": "CHANNEL_BUSY"})])

    with pytest.raises(OtpChannelBusy, match="CHANNEL_BUSY"):
        OtpClient(transport).open_session(channel="ch-1")


def test_session_expiry_stops_polling_and_is_stable_error():
    transport = FakeTransport([
        (201, {"sessionId": "session-1", "channelId": "ch-1"}),
        (410, {"code": "OTP_SESSION_EXPIRED"}),
    ])
    session = OtpClient(transport).open_session(channel="ch-1")

    with pytest.raises(OtpSessionExpired, match="OTP_SESSION_EXPIRED"):
        session.wait_code()

    # Server already released locks; SDK must not keep polling or re-close.
    assert [call[0] for call in transport.calls] == ["POST", "GET"]


def test_open_session_sends_timeout_seconds_to_server():
    transport = FakeTransport([(201, {"sessionId": "session-1", "channelId": "ch-1"})])

    session = OtpClient(transport).open_session(channel="ch-1", timeout_seconds=45)

    assert session.timeout_seconds == 45
    assert transport.calls[0][2]["timeoutSeconds"] == 45


def test_open_session_sends_execution_and_request_id():
    transport = FakeTransport([(201, {"sessionId": "session-1", "channelId": "ch-1"})])

    OtpClient(transport).open_session(channel="ch-1", execution_id="exec-9", request_id="req-9")

    body = transport.calls[0][2]
    assert body["executionId"] == "exec-9"
    assert body["requestId"] == "req-9"


def test_open_session_omits_request_id_when_not_provided():
    transport = FakeTransport([(201, {"sessionId": "session-1", "channelId": "ch-1"})])

    OtpClient(transport).open_session(channel="ch-1")

    assert "requestId" not in transport.calls[0][2]


def test_phone_busy_and_session_expired_are_exported():
    from rpa_sdk import OtpPhoneBusy as ExportedPhoneBusy, OtpSessionExpired as ExportedExpired

    assert ExportedPhoneBusy is OtpPhoneBusy
    assert ExportedExpired is OtpSessionExpired

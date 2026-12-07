import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parents[3] / "rpa-sdk" / "src"))

from rpa_sdk.otp import OtpClient


class ApiTransport:
    def __init__(self, client: TestClient):
        self.client = client

    def post(self, path, payload):
        response = self.client.post(path, json=payload)
        return response.status_code, response.json()

    def get(self, path):
        response = self.client.get(path)
        return response.status_code, response.json()

    def delete(self, path):
        response = self.client.delete(path)
        return response.status_code, {} if response.status_code == 204 else response.json()


def test_android_to_sdk_otp_flow(client: TestClient):
    channel = client.post(
        "/api/v1/otp/channels",
        json={
            "phoneNumber": "+8613800138000",
            "queueId": "queue-1",
            "senderPattern": "拼多多",
            "keywordPatterns": ["验证码", "拼多多管理后台"],
            "codeRegex": r"(?<!\d)\d{6}(?!\d)",
            "ttlSeconds": 600,
        },
    ).json()["channelId"]

    sdk = OtpClient(ApiTransport(client))
    session = sdk.open_session(channel=channel)

    uploaded = client.post(
        "/api/v1/otp/devices/android-1/messages",
        json={
            "idempotencyKey": "android-1:sms-1",
            "channelId": channel,
            "sender": "拼多多",
            "body": "【拼多多】验证码：609992，拼多多管理后台登录。",
        },
    )
    assert uploaded.status_code == 201
    assert session.wait_code() == "609992"


def test_sdk_acquire_waits_for_phone_owner_before_send(client, monkeypatch):
    """Two channels sharing a phone serialize the send-code action via acquire."""
    import pytest
    from rpa_sdk import OtpPhoneBusy

    channels = [client.post("/api/v1/otp/channels", json={
        "phoneNumber": "+8613800138000", "queueId": f"queue-{index}",
        "senderPattern": "拼多多", "keywordPatterns": ["验证码"], "ttlSeconds": 600,
    }).json()["channelId"] for index in range(2)]
    sdk = OtpClient(ApiTransport(client))
    owner = sdk.open_session(channel=channels[0], execution_id="flow-a")
    sent = []
    pauses = []

    def release_owner(seconds):
        assert not sent  # Flow B must not send while A owns the phone.
        pauses.append(seconds)
        owner.close()

    monkeypatch.setattr("rpa_sdk.otp.time.sleep", release_owner)
    with sdk.acquire(channel=channels[1], execution_id="flow-b") as session:
        assert pauses == [1]
        # B acquired the phone; neither channel may be used by a third flow now.
        with pytest.raises(OtpPhoneBusy):
            sdk.open_session(channel=channels[0], execution_id="flow-c")
        sent.append("send-code")
        response = client.post("/api/v1/otp/devices/android-1/messages", json={
            "idempotencyKey": "flow-b-sms", "channelId": channels[1],
            "sender": "拼多多", "body": "验证码 654321",
        })
        assert response.status_code == 201
        assert session.wait_code() == "654321"
    # Consumption released both the phone and channel, without an extra DELETE.
    with sdk.acquire(channel=channels[0], acquire_timeout=0, execution_id="flow-c"):
        pass
    assert sent == ["send-code"]


def test_sdk_acquire_releases_phone_when_send_code_fails(client):
    import pytest

    channel = client.post("/api/v1/otp/channels", json={
        "phoneNumber": "+8613800138000", "queueId": "queue-failure",
        "senderPattern": "拼多多", "keywordPatterns": ["验证码"], "ttlSeconds": 600,
    }).json()["channelId"]
    sdk = OtpClient(ApiTransport(client))
    with pytest.raises(ValueError, match="send failed"):
        with sdk.acquire(channel=channel, execution_id="flow-a"):
            raise ValueError("send failed")
    with sdk.acquire(channel=channel, acquire_timeout=0, execution_id="flow-b"):
        pass

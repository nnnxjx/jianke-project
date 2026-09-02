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

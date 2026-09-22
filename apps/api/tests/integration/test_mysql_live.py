import os

import pymysql
import pytest
from fastapi.testclient import TestClient

from app.db import repository_from_env
from app.main import create_app


@pytest.mark.skipif(os.getenv("RPA_RUN_MYSQL_LIVE") != "1", reason="live MySQL test disabled")
def test_live_mysql_otp_round_trip() -> None:
    repository = repository_from_env()
    client = TestClient(create_app(repository))
    device_id = "device-live-test"
    execution_id = "execution-live-test"
    channel_id = None
    try:
        channel = client.post(
            "/api/v1/otp/channels",
            json={
                "phoneNumber": "+8613900000001",
                "queueId": "queue-live-test",
                "senderPattern": "拼多多",
                "keywordPatterns": ["验证码", "拼多多管理后台"],
                "codeRegex": r"(?<!\d)\d{6}(?!\d)",
                "ttlSeconds": 600,
            },
        )
        assert channel.status_code == 201
        channel_id = channel.json()["channelId"]

        session = client.post(
            "/api/v1/otp/sessions",
            json={"channelId": channel_id, "executionId": execution_id, "timeoutSeconds": 120},
        )
        assert session.status_code == 201

        message = client.post(
            f"/api/v1/otp/devices/{device_id}/messages",
            json={
                "idempotencyKey": f"{device_id}:sms-1",
                "channelId": channel_id,
                "sender": "拼多多",
                "body": "验证码：609992 拼多多管理后台",
            },
        )
        assert message.status_code == 201
        code = client.get(f"/api/v1/otp/sessions/{session.json()['sessionId']}/code")
        assert code.status_code == 200
        # The API returns the matched message payload; the SDK extracts the
        # six-digit OTP from `content` for callers.
        assert "609992" in code.json()["content"]
    finally:
        settings = repository.engine.url
        connection = pymysql.connect(
            host=settings.host,
            port=settings.port or 3306,
            user=settings.username,
            password=settings.password,
            database=settings.database,
        )
        cursor = connection.cursor()
        cursor.execute("DELETE FROM otp_message WHERE device_id=%s", (device_id,))
        cursor.execute("DELETE FROM otp_active_session WHERE channel_id=%s", (channel_id,))
        cursor.execute("DELETE FROM otp_session WHERE execution_id=%s", (execution_id,))
        if channel_id:
            cursor.execute("DELETE FROM otp_channel WHERE id=%s", (channel_id,))
        connection.commit()
        connection.close()

from fastapi.testclient import TestClient

def _channel(client: TestClient) -> str:
    response = client.post(
        "/api/v1/otp/channels",
        json={
            "phoneNumber": "+8613800138000",
            "queueId": "queue-1",
            "senderPattern": "拼多多",
            "keywordPatterns": ["验证码", "拼多多管理后台"],
            "codeRegex": r"(?<!\d)\d{6}(?!\d)",
            "ttlSeconds": 600,
        },
    )
    assert response.status_code == 201
    return response.json()["channelId"]


def test_open_session_then_consume_message_once(client: TestClient) -> None:
    channel_id = _channel(client)

    session = client.post(
        "/api/v1/otp/sessions",
        json={"channelId": channel_id, "executionId": "exec-1", "timeoutSeconds": 120},
    )
    assert session.status_code == 201
    session_id = session.json()["sessionId"]

    uploaded = client.post(
        "/api/v1/otp/devices/device-1/messages",
        json={
            "idempotencyKey": "device-1:message-1",
            "channelId": channel_id,
            "sender": "拼多多",
            "body": "【拼多多】验证码：609992，拼多多管理后台登录。",
        },
    )
    assert uploaded.status_code == 201
    message_id = uploaded.json()["messageId"]

    waited = client.get(f"/api/v1/otp/sessions/{session_id}/code")
    assert waited.status_code == 200
    assert waited.json()["content"] == "【拼多多】验证码：609992，拼多多管理后台登录。"
    assert "code" not in waited.json()

    consumed_again = client.post(f"/api/v1/otp/messages/{message_id}/consume")
    assert consumed_again.status_code == 409
    assert consumed_again.json()["code"] == "OTP_ALREADY_CONSUMED"


def test_second_session_on_same_channel_returns_channel_busy(client: TestClient) -> None:
    channel_id = _channel(client)

    first = client.post(
        "/api/v1/otp/sessions",
        json={"channelId": channel_id, "executionId": "exec-1", "timeoutSeconds": 120},
    )
    assert first.status_code == 201

    second = client.post(
        "/api/v1/otp/sessions",
        json={"channelId": channel_id, "executionId": "exec-2", "timeoutSeconds": 120},
    )
    assert second.status_code == 409
    assert second.json()["code"] == "CHANNEL_BUSY"


def test_close_session_releases_channel(client: TestClient) -> None:
    channel_id = _channel(client)
    first = client.post(
        "/api/v1/otp/sessions",
        json={"channelId": channel_id, "executionId": "exec-1", "timeoutSeconds": 120},
    )
    assert first.status_code == 201

    closed = client.delete(f"/api/v1/otp/sessions/{first.json()['sessionId']}")

    assert closed.status_code == 204
    reopened = client.post(
        "/api/v1/otp/sessions",
        json={"channelId": channel_id, "executionId": "exec-2", "timeoutSeconds": 120},
    )
    assert reopened.status_code == 201


def test_android_message_upload_is_idempotent(client: TestClient) -> None:
    channel_id = _channel(client)
    payload = {
        "idempotencyKey": "device-1:message-1",
        "channelId": channel_id,
        "sender": "拼多多",
        "body": "【拼多多】验证码：609992，拼多多管理后台登录。",
    }

    first = client.post("/api/v1/otp/devices/device-1/messages", json=payload)
    duplicate = client.post("/api/v1/otp/devices/device-1/messages", json=payload)

    assert first.status_code == 201
    assert duplicate.status_code == 200
    assert duplicate.json()["messageId"] == first.json()["messageId"]

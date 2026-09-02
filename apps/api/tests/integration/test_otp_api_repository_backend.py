from fastapi.testclient import TestClient


def test_api_contract_works_with_sql_repository(client: TestClient) -> None:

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
    )
    assert channel.status_code == 201
    channel_id = channel.json()["channelId"]

    session = client.post(
        "/api/v1/otp/sessions",
        json={"channelId": channel_id, "executionId": "exec-1", "timeoutSeconds": 120},
    )
    assert session.status_code == 201

    upload = client.post(
        "/api/v1/otp/devices/device-1/messages",
        json={
            "idempotencyKey": "device-1:sms-1",
            "channelId": channel_id,
            "sender": "拼多多",
            "body": "【拼多多】验证码：609992，拼多多管理后台登录。",
        },
    )
    assert upload.status_code == 201
    code = client.get(f"/api/v1/otp/sessions/{session.json()['sessionId']}/code")
    assert code.status_code == 200
    assert code.json()["content"] == "【拼多多】验证码：609992，拼多多管理后台登录。"
    assert "code" not in code.json()

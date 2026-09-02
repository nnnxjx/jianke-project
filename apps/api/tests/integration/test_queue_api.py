from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import update

from app.otp.repository import OtpRepository
from app.otp.schema import otp_message


def test_queue_list_detail_and_paginated_messages(client: TestClient) -> None:
    created = client.post("/api/v1/otp/queues", json={
        "queueName": "拼多多验证码",
        "consumeOrder": "FIFO",
        "remark": "生产登录验证码",
        "messageTtlMinutes": 30,
    })
    assert created.status_code == 201
    queue_id = created.json()["queueId"]

    channel = client.post("/api/v1/otp/channels", json={
        "phoneNumber": "+8613800138000", "queueId": queue_id, "senderPattern": "拼多多",
        "keywordPatterns": ["验证码"], "codeRegex": r"\d{6}", "ttlSeconds": 600,
    }).json()["channelId"]
    client.post("/api/v1/otp/devices/device-1/messages", json={
        "idempotencyKey": "msg-1", "channelId": channel, "sender": "拼多多",
        "body": "验证码 609992",
    })

    listing = client.get("/api/v1/otp/queues").json()["items"]
    assert listing[0]["queueName"] == "拼多多验证码"
    assert listing[0]["pendingCount"] == 1
    detail = client.get(f"/api/v1/otp/queues/{queue_id}").json()
    assert detail["consumeOrder"] == "FIFO"
    messages = client.get(f"/api/v1/otp/queues/{queue_id}/messages?page=1&pageSize=10").json()
    assert messages["total"] == 1
    assert messages["items"][0]["content"] == "验证码 609992"
    assert messages["items"][0]["expiresAt"] is not None


def test_queue_messages_are_listed_newest_first(client: TestClient) -> None:
    queue_id = client.post("/api/v1/otp/queues", json={"queueName": "倒序消息队列"}).json()["queueId"]
    channel_id = client.post("/api/v1/otp/channels", json={
        "phoneNumber": "+8613800138000", "queueId": queue_id,
        "senderPattern": "抖店", "keywordPatterns": ["验证码"], "ttlSeconds": 600,
    }).json()["channelId"]
    for index in (1, 2):
        response = client.post("/api/v1/otp/devices/device-1/messages", json={
            "idempotencyKey": f"newest-first-{index}", "channelId": channel_id,
            "sender": "抖店", "body": f"验证码消息 {index}",
        })
        assert response.status_code == 201

    messages = client.get(f"/api/v1/otp/queues/{queue_id}/messages?page=1&pageSize=10").json()

    assert [item["content"] for item in messages["items"]] == ["验证码消息 2", "验证码消息 1"]


def test_message_ttl_expires_message_but_queue_remains_active(
    client: TestClient,
    repository: OtpRepository,
) -> None:
    queue_id = client.post("/api/v1/otp/queues", json={
        "queueName": "短 TTL 队列",
        "messageTtlMinutes": 1,
    }).json()["queueId"]
    channel_id = client.post("/api/v1/otp/channels", json={
        "phoneNumber": "+8613800138000", "queueId": queue_id, "senderPattern": "测试",
        "keywordPatterns": ["验证码"], "codeRegex": r"\d{6}", "ttlSeconds": 60,
    }).json()["channelId"]
    response = client.post("/api/v1/otp/devices/device-1/messages", json={
        "idempotencyKey": "msg-1", "channelId": channel_id, "sender": "测试", "body": "验证码 123456",
    })
    assert response.status_code == 201
    message_id = response.json()["messageId"]
    expired_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
    with repository.engine.begin() as connection:
        connection.execute(
            update(otp_message)
            .where(otp_message.c.id == message_id)
            .values(expires_at=expired_at)
        )
    expired = client.post(f"/api/v1/otp/messages/{message_id}/consume")
    assert expired.status_code == 410
    assert expired.json()["code"] == "OTP_EXPIRED"
    messages = client.get(f"/api/v1/otp/queues/{queue_id}/messages?page=1&pageSize=10").json()
    assert messages["items"][0]["status"] == "EXPIRED"
    detail = client.get(f"/api/v1/otp/queues/{queue_id}").json()
    assert detail["status"] == "ACTIVE"
    assert detail["messageTtlMinutes"] == 1


def test_queue_search_is_handled_by_server(client: TestClient) -> None:
    created = client.post("/api/v1/otp/queues", json={"queueName": "拼多多验证码", "remark": "生产环境"})
    client.post("/api/v1/otp/queues", json={"queueName": "京东验证码", "remark": "测试环境"})

    queue_id = created.json()["queueId"]
    assert queue_id.startswith("queue-")
    assert len(queue_id) == len("queue-") + 32
    result = client.get("/api/v1/otp/queues", params={"keyword": queue_id})

    assert result.status_code == 200
    assert [item["queueName"] for item in result.json()["items"]] == ["拼多多验证码"]
    assert client.get("/api/v1/otp/queues", params={"keyword": "生产环境"}).json()["items"] == []


def test_queue_name_must_be_unique_on_create_and_update(client: TestClient) -> None:
    first = client.post("/api/v1/otp/queues", json={"queueName": "验证码队列"})
    second = client.post("/api/v1/otp/queues", json={"queueName": " 验证码队列 "})

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json() == {"code": "QUEUE_NAME_EXISTS"}

    other = client.post("/api/v1/otp/queues", json={"queueName": "其他队列"}).json()
    conflict = client.patch(
        f"/api/v1/otp/queues/{other['queueId']}",
        json={"queueName": "验证码队列", "consumeOrder": "FIFO", "messageTtlMinutes": 5, "remark": ""},
    )

    assert conflict.status_code == 409
    assert conflict.json() == {"code": "QUEUE_NAME_EXISTS"}
    assert client.get(f"/api/v1/otp/queues/{other['queueId']}").json()["queueName"] == "其他队列"

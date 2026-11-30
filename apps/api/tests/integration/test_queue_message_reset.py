"""队列消息一键重置：仅 AVAILABLE → CONSUMED，其它状态与数据保持不变。"""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.otp.repository import OtpRepository
from app.otp.schema import otp_message


def _create_queue_with_channel(client: TestClient, name: str = "重置测试队列") -> tuple[str, str]:
    queue_id = client.post("/api/v1/otp/queues", json={"queueName": name}).json()["queueId"]
    channel_id = client.post("/api/v1/otp/channels", json={
        "phoneNumber": "+8613800138000",
        "queueId": queue_id,
        "senderPattern": ".*",
        "keywordPatterns": ["验证码"],
        "ttlSeconds": 600,
    }).json()["channelId"]
    return queue_id, channel_id


def _ingest(client: TestClient, channel_id: str, key: str, body: str) -> str:
    response = client.post("/api/v1/otp/devices/device-1/messages", json={
        "idempotencyKey": key, "channelId": channel_id, "sender": "快手科技", "body": body,
    })
    assert response.status_code == 201
    return response.json()["messageId"]


def _status_of(repository: OtpRepository, message_id: str) -> str:
    with repository.engine.begin() as connection:
        return connection.execute(
            select(otp_message.c.status).where(otp_message.c.id == message_id)
        ).scalar_one()


def test_reset_marks_only_available_messages_consumed(client: TestClient, repository: OtpRepository) -> None:
    queue_id, channel_id = _create_queue_with_channel(client)
    available_ids = [_ingest(client, channel_id, f"available-{index}", f"验证码 10000{index}") for index in (1, 2)]
    expired_id = _ingest(client, channel_id, "expired-1", "验证码 200001")
    consumed_id = _ingest(client, channel_id, "consumed-1", "验证码 300001")

    past = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=1)
    with repository.engine.begin() as connection:
        connection.execute(
            update(otp_message).where(otp_message.c.id == expired_id).values(status="EXPIRED", expires_at=past)
        )
        connection.execute(
            update(otp_message).where(otp_message.c.id == consumed_id).values(
                status="CONSUMED", consumed_at=past, consumer="exec-real"
            )
        )

    response = client.post(f"/api/v1/otp/queues/{queue_id}/messages/reset")

    assert response.status_code == 200
    assert response.json() == {"queueId": queue_id, "resetCount": 2}
    for message_id in available_ids:
        assert _status_of(repository, message_id) == "CONSUMED"
    # 已过期、已消费的消息不被改动
    assert _status_of(repository, expired_id) == "EXPIRED"
    assert _status_of(repository, consumed_id) == "CONSUMED"

    with repository.engine.begin() as connection:
        rows = connection.execute(
            select(otp_message.c.consumer, otp_message.c.consumed_at).where(
                otp_message.c.id.in_(available_ids)
            )
        ).all()
    assert {row.consumer for row in rows} == {"reset:manual"}
    assert all(row.consumed_at is not None for row in rows)

    detail = client.get(f"/api/v1/otp/queues/{queue_id}").json()
    assert detail["pendingCount"] == 0


def test_reset_is_idempotent_and_scoped_to_queue(client: TestClient) -> None:
    first_queue, first_channel = _create_queue_with_channel(client, "队列A")
    second_queue, second_channel = _create_queue_with_channel(client, "队列B")
    _ingest(client, first_channel, "queue-a-1", "验证码 111111")
    second_message = _ingest(client, second_channel, "queue-b-1", "验证码 222222")

    assert client.post(f"/api/v1/otp/queues/{first_queue}/messages/reset").json()["resetCount"] == 1
    # 幂等：再点一次没有可重置的消息
    assert client.post(f"/api/v1/otp/queues/{first_queue}/messages/reset").json()["resetCount"] == 0
    # 另一个队列的消息不受影响
    assert client.get(f"/api/v1/otp/queues/{second_queue}").json()["pendingCount"] == 1
    assert client.get(f"/api/v1/otp/queues/{second_queue}/messages").json()["items"][0]["messageId"] == second_message


def test_reset_unknown_queue_returns_404(client: TestClient) -> None:
    response = client.post("/api/v1/otp/queues/queue-not-exist/messages/reset")
    assert response.status_code == 404
    assert response.json() == {"code": "QUEUE_NOT_FOUND"}

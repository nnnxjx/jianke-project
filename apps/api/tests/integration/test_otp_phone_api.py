from fastapi.testclient import TestClient


def create_management_channel(client: TestClient, phone: str, queue: str) -> str:
    response = client.post(
        "/api/v1/otp/channels",
        json={
            "phoneNumber": phone,
            "queueId": queue,
            "senderPattern": "拼多多",
            "keywordPatterns": ["验证码"],
            "ttlSeconds": 600,
        },
    )
    assert response.status_code == 201
    return response.json()["channelId"]


def open_session(client: TestClient, channel_id: str, execution_id: str, request_id: str | None = None):
    payload = {"channelId": channel_id, "executionId": execution_id, "timeoutSeconds": 120}
    if request_id is not None:
        payload["requestId"] = request_id
    return client.post("/api/v1/otp/sessions", json=payload)


def ensure_queue(client: TestClient, name: str) -> str:
    """Create the queue once and return its server-generated queueId."""
    created = client.post("/api/v1/otp/queues", json={"queueName": name})
    if created.status_code == 201:
        return created.json()["queueId"]
    assert created.status_code == 409
    items = client.get("/api/v1/otp/queues", params={"keyword": name}).json()["items"]
    return next(item["queueId"] for item in items if item["queueName"] == name)


def bind_device(client: TestClient) -> dict:
    created = client.post("/api/v1/access-keys", json={"name": "Android 生产设备", "remark": ""})
    assert created.status_code == 201
    credential = created.json()
    bound = client.post(
        "/api/v1/otp/devices/bind",
        json={
            "accessKey": credential["accessKey"],
            "secretKey": credential["secretKey"],
            "deviceName": "手机 A",
        },
    )
    assert bound.status_code == 201
    return bound.json()


def test_same_phone_different_channel_returns_phone_busy(client: TestClient) -> None:
    ch_a = create_management_channel(client, "+8613800138000", "queue-a")
    ch_b = create_management_channel(client, "+8613800138000", "queue-b")

    assert open_session(client, ch_a, "exec-1").status_code == 201
    second = open_session(client, ch_b, "exec-2")
    assert second.status_code == 409
    assert second.json()["code"] == "PHONE_BUSY"


def test_different_phone_can_open_session_concurrently(client: TestClient) -> None:
    ch_a = create_management_channel(client, "+8613800138000", "queue-a")
    ch_b = create_management_channel(client, "+8613900000000", "queue-b")

    assert open_session(client, ch_a, "exec-a").status_code == 201
    assert open_session(client, ch_b, "exec-b").status_code == 201


def test_invalid_timeout_returns_validation_error(client: TestClient) -> None:
    channel_id = create_management_channel(client, "+8613800138000", "queue-1")
    response = client.post(
        "/api/v1/otp/sessions",
        json={"channelId": channel_id, "executionId": "exec-1", "timeoutSeconds": 0},
    )
    assert response.status_code == 422


def test_device_channel_lifecycle_endpoints(client: TestClient) -> None:
    device = bind_device(client)
    headers = {"Authorization": f"Bearer {device['deviceToken']}"}
    queue_id = ensure_queue(client, "queue-1")

    created = client.post(
        "/api/v1/otp/device/channels",
        headers=headers,
        json={
            "phoneNumber": "+8613800138000",
            "queueId": queue_id,
            "senderPattern": "拼多多",
            "keywordPatterns": ["验证码"],
            "ttlSeconds": 600,
            "codeRegex": r"\d{6}",
        },
    )
    assert created.status_code == 201
    channel_id = created.json()["channelId"]

    listed = client.get("/api/v1/otp/device/channels", headers=headers)
    assert listed.status_code == 200
    assert any(item["channelId"] == channel_id for item in listed.json()["items"])

    detail = client.get(f"/api/v1/otp/device/channels/{channel_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["phoneNumber"] == "+8613800138000"

    updated = client.patch(
        f"/api/v1/otp/device/channels/{channel_id}",
        headers=headers,
        json={"senderPattern": "京东", "keywordPatterns": ["动态码"], "ttlSeconds": 300, "codeRegex": None},
    )
    assert updated.status_code == 200
    assert updated.json()["senderPattern"] == "京东"

    retired = client.post(f"/api/v1/otp/device/channels/{channel_id}/retire", headers=headers)
    assert retired.status_code == 200
    assert retired.json()["status"] == "RETIRED"

    listed_after = client.get("/api/v1/otp/device/channels", headers=headers)
    assert all(item["channelId"] != channel_id for item in listed_after.json()["items"])


def test_cross_device_channel_forbidden(client: TestClient) -> None:
    device_a = bind_device(client)
    device_b = bind_device(client)
    headers_a = {"Authorization": f"Bearer {device_a['deviceToken']}"}
    headers_b = {"Authorization": f"Bearer {device_b['deviceToken']}"}
    queue_id = ensure_queue(client, "queue-1")

    created = client.post(
        "/api/v1/otp/device/channels",
        headers=headers_a,
        json={
            "phoneNumber": "+8613800138000",
            "queueId": queue_id,
            "senderPattern": "拼多多",
            "keywordPatterns": ["验证码"],
            "ttlSeconds": 600,
        },
    )
    assert created.status_code == 201
    channel_id = created.json()["channelId"]

    cross = client.get(f"/api/v1/otp/device/channels/{channel_id}", headers=headers_b)
    assert cross.status_code == 403
    assert cross.json()["code"] == "DEVICE_CHANNEL_FORBIDDEN"


def test_device_channel_requires_existing_queue(client: TestClient) -> None:
    device = bind_device(client)
    headers = {"Authorization": f"Bearer {device['deviceToken']}"}

    response = client.post(
        "/api/v1/otp/device/channels",
        headers=headers,
        json={
            "phoneNumber": "+8613800138000",
            "queueId": "queue-missing",
            "senderPattern": "拼多多",
            "keywordPatterns": ["验证码"],
            "ttlSeconds": 600,
        },
    )

    assert response.status_code == 404
    assert response.json()["code"] == "QUEUE_NOT_FOUND"


def test_same_request_id_replays_active_session(client: TestClient) -> None:
    channel_id = create_management_channel(client, "+8613800138000", "queue-1")

    first = open_session(client, channel_id, "exec-1", request_id="req-1")
    replay = open_session(client, channel_id, "exec-1", request_id="req-1")

    assert first.status_code == 201
    assert replay.status_code == 201
    assert replay.json()["sessionId"] == first.json()["sessionId"]


def test_reused_idempotency_key_with_different_content_conflicts(client: TestClient) -> None:
    channel_id = create_management_channel(client, "+8613800138000", "queue-1")
    payload = {
        "idempotencyKey": "device-1:sms-1",
        "channelId": channel_id,
        "sender": "拼多多",
        "body": "【拼多多】验证码 609992",
    }

    assert client.post("/api/v1/otp/devices/device-1/messages", json=payload).status_code == 201
    changed = dict(payload, body="【拼多多】验证码 111111")
    conflict = client.post("/api/v1/otp/devices/device-1/messages", json=changed)

    assert conflict.status_code == 409
    assert conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"


def test_retired_channel_rejects_message_upload(client: TestClient) -> None:
    device = bind_device(client)
    headers = {"Authorization": f"Bearer {device['deviceToken']}"}
    queue_id = ensure_queue(client, "queue-1")
    created = client.post(
        "/api/v1/otp/device/channels",
        headers=headers,
        json={
            "phoneNumber": "+8613800138000",
            "queueId": queue_id,
            "senderPattern": "拼多多",
            "keywordPatterns": ["验证码"],
            "ttlSeconds": 600,
        },
    ).json()
    client.post(f"/api/v1/otp/device/channels/{created['channelId']}/retire", headers=headers)

    uploaded = client.post(
        "/api/v1/otp/device/messages",
        headers=headers,
        json={
            "idempotencyKey": "device:sms-retired",
            "channelId": created["channelId"],
            "sender": "拼多多",
            "body": "【拼多多】验证码 609992",
        },
    )

    assert uploaded.status_code == 422
    assert uploaded.json()["code"] == "CHANNEL_RETIRED"

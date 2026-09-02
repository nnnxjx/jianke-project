from fastapi.testclient import TestClient


def exercise_access_key_and_device_flow(client: TestClient) -> None:
    queue = client.post("/api/v1/otp/queues", json={"queueName": "App 验证码"}).json()

    created = client.post("/api/v1/access-keys", json={"name": "Android 生产设备", "remark": "用于设备绑定"})
    assert created.status_code == 201
    credential = created.json()
    assert credential["accessKey"].startswith("ak-")
    assert credential["secretKey"].startswith("sk-")

    listing = client.get("/api/v1/access-keys")
    assert listing.status_code == 200
    assert listing.json()["items"][0]["name"] == "Android 生产设备"
    assert "secretKey" not in listing.json()["items"][0]

    updated = client.patch(
        f"/api/v1/access-keys/{credential['credentialId']}",
        json={"name": "Android 设备", "remark": "已更新"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Android 设备"

    invalid = client.post(
        "/api/v1/otp/devices/bind",
        json={"accessKey": credential["accessKey"], "secretKey": "wrong", "deviceName": "手机 A"},
    )
    assert invalid.status_code == 401
    assert invalid.json() == {"code": "ACCESS_KEY_INVALID"}

    bound = client.post(
        "/api/v1/otp/devices/bind",
        json={"accessKey": credential["accessKey"], "secretKey": credential["secretKey"], "deviceName": "手机 A"},
    )
    assert bound.status_code == 201
    device = bound.json()
    assert device["deviceToken"].startswith("dt-")
    headers = {"Authorization": f"Bearer {device['deviceToken']}"}

    queues = client.get("/api/v1/otp/device/queues", headers=headers)
    assert queues.status_code == 200
    assert queues.json()["items"][0]["queueId"] == queue["queueId"]

    channel = client.post(
        "/api/v1/otp/device/channels",
        headers=headers,
        json={
            "phoneNumber": "+8613800138000",
            "queueId": queue["queueId"],
            "senderPattern": "测试平台",
            "keywordPatterns": ["验证码"],
            "codeRegex": r"\d{6}",
            "ttlSeconds": 600,
        },
    )
    assert channel.status_code == 201

    payload = {
        "idempotencyKey": "sms-1",
        "channelId": channel.json()["channelId"],
        "sender": "测试平台",
        "body": "您的验证码是 123456",
    }
    first_message = client.post("/api/v1/otp/device/messages", headers=headers, json=payload)
    duplicate_message = client.post("/api/v1/otp/device/messages", headers=headers, json=payload)
    assert first_message.status_code == 201
    assert duplicate_message.status_code == 200

    second_binding = client.post(
        "/api/v1/otp/devices/bind",
        json={"accessKey": credential["accessKey"], "secretKey": credential["secretKey"], "deviceName": "手机 B"},
    ).json()
    other_headers = {"Authorization": f"Bearer {second_binding['deviceToken']}"}
    cross_device = client.post(
        "/api/v1/otp/device/messages",
        headers=other_headers,
        json={**payload, "idempotencyKey": "sms-cross-device"},
    )
    assert cross_device.status_code == 403
    assert cross_device.json() == {"code": "DEVICE_CHANNEL_FORBIDDEN"}

    disabled = client.patch(f"/api/v1/access-keys/{credential['credentialId']}", json={"enabled": False})
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False
    assert client.get("/api/v1/otp/device/queues", headers=headers).status_code == 401

    rotated = client.post(f"/api/v1/access-keys/{credential['credentialId']}/rotate")
    assert rotated.status_code == 200
    rotated_secret = rotated.json()["secretKey"]
    assert rotated_secret != credential["secretKey"]
    assert client.post(
        "/api/v1/otp/devices/bind",
        json={"accessKey": credential["accessKey"], "secretKey": credential["secretKey"], "deviceName": "手机 B"},
    ).status_code == 401
    assert client.post(
        "/api/v1/otp/devices/bind",
        json={"accessKey": credential["accessKey"], "secretKey": rotated_secret, "deviceName": "手机 B"},
    ).status_code == 201


def test_access_key_and_device_flow(client: TestClient) -> None:
    exercise_access_key_and_device_flow(client)

from __future__ import annotations

import json
import os
from uuid import uuid4

import httpx
from sqlalchemy import delete

from app.db import repository_from_env
from app.otp.schema import api_access_key, otp_channel, otp_device, otp_message


def main() -> None:
    base_url = os.getenv("RPA_API_BASE_URL", "http://127.0.0.1:8000")
    repository = repository_from_env()
    credential_id = None
    channel_id = None
    try:
        with httpx.Client(base_url=base_url, timeout=10) as client:
            queues = client.get("/api/v1/otp/queues")
            queues.raise_for_status()
            queue_id = queues.json()["items"][0]["queueId"]

            created = client.post(
                "/api/v1/access-keys",
                json={"name": f"live-verification-{uuid4().hex[:8]}", "remark": "自动验证后清理"},
            )
            print(f"create_status={created.status_code}")
            created.raise_for_status()
            credential = created.json()
            credential_id = credential["credentialId"]

            binding_payload = {
                "accessKey": credential["accessKey"],
                "secretKey": credential["secretKey"],
            }
            primary = client.post("/api/v1/otp/devices/bind", json={**binding_payload, "deviceName": "验证设备 A"})
            secondary = client.post("/api/v1/otp/devices/bind", json={**binding_payload, "deviceName": "验证设备 B"})
            print(f"bind_primary_status={primary.status_code}")
            print(f"bind_secondary_status={secondary.status_code}")
            primary.raise_for_status()
            secondary.raise_for_status()

            primary_headers = {"Authorization": f"Bearer {primary.json()['deviceToken']}"}
            secondary_headers = {"Authorization": f"Bearer {secondary.json()['deviceToken']}"}
            channel = client.post(
                "/api/v1/otp/device/channels",
                headers=primary_headers,
                json={
                    "phoneNumber": "+8613800138000",
                    "queueId": queue_id,
                    "senderPattern": "验证平台",
                    "keywordPatterns": ["验证码"],
                    "codeRegex": r"\d{6}",
                    "ttlSeconds": 600,
                },
            )
            print(f"channel_status={channel.status_code}")
            channel.raise_for_status()
            channel_id = channel.json()["channelId"]
            message = {
                "idempotencyKey": f"live-{uuid4().hex}",
                "channelId": channel_id,
                "sender": "验证平台",
                "body": "您的验证码是 123456",
            }
            uploaded = client.post("/api/v1/otp/device/messages", headers=primary_headers, json=message)
            forbidden = client.post(
                "/api/v1/otp/device/messages",
                headers=secondary_headers,
                json={**message, "idempotencyKey": f"live-cross-{uuid4().hex}"},
            )
            print(f"upload_status={uploaded.status_code}")
            print(f"cross_device_status={forbidden.status_code}")
            print(f"cross_device_body={json.dumps(forbidden.json(), ensure_ascii=False, separators=(',', ':'))}")

            disabled = client.patch(f"/api/v1/access-keys/{credential_id}", json={"enabled": False})
            revoked = client.get("/api/v1/otp/device/queues", headers=primary_headers)
            print(f"disable_status={disabled.status_code}")
            print(f"revoked_token_status={revoked.status_code}")

            assert uploaded.status_code == 201
            assert forbidden.status_code == 403
            assert forbidden.json() == {"code": "DEVICE_CHANNEL_FORBIDDEN"}
            assert disabled.status_code == 200
            assert revoked.status_code == 401
    finally:
        if credential_id is not None:
            with repository.engine.begin() as connection:
                if channel_id is not None:
                    connection.execute(delete(otp_message).where(otp_message.c.channel_id == channel_id))
                    connection.execute(delete(otp_channel).where(otp_channel.c.id == channel_id))
                connection.execute(delete(otp_device).where(otp_device.c.access_key_id == credential_id))
                connection.execute(delete(api_access_key).where(api_access_key.c.id == credential_id))
            print("cleanup=complete")


if __name__ == "__main__":
    main()

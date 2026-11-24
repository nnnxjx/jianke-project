import os
from concurrent.futures import ThreadPoolExecutor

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


@pytest.mark.skipif(os.getenv("RPA_RUN_MYSQL_LIVE") != "1", reason="live MySQL test disabled")
def test_live_mysql_phone_hash_unique_constraint() -> None:
    """TASK-020: MySQL 唯一约束是同手机号互斥的最终事实源。"""
    settings = repository_from_env().engine.url
    connection = pymysql.connect(
        host=settings.host,
        port=settings.port or 3306,
        user=settings.username,
        password=settings.password,
        database=settings.database,
    )
    phone_hash = "a" * 64
    # 26-character Crockford ULID shape (id column is VARCHAR(26)).
    ulid_a = "01" + "A" * 23 + "A"
    ulid_b = "01" + "A" * 23 + "B"
    try:
        cursor = connection.cursor()
        cursor.execute(
            "INSERT INTO otp_active_phone_session "
            "(id, phone_hash, session_id, channel_id, created_at, expires_at) "
            "VALUES (%s, %s, %s, %s, UTC_TIMESTAMP(6), DATE_ADD(UTC_TIMESTAMP(6), INTERVAL 2 MINUTE))",
            (ulid_a, phone_hash, "ses-live-a", "ch-live-a"),
        )
        connection.commit()
        with pytest.raises(pymysql.err.IntegrityError):
            cursor.execute(
                "INSERT INTO otp_active_phone_session "
                "(id, phone_hash, session_id, channel_id, created_at, expires_at) "
                "VALUES (%s, %s, %s, %s, UTC_TIMESTAMP(6), DATE_ADD(UTC_TIMESTAMP(6), INTERVAL 2 MINUTE))",
                (ulid_b, phone_hash, "ses-live-b", "ch-live-b"),
            )
            connection.commit()
        connection.rollback()
    finally:
        cursor = connection.cursor()
        cursor.execute("DELETE FROM otp_active_phone_session WHERE phone_hash=%s", (phone_hash,))
        connection.commit()
        connection.close()


@pytest.mark.skipif(os.getenv("RPA_RUN_MYSQL_LIVE") != "1", reason="live MySQL test disabled")
def test_live_mysql_concurrent_same_phone_only_one_session() -> None:
    """Concurrent open_session on two channels of one phone: exactly one wins.

    Uses real MariaDB row-level uniqueness as the concurrency source of truth;
    SQLite (single writer) cannot validate this guarantee.
    """
    repository = repository_from_env()
    client = TestClient(create_app(repository))
    phone = "+8613812345678"
    execution_ids = [f"execution-live-concurrent-{i}" for i in range(4)]
    channel_ids: list[str] = []
    session_ids: list[str] = []
    try:
        for index in range(4):
            response = client.post(
                "/api/v1/otp/channels",
                json={
                    "phoneNumber": phone,
                    "queueId": f"queue-live-concurrent-{index}",
                    "senderPattern": "拼多多",
                    "keywordPatterns": ["验证码"],
                    "ttlSeconds": 600,
                },
            )
            assert response.status_code == 201
            channel_ids.append(response.json()["channelId"])

        def open_session(index: int):
            return client.post(
                "/api/v1/otp/sessions",
                json={"channelId": channel_ids[index], "executionId": execution_ids[index], "timeoutSeconds": 120},
            )

        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(open_session, range(4)))

        codes = [(r.status_code, r.json().get("code")) for r in responses]
        winners = [r for r in codes if r[0] == 201]
        busy = [r for r in codes if r[0] == 409 and r[1] == "PHONE_BUSY"]
        # Collect session ids before any assertion so finally can clean up
        # even if the mutual-exclusion assertion fails.
        session_ids = [r.json()["sessionId"] for r in responses if r.status_code == 201]
        assert len(winners) == 1, f"expected exactly one winner, got {codes}"
        assert len(busy) == 3, f"expected three PHONE_BUSY, got {codes}"

        # Only count locks owned by this test's channels (shared dev database).
        settings = repository.engine.url
        placeholders = ",".join(["%s"] * len(channel_ids))
        with pymysql.connect(
            host=settings.host, port=settings.port or 3306, user=settings.username,
            password=settings.password, database=settings.database,
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT COUNT(*) FROM otp_active_phone_session WHERE channel_id IN ({placeholders})",
                    channel_ids,
                )
                assert cursor.fetchone()[0] == 1
                cursor.execute(
                    f"SELECT COUNT(*) FROM otp_active_session WHERE channel_id IN ({placeholders})",
                    channel_ids,
                )
                assert cursor.fetchone()[0] == 1
    finally:
        settings = repository.engine.url
        with pymysql.connect(
            host=settings.host, port=settings.port or 3306, user=settings.username,
            password=settings.password, database=settings.database,
        ) as connection:
            with connection.cursor() as cursor:
                placeholders = ",".join(["%s"] * len(channel_ids)) if channel_ids else "NULL"
                if channel_ids:
                    cursor.execute(f"DELETE FROM otp_active_session WHERE channel_id IN ({placeholders})", channel_ids)
                    cursor.execute(f"DELETE FROM otp_active_phone_session WHERE channel_id IN ({placeholders})", channel_ids)
                for session_id in session_ids:
                    cursor.execute("DELETE FROM otp_active_session WHERE session_id=%s", (session_id,))
                for execution_id in execution_ids:
                    cursor.execute("DELETE FROM otp_session WHERE execution_id=%s", (execution_id,))
                for channel_id in channel_ids:
                    cursor.execute("DELETE FROM otp_channel WHERE id=%s", (channel_id,))
            connection.commit()

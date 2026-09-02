from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from app.otp.domain import ChannelBusyError
from app.otp.repository import OtpRepository
from app.otp.schema import otp_message


def create_channel(repository: OtpRepository):
    return repository.create_channel(
        phone_number="+8613800138000",
        queue_id="queue-1",
        sender_pattern="拼多多",
        keyword_patterns=("验证码", "拼多多管理后台"),
        code_regex=r"(?<!\d)\d{6}(?!\d)",
        ttl_seconds=600,
    )


def test_message_upload_is_idempotent(repository: OtpRepository) -> None:
    channel = create_channel(repository)

    first, first_duplicate = repository.ingest(
        device_id="device-1",
        idempotency_key="device-1:sms-1",
        channel_id=channel.channel_id,
        sender="拼多多",
        body="【拼多多】验证码：609992，拼多多管理后台登录。",
    )
    second, second_duplicate = repository.ingest(
        device_id="device-1",
        idempotency_key="device-1:sms-1",
        channel_id=channel.channel_id,
        sender="拼多多",
        body="【拼多多】验证码：609992，拼多多管理后台登录。",
    )

    assert first.message_id == second.message_id
    assert first_duplicate is False
    assert second_duplicate is True


def test_database_blocks_second_active_session(repository: OtpRepository) -> None:
    channel = create_channel(repository)
    first = repository.open_session(channel.channel_id, "exec-1")

    with pytest.raises(ChannelBusyError):
        repository.open_session(channel.channel_id, "exec-2")

    repository.close_session(first.session_id)
    assert repository.open_session(channel.channel_id, "exec-2").execution_id == "exec-2"


def test_wait_code_consumes_message_atomically(repository: OtpRepository) -> None:
    channel = create_channel(repository)
    session = repository.open_session(channel.channel_id, "exec-1")
    repository.ingest(
        device_id="device-1",
        idempotency_key="device-1:sms-1",
        channel_id=channel.channel_id,
        sender="拼多多",
        body="【拼多多】验证码：609992，拼多多管理后台登录。",
    )

    message, code = repository.wait_code(session.session_id)

    assert code == "【拼多多】验证码：609992，拼多多管理后台登录。"
    assert message.parsed.code is None
    with pytest.raises(RuntimeError, match="OTP_ALREADY_CONSUMED"):
        repository.consume(message.message_id)


def test_expired_message_status_is_persisted(repository: OtpRepository) -> None:
    channel = create_channel(repository)
    message, _ = repository.ingest(
        device_id="device-1",
        idempotency_key="device-1:sms-expired",
        channel_id=channel.channel_id,
        sender="拼多多",
        body="【拼多多】验证码：609992，拼多多管理后台登录。",
    )
    with repository.engine.begin() as connection:
        expired_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
        connection.execute(update(otp_message).where(otp_message.c.id == message.message_id).values(expires_at=expired_at))

    with pytest.raises(RuntimeError, match="OTP_EXPIRED"):
        repository.consume(message.message_id)

    with repository.engine.connect() as connection:
        status = connection.execute(select(otp_message.c.status).where(otp_message.c.id == message.message_id)).scalar_one()
    assert status == "EXPIRED"


def test_repository_rejects_duplicate_queue_names(repository: OtpRepository) -> None:
    repository.create_queue(name="验证码队列")

    with pytest.raises(ValueError, match="QUEUE_NAME_EXISTS"):
        repository.create_queue(name=" 验证码队列 ")

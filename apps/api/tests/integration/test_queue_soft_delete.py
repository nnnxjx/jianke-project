import pytest
from sqlalchemy import select

from app.otp.repository import OtpRepository
from app.otp.schema import otp_channel, otp_message


def make_queue(repository: OtpRepository, name: str):
    return repository.create_queue(name=name)


def make_channel(repository: OtpRepository, queue_id: str):
    return repository.create_channel(
        phone_number="+8613800138000",
        queue_id=queue_id,
        sender_pattern="拼多多",
        keyword_patterns=("验证码",),
        ttl_seconds=600,
    )


def test_delete_queue_blocked_by_active_channel(repository: OtpRepository) -> None:
    queue = make_queue(repository, "软删测试-启用通道")
    make_channel(repository, queue.queue_id)

    with pytest.raises(RuntimeError, match="QUEUE_IN_USE"):
        repository.delete_queue(queue.queue_id)


def test_delete_queue_soft_deletes_retired_channels(repository: OtpRepository) -> None:
    queue = make_queue(repository, "软删测试-停用通道")
    channel = make_channel(repository, queue.queue_id)
    repository.retire_channel(channel.channel_id)

    repository.delete_queue(queue.queue_id)

    with pytest.raises(KeyError):
        repository.get_queue(queue.queue_id)
    with repository.engine.connect() as connection:
        row = connection.execute(
            select(otp_channel).where(otp_channel.c.id == channel.channel_id)
        ).mappings().one()
    assert row["deleted_at"] is not None
    assert row["enabled"] is False
    with pytest.raises(KeyError):
        repository._channel(channel.channel_id)


def test_delete_queue_keeps_message_history(repository: OtpRepository) -> None:
    queue = make_queue(repository, "软删测试-历史消息")
    channel = make_channel(repository, queue.queue_id)
    message, _ = repository.ingest(
        device_id="device-1",
        idempotency_key="soft-delete-1",
        channel_id=channel.channel_id,
        sender="拼多多",
        body="【拼多多】验证码：123456，用于登录。",
    )
    repository.retire_channel(channel.channel_id)

    repository.delete_queue(queue.queue_id)

    with repository.engine.connect() as connection:
        row = connection.execute(
            select(otp_message).where(otp_message.c.id == message.message_id)
        ).mappings().one_or_none()
    assert row is not None


def test_delete_empty_queue_still_works(repository: OtpRepository) -> None:
    queue = make_queue(repository, "软删测试-空队列")

    repository.delete_queue(queue.queue_id)

    with pytest.raises(KeyError):
        repository.get_queue(queue.queue_id)

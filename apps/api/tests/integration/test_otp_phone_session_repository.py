from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from app.otp.domain import ChannelBusyError, IdempotencyConflictError, PhoneBusyError, SessionExpiredError
from app.otp.repository import OtpRepository
from app.otp.schema import otp_active_phone_session, otp_active_session, otp_session


def make_channel(repository: OtpRepository, phone: str, queue: str = "queue-1"):
    return repository.create_channel(
        phone_number=phone,
        queue_id=queue,
        sender_pattern="拼多多",
        keyword_patterns=("验证码",),
        code_regex=r"\d{6}",
        ttl_seconds=600,
    )


def test_same_phone_different_channels_is_mutually_exclusive(repository: OtpRepository) -> None:
    ch_a = make_channel(repository, "+8613800138000", "queue-a")
    ch_b = make_channel(repository, "+8613800138000", "queue-b")

    first = repository.open_session(ch_a.channel_id, "exec-1")
    with pytest.raises(PhoneBusyError, match="PHONE_BUSY"):
        repository.open_session(ch_b.channel_id, "exec-2")

    repository.close_session(first.session_id)
    assert repository.open_session(ch_b.channel_id, "exec-2").execution_id == "exec-2"


def test_different_phones_can_run_in_parallel(repository: OtpRepository) -> None:
    ch_a = make_channel(repository, "+8613800138000")
    ch_b = make_channel(repository, "+8613900000000")

    a = repository.open_session(ch_a.channel_id, "exec-a")
    b = repository.open_session(ch_b.channel_id, "exec-b")
    assert a.session_id != b.session_id


def test_same_channel_still_reports_channel_busy(repository: OtpRepository) -> None:
    channel = make_channel(repository, "+8613800138000")
    first = repository.open_session(channel.channel_id, "exec-1")
    with pytest.raises(ChannelBusyError, match="CHANNEL_BUSY"):
        repository.open_session(channel.channel_id, "exec-2")
    repository.close_session(first.session_id)


def test_close_session_does_not_delete_new_session_lock(repository: OtpRepository) -> None:
    """A late close of an old session must not release a newer holder's lock."""
    channel = make_channel(repository, "+8613800138000")
    old = repository.open_session(channel.channel_id, "exec-old")

    # Simulate lock handover: force-expire old hold, then a new session takes it.
    with repository.engine.begin() as connection:
        connection.execute(otp_active_phone_session.delete())
        connection.execute(otp_active_session.delete())
        connection.execute(update(otp_session).where(otp_session.c.id == old.session_id).values(status="EXPIRED"))
    new = repository.open_session(channel.channel_id, "exec-new")

    repository.close_session(old.session_id)

    with repository.engine.connect() as connection:
        holder = connection.execute(select(otp_active_phone_session.c.session_id)).scalar_one()
    assert holder == new.session_id


def test_expired_phone_hold_is_reclaimed_on_new_session(repository: OtpRepository) -> None:
    channel_a = make_channel(repository, "+8613800138000", "queue-a")
    channel_b = make_channel(repository, "+8613800138000", "queue-b")
    old = repository.open_session(channel_a.channel_id, "exec-old")

    with repository.engine.begin() as connection:
        past = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
        connection.execute(update(otp_active_phone_session).values(expires_at=past))

    new = repository.open_session(channel_b.channel_id, "exec-new")
    assert new.execution_id == "exec-new"
    with repository.engine.connect() as connection:
        holder = connection.execute(select(otp_active_phone_session.c.session_id)).scalar_one()
    assert holder == new.session_id
    repository.close_session(new.session_id)
    repository.close_session(old.session_id)


def test_expired_session_cannot_consume_and_releases_lock(repository: OtpRepository) -> None:
    channel = make_channel(repository, "+8613800138000")
    session = repository.open_session(channel.channel_id, "exec-1", timeout_seconds=120)

    with repository.engine.begin() as connection:
        past = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
        connection.execute(update(otp_session).where(otp_session.c.id == session.session_id).values(expires_at=past))

    with pytest.raises(SessionExpiredError, match="OTP_SESSION_EXPIRED"):
        repository.wait_code(session.session_id)

    with repository.engine.connect() as connection:
        assert connection.execute(select(otp_active_phone_session).where(
            otp_active_phone_session.c.session_id == session.session_id
        )).first() is None
        status = connection.execute(select(otp_session.c.status).where(
            otp_session.c.id == session.session_id
        )).scalar_one()
    assert status == "EXPIRED"


def test_same_channel_can_reopen_after_expiry(repository: OtpRepository) -> None:
    """A crashed client must not block its channel forever (D04)."""
    channel = make_channel(repository, "+8613800138000")
    old = repository.open_session(channel.channel_id, "exec-old", timeout_seconds=60)

    with repository.engine.begin() as connection:
        past = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
        connection.execute(update(otp_session).where(otp_session.c.id == old.session_id).values(expires_at=past))

    new = repository.open_session(channel.channel_id, "exec-new", timeout_seconds=60)

    assert new.session_id != old.session_id
    with repository.engine.connect() as connection:
        old_status = connection.execute(select(otp_session.c.status).where(
            otp_session.c.id == old.session_id
        )).scalar_one()
        assert connection.execute(select(otp_active_session).where(
            otp_active_session.c.session_id == old.session_id
        )).first() is None
        assert connection.execute(select(otp_active_phone_session).where(
            otp_active_phone_session.c.session_id == old.session_id
        )).first() is None
        assert connection.execute(select(otp_active_session.c.session_id)).scalar_one() == new.session_id
    assert old_status == "EXPIRED"


def test_request_id_replays_active_session(repository: OtpRepository) -> None:
    channel = make_channel(repository, "+8613800138000")

    first = repository.open_session(channel.channel_id, "exec-1", request_id="req-1")
    replay = repository.open_session(channel.channel_id, "exec-1", request_id="req-1")

    assert replay.session_id == first.session_id
    with pytest.raises(ChannelBusyError, match="CHANNEL_BUSY"):
        repository.open_session(channel.channel_id, "exec-2", request_id="req-2")


def test_retired_channel_rejects_new_messages_and_rules(repository: OtpRepository) -> None:
    channel = make_channel(repository, "+8613800138000")
    repository.retire_channel(channel.channel_id)
    # Retiring twice stays idempotent for App retries.
    repository.retire_channel(channel.channel_id)

    with pytest.raises(ValueError, match="CHANNEL_RETIRED"):
        repository.ingest(
            device_id="device-1", idempotency_key="device-1:sms-1",
            channel_id=channel.channel_id, sender="拼多多", body="【拼多多】验证码 609992",
        )
    with pytest.raises(ValueError, match="CHANNEL_RETIRED"):
        repository.update_channel(
            channel.channel_id, sender_pattern="京东", keyword_patterns=("动态码",),
            code_regex=None, ttl_seconds=300,
        )


def test_same_idempotency_key_with_different_content_conflicts(repository: OtpRepository) -> None:
    channel = make_channel(repository, "+8613800138000")
    first, duplicate = repository.ingest(
        device_id="device-1", idempotency_key="device-1:sms-1",
        channel_id=channel.channel_id, sender="拼多多", body="【拼多多】验证码 609992",
    )
    assert duplicate is False

    same, duplicate = repository.ingest(
        device_id="device-1", idempotency_key="device-1:sms-1",
        channel_id=channel.channel_id, sender="拼多多", body="【拼多多】验证码 609992",
    )
    assert duplicate is True
    assert same.message_id == first.message_id

    with pytest.raises(IdempotencyConflictError, match="IDEMPOTENCY_CONFLICT"):
        repository.ingest(
            device_id="device-1", idempotency_key="device-1:sms-1",
            channel_id=channel.channel_id, sender="拼多多", body="【拼多多】验证码 111111",
        )


def test_device_channel_requires_existing_queue(repository: OtpRepository) -> None:
    with pytest.raises(KeyError, match="QUEUE_NOT_FOUND"):
        repository.create_channel(
            phone_number="+8613800138000", queue_id="queue-missing",
            sender_pattern="拼多多", keyword_patterns=("验证码",),
            code_regex=None, ttl_seconds=600, require_existing_queue=True,
        )
    # The legacy management entry keeps its compatibility behavior.
    channel = repository.create_channel(
        phone_number="+8613800138000", queue_id="queue-missing",
        sender_pattern="拼多多", keyword_patterns=("验证码",),
        code_regex=None, ttl_seconds=600,
    )
    assert channel.queue_id == "queue-missing"


def test_channel_lifecycle_update_and_retire(repository: OtpRepository) -> None:
    channel = make_channel(repository, "+8613800138000")
    assert len(repository.list_channels()) == 1

    updated = repository.update_channel(
        channel.channel_id,
        sender_pattern="京东",
        keyword_patterns=("动态码",),
        code_regex=None,
        ttl_seconds=300,
    )
    assert updated.config.sender_pattern == "京东"
    assert updated.phone_number == "+8613800138000"
    assert updated.queue_id == channel.queue_id

    repository.retire_channel(channel.channel_id)
    assert repository.list_channels() == []
    with pytest.raises(ValueError, match="CHANNEL_RETIRED"):
        repository.open_session(channel.channel_id, "exec-x")

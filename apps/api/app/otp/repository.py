from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hmac
import json
import secrets
from uuid import uuid4

from sqlalchemy import Engine, delete, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from .domain import ChannelBusyError, ChannelConfig, IdempotencyConflictError, OtpChannel, OtpMessage, OtpSession, ParsedOtp, PhoneBusyError, SessionExpiredError, parse_message, phone_hash
from .schema import api_access_key, otp_active_phone_session, otp_active_session, otp_channel, otp_device, otp_message, otp_queue, otp_session
from ..access_keys import AccessKeyAuthenticationError, AccessKeyNotFoundError, DeviceAuthenticationError, DeviceBinding, AccessKeyRecord, generate_access_key, generate_device_binding, hash_secret, utc_now


class QueueNameConflictError(ValueError):
    """Raised when a queue name is already used by another queue."""


@dataclass
class OtpQueue:
    queue_id: str
    name: str
    consume_order: str = "FIFO"
    remark: str = ""
    message_ttl_minutes: int = 5
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("queue_name is required")
        if self.consume_order not in {"FIFO", "LIFO"}:
            raise ValueError("consume_order must be FIFO or LIFO")
        if self.message_ttl_minutes <= 0:
            raise ValueError("message_ttl_minutes must be positive")


@dataclass
class StoredMessage:
    message_id: str
    channel_id: str
    idempotency_key: str
    parsed: ParsedOtp
    status: str = "AVAILABLE"
    created_at: datetime | None = None
    expires_at: datetime | None = None
    consumed_at: datetime | None = None
    consumer: str | None = None
    sender: str = ""
    body: str = ""


class OtpRepository:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def list_access_keys(self):
        with self.engine.connect() as connection:
            rows = connection.execute(select(api_access_key).order_by(api_access_key.c.created_at.desc())).mappings().all()
        return [self._access_key(row) for row in rows]

    @staticmethod
    def _access_key(row):
        return AccessKeyRecord(row["id"], row["name"], row["access_key"], row["secret_hash"], row["remark"], bool(row["enabled"]), OtpRepository._aware(row["created_at"]), OtpRepository._aware(row["updated_at"]), OtpRepository._aware(row.get("last_used_at")))

    def create_access_key(self, *, name, remark=""):
        record, secret = generate_access_key(name, remark)
        with self.engine.begin() as connection:
            connection.execute(insert(api_access_key).values(id=record.credential_id, name=record.name, access_key=record.access_key, secret_hash=record.secret_hash, remark=record.remark, enabled=True, created_at=self._naive(record.created_at), updated_at=self._naive(record.updated_at)))
        return record, secret

    def update_access_key(self, credential_id, *, name, remark):
        if not name.strip():
            raise ValueError("access_key_name is required")
        with self.engine.begin() as connection:
            result = connection.execute(update(api_access_key).where(api_access_key.c.id == credential_id).values(name=name.strip(), remark=remark.strip(), updated_at=self._naive(utc_now())))
            if result.rowcount == 0:
                raise AccessKeyNotFoundError("ACCESS_KEY_NOT_FOUND")
        with self.engine.connect() as connection:
            return self._access_key(connection.execute(select(api_access_key).where(api_access_key.c.id == credential_id)).mappings().one())

    def set_access_key_enabled(self, credential_id, enabled):
        with self.engine.begin() as connection:
            result = connection.execute(update(api_access_key).where(api_access_key.c.id == credential_id).values(enabled=enabled, updated_at=self._naive(utc_now())))
            if result.rowcount == 0:
                raise AccessKeyNotFoundError("ACCESS_KEY_NOT_FOUND")
            if not enabled:
                connection.execute(update(otp_device).where(otp_device.c.access_key_id == credential_id).values(status="REVOKED"))
        return self.get_access_key(credential_id)

    def get_access_key(self, credential_id):
        with self.engine.connect() as connection:
            row = connection.execute(select(api_access_key).where(api_access_key.c.id == credential_id)).mappings().one_or_none()
        if row is None:
            raise AccessKeyNotFoundError("ACCESS_KEY_NOT_FOUND")
        return self._access_key(row)

    def rotate_access_key(self, credential_id):
        record = self.get_access_key(credential_id)
        secret = "sk-" + secrets.token_urlsafe(32)
        now = utc_now()
        with self.engine.begin() as connection:
            connection.execute(update(api_access_key).where(api_access_key.c.id == credential_id).values(secret_hash=hash_secret(secret), updated_at=self._naive(now), enabled=True))
        record.secret_hash = hash_secret(secret)
        record.updated_at = now
        record.enabled = True
        return record, secret

    def authenticate_access_key(self, access_key, secret_key):
        with self.engine.begin() as connection:
            row = connection.execute(select(api_access_key).where(api_access_key.c.access_key == access_key)).mappings().one_or_none()
            if row is None or not row["enabled"] or not hmac.compare_digest(row["secret_hash"], hash_secret(secret_key)):
                raise AccessKeyAuthenticationError("ACCESS_KEY_INVALID")
            connection.execute(update(api_access_key).where(api_access_key.c.id == row["id"]).values(last_used_at=self._naive(utc_now())))
            return self._access_key(row)

    def list_devices(self):
        with self.engine.connect() as connection:
            rows = connection.execute(select(otp_device).order_by(otp_device.c.created_at.desc())).mappings().all()
        return [self._device(row) for row in rows]

    @staticmethod
    def _device(row):
        return DeviceBinding(row["id"], row["name"], row["access_key_id"], row["token_hash"], row["status"], OtpRepository._aware(row["created_at"]), OtpRepository._aware(row.get("last_seen_at")))

    def bind_device(self, *, name, access_key, secret_key):
        credential = self.authenticate_access_key(access_key, secret_key)
        device, token = generate_device_binding(name, credential.credential_id)
        with self.engine.begin() as connection:
            connection.execute(insert(otp_device).values(id=device.device_id, name=device.name, access_key_id=device.access_key_id, token_hash=device.token_hash, status=device.status, created_at=self._naive(device.created_at)))
        return device, token

    def authenticate_device(self, token):
        token_hash = hash_secret(token)
        with self.engine.begin() as connection:
            row = connection.execute(select(otp_device).where(otp_device.c.token_hash == token_hash, otp_device.c.status == "ACTIVE")).mappings().one_or_none()
            if row is None:
                raise DeviceAuthenticationError("DEVICE_TOKEN_INVALID")
            connection.execute(update(otp_device).where(otp_device.c.id == row["id"]).values(last_seen_at=self._naive(utc_now())))
            return self._device(row)

    def set_device_status(self, device_id, status):
        with self.engine.begin() as connection:
            result = connection.execute(update(otp_device).where(otp_device.c.id == device_id).values(status=status))
            if result.rowcount == 0:
                raise KeyError("DEVICE_NOT_FOUND")
        return self.get_device(device_id)

    def get_device(self, device_id):
        with self.engine.connect() as connection:
            row = connection.execute(select(otp_device).where(otp_device.c.id == device_id)).mappings().one_or_none()
        if row is None:
            raise KeyError("DEVICE_NOT_FOUND")
        return self._device(row)

    def create_queue(self, *, name, consume_order="FIFO", remark="", message_ttl_minutes=5, queue_id=None):
        normalized_name = name.strip()
        queue = OtpQueue(queue_id or f"queue-{uuid4().hex}", normalized_name, consume_order, remark, message_ttl_minutes, datetime.now(timezone.utc))
        try:
            with self.engine.begin() as connection:
                if self._queue_name_exists(connection, normalized_name):
                    raise QueueNameConflictError("QUEUE_NAME_EXISTS")
                connection.execute(insert(otp_queue).values(
                    id=queue.queue_id, name=queue.name, consume_order=queue.consume_order,
                    remark=queue.remark, enabled=True, message_ttl_minutes=queue.message_ttl_minutes,
                    created_at=self._naive(queue.created_at),
                ))
        except IntegrityError as exc:
            raise QueueNameConflictError("QUEUE_NAME_EXISTS") from exc
        return queue

    @staticmethod
    def _queue_name_exists(connection, name, *, exclude_queue_id=None):
        normalized = name.strip().casefold()
        rows = connection.execute(select(otp_queue.c.id, otp_queue.c.name)).all()
        return any(
            row.id != exclude_queue_id and row.name.strip().casefold() == normalized
            for row in rows
        )

    @staticmethod
    def _naive(value):
        return value.astimezone(timezone.utc).replace(tzinfo=None) if value and value.tzinfo else value

    @staticmethod
    def _aware(value):
        return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value

    def _queue_from_row(self, row):
        return OtpQueue(row["id"], row["name"], row["consume_order"], row["remark"], row["message_ttl_minutes"], self._aware(row["created_at"]))

    def list_queues(self, keyword=""):
        query = select(otp_queue)
        normalized = keyword.strip()
        if normalized:
            pattern = f"%{normalized}%"
            query = query.where(or_(
                otp_queue.c.id.ilike(pattern),
                otp_queue.c.name.ilike(pattern),
            ))
        with self.engine.connect() as connection:
            rows = connection.execute(query.order_by(otp_queue.c.created_at.desc())).mappings().all()
        return [self._queue_from_row(row) for row in rows]

    def get_queue(self, queue_id):
        with self.engine.connect() as connection:
            row = connection.execute(select(otp_queue).where(otp_queue.c.id == queue_id)).mappings().one_or_none()
        if row is None:
            raise KeyError("QUEUE_NOT_FOUND")
        return self._queue_from_row(row)

    def update_queue(self, queue_id, *, name, consume_order, remark, message_ttl_minutes):
        self.get_queue(queue_id)
        normalized_name = name.strip()
        try:
            with self.engine.begin() as connection:
                if self._queue_name_exists(connection, normalized_name, exclude_queue_id=queue_id):
                    raise QueueNameConflictError("QUEUE_NAME_EXISTS")
                connection.execute(update(otp_queue).where(otp_queue.c.id == queue_id).values(name=normalized_name, consume_order=consume_order, remark=remark.strip(), message_ttl_minutes=message_ttl_minutes))
        except IntegrityError as exc:
            raise QueueNameConflictError("QUEUE_NAME_EXISTS") from exc
        return self.get_queue(queue_id)

    def delete_queue(self, queue_id):
        self.get_queue(queue_id)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        with self.engine.begin() as connection:
            active = connection.execute(
                select(otp_channel.c.id).where(
                    otp_channel.c.queue_id == queue_id,
                    otp_channel.c.enabled.is_(True),
                    otp_channel.c.deleted_at.is_(None),
                ).limit(1)
            ).first()
            if active:
                raise RuntimeError("QUEUE_IN_USE")
            # 队列下只剩已停用通道时，软删除通道后再删队列：
            # 既保留短信/会话历史引用，又允许清理不再使用的队列。
            connection.execute(
                update(otp_channel)
                .where(
                    otp_channel.c.queue_id == queue_id,
                    otp_channel.c.deleted_at.is_(None),
                )
                .values(enabled=False, deleted_at=now)
            )
            connection.execute(delete(otp_queue).where(otp_queue.c.id == queue_id))

    def queue_counts(self, queue_id):
        self.get_queue(queue_id)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        with self.engine.begin() as connection:
            connection.execute(update(otp_message).where(otp_message.c.status == "AVAILABLE", otp_message.c.expires_at <= now).values(status="EXPIRED"))
            rows = connection.execute(select(otp_message.c.status).select_from(otp_message.join(otp_channel, otp_message.c.channel_id == otp_channel.c.id)).where(otp_channel.c.queue_id == queue_id)).all()
        return sum(row.status == "AVAILABLE" for row in rows), sum(row.status == "CONSUMED" for row in rows)

    def reset_queue_available_messages(self, queue_id) -> int:
        """把队列下所有 AVAILABLE 消息标记为已消费（调试/运营清场用）。

        语义边界（按需求约定）：
        - 只改 AVAILABLE；EXPIRED / CONSUMED 保持原状；
        - 不做物理删除：``otp_message`` 上有 (device_id, idempotency_key) 唯一约束，
          删行会让同一台手机重发同一条短信时重复入库。
        - ``consumer`` 固定为 ``reset:manual``，与真实消费区分，便于追溯。
        """
        self.get_queue(queue_id)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        channel_ids = select(otp_channel.c.id).where(otp_channel.c.queue_id == queue_id)
        with self.engine.begin() as connection:
            result = connection.execute(
                update(otp_message)
                .where(
                    otp_message.c.status == "AVAILABLE",
                    otp_message.c.channel_id.in_(channel_ids),
                )
                .values(status="CONSUMED", consumed_at=now, consumer="reset:manual")
            )
        return int(result.rowcount or 0)

    def list_queue_messages(self, queue_id, *, page, page_size):
        self.get_queue(queue_id)
        query = select(otp_message).select_from(otp_message.join(otp_channel, otp_message.c.channel_id == otp_channel.c.id)).where(otp_channel.c.queue_id == queue_id)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        with self.engine.begin() as connection:
            connection.execute(update(otp_message).where(otp_message.c.status == "AVAILABLE", otp_message.c.expires_at <= now).values(status="EXPIRED"))
            total = len(connection.execute(query.with_only_columns(otp_message.c.id)).all())
            rows = connection.execute(query.order_by(otp_message.c.created_at.desc(), otp_message.c.id.desc()).offset((page - 1) * page_size).limit(page_size)).mappings().all()
        return [self._message(row) for row in rows], total

    def create_channel(self, *, phone_number, queue_id, sender_pattern, keyword_patterns, ttl_seconds, code_regex=None, device_id=None, require_existing_queue=False):
        with self.engine.begin() as connection:
            existing_queue = connection.execute(select(otp_queue.c.id).where(otp_queue.c.id == queue_id)).first()
            if existing_queue is None:
                if require_existing_queue:
                    # Device channel creation must reference a queue managed on the
                    # platform; auto-creating one hides configuration mistakes.
                    raise KeyError("QUEUE_NOT_FOUND")
                connection.execute(insert(otp_queue).values(id=queue_id, name=queue_id, consume_order="FIFO", remark="", message_ttl_minutes=5, created_at=datetime.now(timezone.utc).replace(tzinfo=None)))
        channel = OtpChannel(
            channel_id=f"ch-{uuid4().hex}",
            phone_number=phone_number,
            queue_id=queue_id,
            config=ChannelConfig(sender_pattern, keyword_patterns, code_regex, ttl_seconds),
            device_id=device_id,
        )
        with self.engine.begin() as connection:
            connection.execute(insert(otp_channel).values(
                id=channel.channel_id,
                device_id=channel.device_id,
                phone_number=channel.phone_number,
                queue_id=channel.queue_id,
                sender_pattern=channel.config.sender_pattern,
                keyword_patterns=json.dumps(channel.config.keyword_patterns, ensure_ascii=False),
                code_regex=channel.config.code_regex,
                ttl_seconds=channel.config.ttl_seconds,
                match_mode=channel.config.match_mode,
            ))
        return channel

    def _channel(self, channel_id: str) -> OtpChannel:
        with self.engine.connect() as connection:
            row = connection.execute(select(otp_channel).where(otp_channel.c.id == channel_id, otp_channel.c.deleted_at.is_(None))).mappings().one_or_none()
        if row is None:
            raise KeyError("CHANNEL_NOT_FOUND")
        return OtpChannel(
            channel_id=row["id"],
            phone_number=row["phone_number"],
            queue_id=row["queue_id"],
            config=ChannelConfig(row["sender_pattern"], tuple(json.loads(row["keyword_patterns"])), row.get("code_regex"), row["ttl_seconds"]),
            device_id=row["device_id"],
        )

    def list_channels(self, *, device_id: str | None = None, queue_id: str | None = None) -> list[OtpChannel]:
        query = select(otp_channel).where(otp_channel.c.enabled.is_(True), otp_channel.c.deleted_at.is_(None))
        if device_id is not None:
            query = query.where(otp_channel.c.device_id == device_id)
        if queue_id is not None:
            query = query.where(otp_channel.c.queue_id == queue_id)
        with self.engine.connect() as connection:
            rows = connection.execute(query.order_by(otp_channel.c.id)).mappings().all()
        return [
            OtpChannel(
                channel_id=row["id"], phone_number=row["phone_number"], queue_id=row["queue_id"],
                config=ChannelConfig(row["sender_pattern"], tuple(json.loads(row["keyword_patterns"])), row.get("code_regex"), row["ttl_seconds"]),
                device_id=row["device_id"],
            )
            for row in rows
        ]

    def update_channel(self, channel_id: str, *, sender_pattern: str, keyword_patterns: tuple[str, ...], code_regex: str | None, ttl_seconds: int) -> OtpChannel:
        """Update matching rules only; phone number and queue are immutable."""
        current = self._channel(channel_id)
        config = ChannelConfig(sender_pattern, tuple(keyword_patterns), code_regex, ttl_seconds, current.config.match_mode)
        with self.engine.begin() as connection:
            enabled = connection.execute(select(otp_channel.c.enabled).where(otp_channel.c.id == channel_id, otp_channel.c.deleted_at.is_(None))).scalar_one_or_none()
            if enabled is None:
                raise KeyError("CHANNEL_NOT_FOUND")
            if not enabled:
                raise ValueError("CHANNEL_RETIRED")
            connection.execute(update(otp_channel).where(otp_channel.c.id == channel_id).values(
                sender_pattern=sender_pattern,
                keyword_patterns=json.dumps(list(keyword_patterns), ensure_ascii=False),
                code_regex=code_regex,
                ttl_seconds=ttl_seconds,
            ))
        return OtpChannel(channel_id, current.phone_number, current.queue_id, config, current.device_id)

    def retire_channel(self, channel_id: str) -> None:
        """Logically retire a channel; keep message/session history intact.

        Retiring an already retired channel is a no-op so App retries after a
        lost response stay idempotent.
        """
        with self.engine.begin() as connection:
            enabled = connection.execute(select(otp_channel.c.enabled).where(otp_channel.c.id == channel_id, otp_channel.c.deleted_at.is_(None))).scalar_one_or_none()
            if enabled is None:
                raise KeyError("CHANNEL_NOT_FOUND")
            if enabled:
                connection.execute(update(otp_channel).where(otp_channel.c.id == channel_id).values(enabled=False))

    def open_session(self, channel_id: str, execution_id: str, timeout_seconds: int = 120, request_id: str | None = None) -> OtpSession:
        """Atomically occupy the phone and channel, then create the session.

        The database unique constraints are the concurrency source of truth:
        ux_otp_active_phone_hash enforces phone-level mutual exclusion and the
        otp_active_session primary key enforces the existing channel-level one.
        Expired channel/phone holds are reclaimed in the same transaction so a
        crashed client recovers without manual cleanup.
        """
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        # A blank request id is not an idempotency key; storing it would create a
        # unique (channel_id, '') row and permanently block the channel.
        request_key = (request_id or "").strip() or None
        channel = self._channel(channel_id)
        phone_hash_value = phone_hash(channel.phone_number)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if request_key:
            replay = self._replay_session(channel_id, request_key, now)
            if replay is not None:
                return replay
        session = OtpSession(f"ses-{uuid4().hex}", channel_id, execution_id)
        expires_at = now + timedelta(seconds=timeout_seconds)
        ulid = self._new_ulid()
        try:
            with self.engine.begin() as connection:
                enabled = connection.execute(select(otp_channel.c.enabled).where(otp_channel.c.id == channel_id)).scalar_one()
                if not enabled:
                    raise ValueError("CHANNEL_RETIRED")
                self._reclaim_expired_sessions(connection, now, channel_id, phone_hash_value)
                connection.execute(delete(otp_active_phone_session).where(
                    otp_active_phone_session.c.phone_hash == phone_hash_value,
                    otp_active_phone_session.c.expires_at <= now,
                ))
                connection.execute(insert(otp_session).values(
                    id=session.session_id, channel_id=channel_id, execution_id=execution_id,
                    status="WAITING", created_at=now, expires_at=expires_at, request_id=request_key,
                ))
                connection.execute(insert(otp_active_session).values(channel_id=channel_id, session_id=session.session_id, created_at=now))
                connection.execute(insert(otp_active_phone_session).values(
                    id=ulid, phone_hash=phone_hash_value, session_id=session.session_id,
                    channel_id=channel_id, created_at=now, expires_at=expires_at,
                ))
        except IntegrityError as exc:
            # A concurrent request with the same idempotency key may have won the
            # insert race; replay it instead of reporting a busy phone/channel.
            if request_key:
                replay = self._replay_session(channel_id, request_key, now)
                if replay is not None:
                    return replay
            # Distinguish by the actual occupying row so callers get a stable
            # code independent of the database's error-message wording.
            # Channel lock is checked first to preserve the legacy CHANNEL_BUSY
            # semantics when the same channel is contended.
            with self.engine.connect() as check:
                channel_holder = check.execute(select(otp_active_session.c.session_id).where(
                    otp_active_session.c.channel_id == channel_id,
                )).first()
                if channel_holder is not None and channel_holder.session_id != session.session_id:
                    raise ChannelBusyError("CHANNEL_BUSY") from exc
                phone_holder = check.execute(select(otp_active_phone_session.c.session_id).where(
                    otp_active_phone_session.c.phone_hash == phone_hash_value,
                    otp_active_phone_session.c.expires_at > now,
                )).first()
                if phone_holder is not None and phone_holder.session_id != session.session_id:
                    raise PhoneBusyError("PHONE_BUSY") from exc
            raise ChannelBusyError("CHANNEL_BUSY") from exc
        return session

    def _replay_session(self, channel_id: str, request_id: str, now: datetime) -> OtpSession | None:
        """Return the active Session created by an earlier request with the same key."""
        with self.engine.connect() as connection:
            row = connection.execute(select(otp_session).where(
                otp_session.c.channel_id == channel_id,
                otp_session.c.request_id == request_id,
                otp_session.c.status == "WAITING",
            )).mappings().first()
        if row is None or row["expires_at"] is None or row["expires_at"] <= now:
            return None
        return OtpSession(row["id"], row["channel_id"], row["execution_id"])

    @staticmethod
    def _reclaim_expired_sessions(connection, now: datetime, channel_id: str, phone_hash_value: str) -> None:
        """Release channel and phone locks held by expired Sessions.

        Only the locks that can block this request are reclaimed (same channel
        or same phone) to keep the transaction small.
        """
        expired_ids = connection.execute(
            select(otp_session.c.id).where(
                otp_session.c.status == "WAITING",
                otp_session.c.expires_at.is_not(None),
                otp_session.c.expires_at <= now,
                or_(
                    otp_session.c.channel_id == channel_id,
                    otp_session.c.id.in_(select(otp_active_phone_session.c.session_id).where(
                        otp_active_phone_session.c.phone_hash == phone_hash_value,
                    )),
                ),
            ).with_for_update()
        ).scalars().all()
        if not expired_ids:
            return
        connection.execute(update(otp_session).where(otp_session.c.id.in_(expired_ids)).values(status="EXPIRED"))
        connection.execute(delete(otp_active_session).where(otp_active_session.c.session_id.in_(expired_ids)))
        connection.execute(delete(otp_active_phone_session).where(otp_active_phone_session.c.session_id.in_(expired_ids)))

    def close_session(self, session_id: str) -> None:
        """Release locks only if this session still owns them (idempotent)."""
        with self.engine.begin() as connection:
            row = connection.execute(select(otp_session.c.channel_id).where(
                otp_session.c.id == session_id,
                otp_session.c.status == "WAITING",
            )).first()
            if row is None:
                return
            connection.execute(update(otp_session).where(
                otp_session.c.id == session_id,
                otp_session.c.status == "WAITING",
            ).values(status="CLOSED"))
            connection.execute(delete(otp_active_session).where(
                otp_active_session.c.channel_id == row.channel_id,
                otp_active_session.c.session_id == session_id,
            ))
            connection.execute(delete(otp_active_phone_session).where(
                otp_active_phone_session.c.session_id == session_id,
            ))

    @staticmethod
    def _new_ulid() -> str:
        """26-character Crockford ULID with a time prefix and random entropy."""
        alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
        timestamp = int(datetime.now(timezone.utc).timestamp() * 1000)
        chars = []
        for _ in range(10):
            chars.append(alphabet[timestamp % 32])
            timestamp //= 32
        while len(chars) < 26:
            chars.append(alphabet[secrets.randbelow(32)])
        return "".join(reversed(chars))

    def ingest(self, *, device_id, idempotency_key, channel_id, sender, body):
        channel = self._channel(channel_id)
        with self.engine.connect() as connection:
            enabled = connection.execute(select(otp_channel.c.enabled).where(otp_channel.c.id == channel_id, otp_channel.c.deleted_at.is_(None))).scalar_one_or_none()
        if enabled is None:
            raise KeyError("CHANNEL_NOT_FOUND")
        if not enabled:
            raise ValueError("CHANNEL_RETIRED")
        if channel.device_id is not None and channel.device_id != device_id:
            raise PermissionError("DEVICE_CHANNEL_FORBIDDEN")
        parsed = parse_message(OtpMessage(sender=sender, body=body), channel.config)
        message_id = f"msg-{uuid4().hex}"
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        values = dict(
            id=message_id,
            device_id=device_id,
            idempotency_key=idempotency_key,
            channel_id=channel_id,
            code=None,
            status="AVAILABLE",
            created_at=now,
            expires_at=now + timedelta(minutes=self.get_queue(channel.queue_id).message_ttl_minutes),
            sender=sender,
            content=body,
        )
        try:
            with self.engine.begin() as connection:
                existing = connection.execute(select(otp_message).where(otp_message.c.device_id == device_id, otp_message.c.idempotency_key == idempotency_key)).mappings().one_or_none()
                if existing is not None:
                    self._ensure_same_message(existing, channel_id, sender, body)
                    return self._message(existing), True
                connection.execute(insert(otp_message).values(**values))
        except IntegrityError:
            # A concurrent retry inserted first; replay only if it is the same report.
            with self.engine.connect() as connection:
                existing = connection.execute(select(otp_message).where(otp_message.c.device_id == device_id, otp_message.c.idempotency_key == idempotency_key)).mappings().first()
            if existing is None:
                raise
            self._ensure_same_message(existing, channel_id, sender, body)
            return self._message(existing), True
        return StoredMessage(message_id, channel_id, idempotency_key, parsed, created_at=self._aware(now), expires_at=self._aware(values["expires_at"]), sender=sender, body=body), False

    @staticmethod
    def _ensure_same_message(existing, channel_id: str, sender: str, body: str) -> None:
        """A reused idempotency key must describe exactly the same report."""
        if (
            existing["channel_id"] != channel_id
            or existing.get("sender", "") != sender
            or existing.get("content", "") != body
        ):
            raise IdempotencyConflictError("IDEMPOTENCY_CONFLICT")

    def _message(self, row):
        return StoredMessage(
            row["id"], row["channel_id"], row["idempotency_key"], ParsedOtp(row["code"]),
            row["status"], self._aware(row["created_at"]), self._aware(row.get("expires_at")),
            self._aware(row.get("consumed_at")), row.get("consumer"), row.get("sender", ""), row.get("content", ""),
        )

    def wait_code(self, session_id: str):
        expired_session = False
        with self.engine.begin() as connection:
            session = connection.execute(select(otp_session).where(otp_session.c.id == session_id, otp_session.c.status == "WAITING").with_for_update()).mappings().one_or_none()
            if session is None:
                raise KeyError("SESSION_NOT_FOUND")
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            # Server-side expiry is authoritative; do not rely on SDK timing.
            if session.get("expires_at") and session["expires_at"] <= now:
                expired_session = True
                connection.execute(update(otp_session).where(otp_session.c.id == session_id).values(status="EXPIRED"))
                connection.execute(delete(otp_active_session).where(
                    otp_active_session.c.channel_id == session["channel_id"],
                    otp_active_session.c.session_id == session_id,
                ))
                connection.execute(delete(otp_active_phone_session).where(
                    otp_active_phone_session.c.session_id == session_id,
                ))
            else:
                connection.execute(update(otp_message).where(otp_message.c.status == "AVAILABLE", otp_message.c.expires_at <= now).values(status="EXPIRED"))
                channel = self._channel(session["channel_id"])
                queue = self.get_queue(channel.queue_id)
                order = otp_message.c.created_at.asc() if queue.consume_order == "FIFO" else otp_message.c.created_at.desc()
                message = connection.execute(
                    select(otp_message)
                    .where(
                        otp_message.c.channel_id == session["channel_id"],
                        otp_message.c.status == "AVAILABLE",
                        otp_message.c.created_at >= session["created_at"],
                    )
                    .order_by(order)
                    .limit(1)
                    .with_for_update()
                ).mappings().first()
                if message is None:
                    raise LookupError("OTP_TIMEOUT")
                connection.execute(update(otp_message).where(otp_message.c.id == message["id"], otp_message.c.status == "AVAILABLE").values(status="CONSUMED", consumed_at=now, consumer=session["execution_id"]))
                connection.execute(update(otp_session).where(otp_session.c.id == session_id).values(status="CLOSED"))
                connection.execute(delete(otp_active_session).where(
                    otp_active_session.c.channel_id == session["channel_id"],
                    otp_active_session.c.session_id == session_id,
                ))
                connection.execute(delete(otp_active_phone_session).where(
                    otp_active_phone_session.c.session_id == session_id,
                ))
                result = (self._message(message), message["content"])
        # Raise after commit so the expiry cleanup is persisted.
        if expired_session:
            raise SessionExpiredError("OTP_SESSION_EXPIRED")
        return result

    def consume(self, message_id: str):
        expired = False
        result = None
        with self.engine.begin() as connection:
            message = connection.execute(select(otp_message).where(otp_message.c.id == message_id)).mappings().one_or_none()
            if message is None:
                raise KeyError("MESSAGE_NOT_FOUND")
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            if message["status"] == "AVAILABLE" and message.get("expires_at") and message["expires_at"] <= now:
                connection.execute(update(otp_message).where(otp_message.c.id == message_id, otp_message.c.status == "AVAILABLE").values(status="EXPIRED"))
                expired = True
            elif message["status"] != "AVAILABLE":
                raise RuntimeError("OTP_ALREADY_CONSUMED")
            else:
                connection.execute(update(otp_message).where(otp_message.c.id == message_id, otp_message.c.status == "AVAILABLE").values(status="CONSUMED", consumed_at=now, consumer="manual"))
                result = self._message(message)
        if expired:
            raise RuntimeError("OTP_EXPIRED")
        return result

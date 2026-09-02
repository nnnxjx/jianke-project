from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, MetaData, String, Table, Text, UniqueConstraint

metadata = MetaData()

api_access_key = Table(
    "api_access_key",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("name", String(128), nullable=False),
    Column("access_key", String(64), nullable=False, unique=True),
    Column("secret_hash", String(64), nullable=False),
    Column("remark", String(500), nullable=False, default=""),
    Column("enabled", Boolean, nullable=False, default=True),
    Column("created_at", DateTime, nullable=False),
    Column("updated_at", DateTime, nullable=False),
    Column("last_used_at", DateTime, nullable=True),
)

otp_device = Table(
    "otp_device",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("name", String(128), nullable=False),
    Column("access_key_id", String(64), nullable=False),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("status", String(32), nullable=False, default="ACTIVE"),
    Column("created_at", DateTime, nullable=False),
    Column("last_seen_at", DateTime, nullable=True),
)

otp_queue = Table(
    "otp_queue",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("name", String(128), nullable=False, unique=True),
    Column("consume_order", String(16), nullable=False, default="FIFO"),
    Column("remark", String(500), nullable=False, default=""),
    Column("message_ttl_minutes", Integer, nullable=False, default=5),
    Column("enabled", Boolean, nullable=False, default=True),
    Column("created_at", DateTime, nullable=False),
)

otp_channel = Table(
    "otp_channel",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("device_id", String(64), ForeignKey("otp_device.id"), nullable=True),
    Column("phone_number", String(32), nullable=False),
    Column("queue_id", String(64), nullable=False),
    Column("sender_pattern", String(255), nullable=False),
    Column("keyword_patterns", Text, nullable=False),
    Column("code_regex", String(512), nullable=True),
    Column("ttl_seconds", Integer, nullable=False),
    Column("match_mode", String(32), nullable=False, default="CHANNEL_SERIAL"),
)

otp_message = Table(
    "otp_message",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("device_id", String(64), nullable=False),
    Column("idempotency_key", String(255), nullable=False),
    Column("channel_id", String(64), nullable=False),
    Column("code", String(32), nullable=True),
    Column("status", String(32), nullable=False, default="AVAILABLE"),
    Column("created_at", DateTime, nullable=False),
    Column("expires_at", DateTime, nullable=True),
    Column("consumed_at", DateTime, nullable=True),
    Column("consumer", String(128), nullable=True),
    Column("sender", String(255), nullable=False, default=""),
    Column("content", Text, nullable=False, default=""),
    UniqueConstraint("device_id", "idempotency_key", name="ux_otp_message_device_idempotency"),
)

otp_session = Table(
    "otp_session",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("channel_id", String(64), nullable=False),
    Column("execution_id", String(64), nullable=False),
    Column("status", String(32), nullable=False, default="WAITING"),
    Column("created_at", DateTime, nullable=False),
)

# MySQL has no PostgreSQL-style partial unique index. This table is the
# portable active-session guard: channel_id is unique while a session is live.
otp_active_session = Table(
    "otp_active_session",
    metadata,
    Column("channel_id", String(64), primary_key=True),
    Column("session_id", String(64), nullable=False, unique=True),
    Column("created_at", DateTime, nullable=False),
)

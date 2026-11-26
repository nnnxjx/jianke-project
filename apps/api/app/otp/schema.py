from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, MetaData, String, Table, Text, UniqueConstraint

metadata = MetaData()

api_access_key = Table(
    "api_access_key",
    metadata,
    Column("id", String(64), primary_key=True, comment="访问密钥 ID"),
    Column("name", String(128), nullable=False, comment="访问密钥名称"),
    Column("access_key", String(64), nullable=False, unique=True, comment="访问密钥"),
    Column("secret_hash", String(64), nullable=False, comment="密钥哈希值"),
    Column("remark", String(500), nullable=False, default="", comment="备注"),
    Column("enabled", Boolean, nullable=False, default=True, comment="是否启用"),
    Column("created_at", DateTime, nullable=False, comment="创建时间"),
    Column("updated_at", DateTime, nullable=False, comment="更新时间"),
    Column("last_used_at", DateTime, nullable=True, comment="最后使用时间"),
    comment="API访问密钥表",
)

otp_device = Table(
    "otp_device",
    metadata,
    Column("id", String(64), primary_key=True, comment="设备 ID"),
    Column("name", String(128), nullable=False, comment="设备名称"),
    Column("access_key_id", String(64), nullable=False, comment="关联访问密钥 ID"),
    Column("token_hash", String(64), nullable=False, unique=True, comment="设备令牌哈希值"),
    Column("status", String(32), nullable=False, default="ACTIVE", comment="设备状态"),
    Column("created_at", DateTime, nullable=False, comment="创建时间"),
    Column("last_seen_at", DateTime, nullable=True, comment="最后在线时间"),
    comment="OTP设备表",
)

otp_queue = Table(
    "otp_queue",
    metadata,
    Column("id", String(64), primary_key=True, comment="队列 ID"),
    Column("name", String(128), nullable=False, unique=True, comment="队列名称"),
    Column("consume_order", String(16), nullable=False, default="FIFO", comment="消费顺序"),
    Column("remark", String(500), nullable=False, default="", comment="备注"),
    Column("message_ttl_minutes", Integer, nullable=False, default=5, comment="消息有效期（分钟）"),
    Column("enabled", Boolean, nullable=False, default=True, comment="是否启用"),
    Column("created_at", DateTime, nullable=False, comment="创建时间"),
    comment="OTP队列表",
)

otp_channel = Table(
    "otp_channel",
    metadata,
    Column("id", String(64), primary_key=True, comment="通道 ID"),
    Column("device_id", String(64), ForeignKey("otp_device.id"), nullable=True, comment="关联设备 ID"),
    Column("phone_number", String(32), nullable=False, comment="手机号码"),
    Column("queue_id", String(64), nullable=False, comment="关联队列 ID"),
    Column("sender_pattern", String(255), nullable=False, comment="发送方匹配规则"),
    Column("keyword_patterns", Text, nullable=False, comment="短信关键字匹配规则"),
    Column("code_regex", String(512), nullable=True, comment="验证码正则表达式"),
    Column("ttl_seconds", Integer, nullable=False, comment="消息有效期（秒）"),
    Column("match_mode", String(32), nullable=False, default="CHANNEL_SERIAL", comment="匹配模式"),
    Column("enabled", Boolean, nullable=False, default=True, comment="通道启用状态，退役为false"),
    Column("deleted_at", DateTime, nullable=True, comment="软删除时间，NULL 表示未删除"),
    comment="OTP短信通道表",
)

otp_message = Table(
    "otp_message",
    metadata,
    Column("id", String(64), primary_key=True, comment="消息 ID"),
    Column("device_id", String(64), nullable=False, comment="上报设备 ID"),
    Column("idempotency_key", String(255), nullable=False, comment="幂等键"),
    Column("channel_id", String(64), nullable=False, comment="关联通道 ID"),
    Column("code", String(32), nullable=True, comment="验证码"),
    Column("status", String(32), nullable=False, default="AVAILABLE", comment="消息状态"),
    Column("created_at", DateTime, nullable=False, comment="创建时间"),
    Column("expires_at", DateTime, nullable=True, comment="失效时间"),
    Column("consumed_at", DateTime, nullable=True, comment="消费时间"),
    Column("consumer", String(128), nullable=True, comment="消费者标识"),
    Column("sender", String(255), nullable=False, default="", comment="短信发送方"),
    Column("content", Text, nullable=False, default="", comment="短信正文"),
    UniqueConstraint("device_id", "idempotency_key", name="ux_otp_message_device_idempotency"),
    comment="OTP消息表",
)

otp_session = Table(
    "otp_session",
    metadata,
    Column("id", String(64), primary_key=True, comment="会话 ID"),
    Column("channel_id", String(64), nullable=False, comment="关联通道 ID"),
    Column("execution_id", String(64), nullable=False, comment="关联任务执行 ID"),
    Column("status", String(32), nullable=False, default="WAITING", comment="会话状态"),
    Column("created_at", DateTime, nullable=False, comment="创建时间"),
    Column("expires_at", DateTime, nullable=True, comment="Session服务端到期时间UTC"),
    Column("request_id", String(64), nullable=True, comment="客户端幂等请求号"),
    UniqueConstraint("channel_id", "request_id", name="ux_otp_session_channel_request"),
    comment="OTP会话表",
)

# MySQL has no PostgreSQL-style partial unique index. This table is the
# portable active-session guard: channel_id is unique while a session is live.
otp_active_session = Table(
    "otp_active_session",
    metadata,
    Column("channel_id", String(64), primary_key=True, comment="通道 ID"),
    Column("session_id", String(64), nullable=False, unique=True, comment="活动会话 ID"),
    Column("created_at", DateTime, nullable=False, comment="创建时间"),
    comment="活动OTP会话锁表",
)

# TASK-020: 手机号级活动 Session 占用。phone_hash 为规范化手机号（E.164）的
# SHA-256，唯一约束由数据库保证；MySQL 是并发事实源，Redis 不作为唯一保证。
otp_active_phone_session = Table(
    "otp_active_phone_session",
    metadata,
    Column("id", String(26), primary_key=True, comment="主键，应用生成的26位ULID"),
    Column("phone_hash", String(64), nullable=False, unique=True, comment="规范化手机号的SHA-256十六进制值"),
    Column("session_id", String(64), nullable=False, index=True, comment="当前持有者Session ID"),
    Column("channel_id", String(64), nullable=False, comment="当前channel ID"),
    Column("created_at", DateTime, nullable=False, comment="占用开始时间UTC"),
    Column("expires_at", DateTime, nullable=False, comment="占用到期时间UTC"),
    comment="OTP手机号活动占用表",
)

CREATE TABLE IF NOT EXISTS otp_channel (
  id VARCHAR(64) NOT NULL PRIMARY KEY,
  phone_number VARCHAR(32) NOT NULL,
  queue_id VARCHAR(64) NOT NULL,
  sender_pattern VARCHAR(255) NOT NULL,
  keyword_patterns TEXT NOT NULL,
  code_regex VARCHAR(512) NOT NULL,
  ttl_seconds INT NOT NULL,
  match_mode VARCHAR(32) NOT NULL DEFAULT 'CHANNEL_SERIAL',
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  KEY ix_otp_channel_queue (queue_id),
  CONSTRAINT ck_otp_channel_mode CHECK (match_mode = 'CHANNEL_SERIAL')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='OTP短信通道表';

CREATE TABLE IF NOT EXISTS otp_message (
  id VARCHAR(64) NOT NULL PRIMARY KEY,
  device_id VARCHAR(64) NOT NULL,
  idempotency_key VARCHAR(255) NOT NULL,
  channel_id VARCHAR(64) NOT NULL,
  code VARCHAR(32) NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'AVAILABLE',
  created_at DATETIME(6) NOT NULL,
  UNIQUE KEY ux_otp_message_device_idempotency (device_id, idempotency_key),
  KEY ix_otp_message_match (channel_id, status, created_at),
  CONSTRAINT fk_otp_message_channel FOREIGN KEY (channel_id) REFERENCES otp_channel(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='OTP消息表';

CREATE TABLE IF NOT EXISTS otp_session (
  id VARCHAR(64) NOT NULL PRIMARY KEY,
  channel_id VARCHAR(64) NOT NULL,
  execution_id VARCHAR(64) NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'WAITING',
  created_at DATETIME(6) NOT NULL,
  KEY ix_otp_session_channel_status (channel_id, status),
  CONSTRAINT fk_otp_session_channel FOREIGN KEY (channel_id) REFERENCES otp_channel(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='OTP会话表';

-- MySQL has no PostgreSQL partial unique index. This table is the active-session guard.
CREATE TABLE IF NOT EXISTS otp_active_session (
  channel_id VARCHAR(64) NOT NULL PRIMARY KEY,
  session_id VARCHAR(64) NOT NULL UNIQUE,
  created_at DATETIME(6) NOT NULL,
  CONSTRAINT fk_otp_active_channel FOREIGN KEY (channel_id) REFERENCES otp_channel(id),
  CONSTRAINT fk_otp_active_session FOREIGN KEY (session_id) REFERENCES otp_session(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='活动OTP会话锁表';

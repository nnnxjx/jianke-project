-- RPA Platform 当前 OTP 数据库完整建表脚本 V2（含中文表注释和字段注释）。
-- MySQL 8.0+ / MariaDB 10.2+

CREATE TABLE IF NOT EXISTS api_access_key (
  id VARCHAR(64) NOT NULL PRIMARY KEY COMMENT '访问密钥 ID',
  name VARCHAR(128) NOT NULL COMMENT '访问密钥名称',
  access_key VARCHAR(64) NOT NULL COMMENT '访问密钥',
  secret_hash CHAR(64) NOT NULL COMMENT '密钥哈希值',
  remark VARCHAR(500) NOT NULL DEFAULT '' COMMENT '备注',
  enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否启用',
  created_at DATETIME(6) NOT NULL COMMENT '创建时间',
  updated_at DATETIME(6) NOT NULL COMMENT '更新时间',
  last_used_at DATETIME(6) NULL COMMENT '最后使用时间',
  UNIQUE KEY ux_api_access_key_value (access_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='API访问密钥表';

CREATE TABLE IF NOT EXISTS otp_device (
  id VARCHAR(64) NOT NULL PRIMARY KEY COMMENT '设备 ID',
  name VARCHAR(128) NOT NULL COMMENT '设备名称',
  access_key_id VARCHAR(64) NOT NULL COMMENT '关联访问密钥 ID',
  token_hash CHAR(64) NOT NULL COMMENT '设备令牌哈希值',
  status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE' COMMENT '设备状态',
  created_at DATETIME(6) NOT NULL COMMENT '创建时间',
  last_seen_at DATETIME(6) NULL COMMENT '最后在线时间',
  UNIQUE KEY ux_otp_device_token_hash (token_hash),
  KEY ix_otp_device_access_key (access_key_id),
  CONSTRAINT fk_otp_device_access_key FOREIGN KEY (access_key_id) REFERENCES api_access_key(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='OTP设备表';

CREATE TABLE IF NOT EXISTS otp_queue (
  id VARCHAR(64) NOT NULL PRIMARY KEY COMMENT '队列 ID',
  name VARCHAR(128) NOT NULL UNIQUE COMMENT '队列名称',
  consume_order VARCHAR(16) NOT NULL DEFAULT 'FIFO' COMMENT '消费顺序',
  remark VARCHAR(500) NOT NULL DEFAULT '' COMMENT '备注',
  message_ttl_minutes INT NOT NULL DEFAULT 5 COMMENT '消息有效期（分钟）',
  enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否启用',
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '创建时间',
  CONSTRAINT ck_otp_queue_order CHECK (consume_order IN ('FIFO', 'LIFO'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='OTP队列表';

CREATE TABLE IF NOT EXISTS otp_channel (
  id VARCHAR(64) NOT NULL PRIMARY KEY COMMENT '通道 ID',
  device_id VARCHAR(64) NULL COMMENT '关联设备 ID',
  phone_number VARCHAR(32) NOT NULL COMMENT '手机号码',
  queue_id VARCHAR(64) NOT NULL COMMENT '关联队列 ID',
  sender_pattern VARCHAR(255) NOT NULL COMMENT '发送方匹配规则',
  keyword_patterns TEXT NOT NULL COMMENT '短信关键字匹配规则',
  code_regex VARCHAR(512) NULL COMMENT '验证码正则表达式',
  ttl_seconds INT NOT NULL COMMENT '消息有效期（秒）',
  match_mode VARCHAR(32) NOT NULL DEFAULT 'CHANNEL_SERIAL' COMMENT '匹配模式',
  enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '通道启用状态，退役为0',
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '创建时间',
  KEY ix_otp_channel_queue (queue_id),
  KEY ix_otp_channel_device (device_id),
  CONSTRAINT ck_otp_channel_mode CHECK (match_mode = 'CHANNEL_SERIAL'),
  CONSTRAINT fk_otp_channel_queue FOREIGN KEY (queue_id) REFERENCES otp_queue(id),
  CONSTRAINT fk_otp_channel_device FOREIGN KEY (device_id) REFERENCES otp_device(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='OTP短信通道表';

CREATE TABLE IF NOT EXISTS otp_message (
  id VARCHAR(64) NOT NULL PRIMARY KEY COMMENT '消息 ID',
  device_id VARCHAR(64) NOT NULL COMMENT '上报设备 ID',
  idempotency_key VARCHAR(255) NOT NULL COMMENT '幂等键',
  channel_id VARCHAR(64) NOT NULL COMMENT '关联通道 ID',
  code VARCHAR(32) NULL COMMENT '验证码',
  status VARCHAR(32) NOT NULL DEFAULT 'AVAILABLE' COMMENT '消息状态',
  created_at DATETIME(6) NOT NULL COMMENT '创建时间',
  expires_at DATETIME(6) NULL COMMENT '失效时间',
  consumed_at DATETIME(6) NULL COMMENT '消费时间',
  consumer VARCHAR(128) NULL COMMENT '消费者标识',
  sender VARCHAR(255) NOT NULL DEFAULT '' COMMENT '短信发送方',
  content TEXT NOT NULL DEFAULT '' COMMENT '短信正文',
  UNIQUE KEY ux_otp_message_device_idempotency (device_id, idempotency_key),
  KEY ix_otp_message_match (channel_id, status, created_at),
  CONSTRAINT fk_otp_message_channel FOREIGN KEY (channel_id) REFERENCES otp_channel(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='OTP消息表';

CREATE TABLE IF NOT EXISTS otp_session (
  id VARCHAR(64) NOT NULL PRIMARY KEY COMMENT '会话 ID',
  channel_id VARCHAR(64) NOT NULL COMMENT '关联通道 ID',
  execution_id VARCHAR(64) NOT NULL COMMENT '关联任务执行 ID',
  status VARCHAR(32) NOT NULL DEFAULT 'WAITING' COMMENT '会话状态',
  created_at DATETIME(6) NOT NULL COMMENT '创建时间',
  expires_at DATETIME(6) NULL COMMENT 'Session服务端到期时间UTC',
  request_id VARCHAR(64) NULL COMMENT '客户端幂等请求号',
  KEY ix_otp_session_channel_status (channel_id, status),
  UNIQUE KEY ux_otp_session_channel_request (channel_id, request_id),
  CONSTRAINT fk_otp_session_channel FOREIGN KEY (channel_id) REFERENCES otp_channel(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='OTP会话表';

CREATE TABLE IF NOT EXISTS otp_active_session (
  channel_id VARCHAR(64) NOT NULL PRIMARY KEY COMMENT '通道 ID',
  session_id VARCHAR(64) NOT NULL UNIQUE COMMENT '活动会话 ID',
  created_at DATETIME(6) NOT NULL COMMENT '创建时间',
  CONSTRAINT fk_otp_active_channel FOREIGN KEY (channel_id) REFERENCES otp_channel(id),
  CONSTRAINT fk_otp_active_session FOREIGN KEY (session_id) REFERENCES otp_session(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='活动OTP会话锁表';

-- TASK-020: 手机号级活动 Session 占用，唯一约束负责最终并发互斥。
CREATE TABLE IF NOT EXISTS otp_active_phone_session (
  id VARCHAR(26) NOT NULL COMMENT '主键，应用生成的26位ULID',
  phone_hash CHAR(64) NOT NULL COMMENT '规范化手机号的SHA-256十六进制值',
  session_id VARCHAR(64) NOT NULL COMMENT '当前持有者Session ID',
  channel_id VARCHAR(64) NOT NULL COMMENT '当前channel ID',
  created_at DATETIME(6) NOT NULL COMMENT '占用开始时间UTC',
  expires_at DATETIME(6) NOT NULL COMMENT '占用到期时间UTC',
  PRIMARY KEY (id),
  UNIQUE KEY ux_otp_active_phone_hash (phone_hash),
  KEY ix_otp_active_phone_session_id (session_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='OTP手机号活动占用表';

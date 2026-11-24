-- TASK-020: 单手机号多队列改造——手机号级活动 Session 占用。
-- 新增迁移，不修改已发布迁移。MySQL 8.0+ / MariaDB 10.2+
-- 手机号明文不落库，phone_hash 为规范化手机号（E.164）的 SHA-256 十六进制值。

ALTER TABLE otp_session
  ADD COLUMN expires_at DATETIME(6) NULL COMMENT 'Session服务端到期时间UTC' AFTER created_at;

ALTER TABLE otp_channel
  ADD COLUMN enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '通道启用状态：1启用，0退役' AFTER match_mode;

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

-- 数据修复说明（须在部署前评估，不在本迁移内自动删数据）：
-- 1. 排查同一 phone_hash 是否已有多个活动 Session；存在时先关闭旧 Session、等待排空或人工处理。
-- 2. 排查规范化后重复手机号的 channel，确认保留策略后再开放 App 多 channel 配置。
-- 3. 多 channel 数据存在后不能直接回退到仅 channel 互斥的旧服务继续接收新 Session。

-- 回滚（仅在无新占用数据时手工执行，勿直接粘贴本文件）：
-- 1) DROP TABLE otp_active_phone_session
-- 2) ALTER TABLE otp_session DROP COLUMN expires_at

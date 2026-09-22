CREATE TABLE IF NOT EXISTS otp_queue (
  id VARCHAR(64) NOT NULL PRIMARY KEY,
  name VARCHAR(128) NOT NULL UNIQUE,
  consume_order VARCHAR(16) NOT NULL DEFAULT 'FIFO',
  remark VARCHAR(500) NOT NULL DEFAULT '',
  message_ttl_minutes INT NOT NULL DEFAULT 5,
  enabled TINYINT(1) NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  CONSTRAINT ck_otp_queue_order CHECK (consume_order IN ('FIFO', 'LIFO'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='OTP队列表';

ALTER TABLE otp_message
  ADD COLUMN expires_at DATETIME(6) NULL AFTER created_at,
  ADD COLUMN consumed_at DATETIME(6) NULL AFTER expires_at,
  ADD COLUMN consumer VARCHAR(128) NULL AFTER consumed_at,
  ADD COLUMN sender VARCHAR(255) NOT NULL DEFAULT '' AFTER consumer,
  ADD COLUMN content TEXT NULL AFTER sender;

INSERT IGNORE INTO otp_queue (id, name, consume_order, remark, message_ttl_minutes, enabled, created_at)
SELECT DISTINCT queue_id, queue_id, 'FIFO', '', 5, 1, CURRENT_TIMESTAMP(6)
FROM otp_channel;

ALTER TABLE otp_channel
  ADD CONSTRAINT fk_otp_channel_queue FOREIGN KEY (queue_id) REFERENCES otp_queue(id);

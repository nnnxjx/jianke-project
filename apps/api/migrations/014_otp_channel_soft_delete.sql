ALTER TABLE otp_channel ADD COLUMN deleted_at DATETIME(6) NULL COMMENT '软删除时间，NULL 表示未删除';

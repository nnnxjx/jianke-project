ALTER TABLE execution_log
  ADD COLUMN event_id VARCHAR(64) NULL COMMENT '执行内稳定日志标识，旧日志可为空' AFTER seq,
  ADD COLUMN payload_hash CHAR(64) NULL COMMENT '规范化日志内容 SHA-256，用于重传冲突校验' AFTER event_id;

CREATE UNIQUE INDEX uk_execution_log_event ON execution_log (execution_id, event_id);

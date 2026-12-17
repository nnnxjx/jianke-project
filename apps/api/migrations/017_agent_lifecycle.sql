ALTER TABLE agent_device
  MODIFY COLUMN fingerprint_hash CHAR(64) NULL COMMENT '设备指纹 SHA-256，用于唯一索引和快速查询',
  ADD COLUMN deleted_at DATETIME(6) NULL COMMENT '删除时间 UTC';

ALTER TABLE agent_bind_code
  ADD COLUMN target_agent_id VARCHAR(26) NULL COMMENT '重新绑定目标机器人 ID',
  ADD KEY ix_agent_bind_code_target_agent (target_agent_id);

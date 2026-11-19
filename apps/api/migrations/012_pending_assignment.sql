-- SVC 无指定 Agent 时先创建待分配执行，由 Scheduler 后续分配。
ALTER TABLE task_plan MODIFY COLUMN agent_id VARCHAR(26) NULL COMMENT '待分配或固定执行 Agent ID';
ALTER TABLE task_execution MODIFY COLUMN status
ENUM('PENDING_ASSIGNMENT','QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED')
NOT NULL DEFAULT 'QUEUED' COMMENT '执行状态：待分配、排队、运行中、成功、失败、取消';

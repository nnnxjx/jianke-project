UPDATE task_execution
SET status='CANCELLED', agent_id=NULL, lease_token_hash=NULL, lease_until=NULL,
    finished_at=COALESCE(finished_at, CURRENT_TIMESTAMP(6))
WHERE status IN ('LEASED','PREPARING','CANCELLING') AND started_at IS NULL AND cancel_requested_at IS NOT NULL;

UPDATE task_execution
SET status='RUNNING', started_at=COALESCE(started_at,
    (SELECT MIN(log.event_time) FROM execution_log AS log
     WHERE log.execution_id=task_execution.id AND log.event='execution.claimed'), created_at)
WHERE status IN ('LEASED','PREPARING','CANCELLING') AND cancel_requested_at IS NULL;

UPDATE task_execution
SET status='RUNNING', started_at=COALESCE(started_at,
    (SELECT MIN(log.event_time) FROM execution_log AS log
     WHERE log.execution_id=task_execution.id AND log.event='execution.claimed'), created_at)
WHERE status IN ('LEASED','PREPARING','CANCELLING') AND started_at IS NOT NULL;

UPDATE task_execution
SET status='FAILED', error_code=COALESCE(error_code,'AGENT_LEASE_EXPIRED'),
    finished_at=COALESCE(finished_at,CURRENT_TIMESTAMP(6)), lease_token_hash=NULL, lease_until=NULL
WHERE status='LOST';

UPDATE task_execution
SET status='FAILED', error_code=COALESCE(error_code,'VERSION_UNAVAILABLE'),
    finished_at=COALESCE(finished_at,CURRENT_TIMESTAMP(6))
WHERE status='VERSION_UNAVAILABLE';

ALTER TABLE task_execution MODIFY COLUMN status
ENUM('QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED')
NOT NULL DEFAULT 'QUEUED' COMMENT '执行状态：排队、运行中、成功、失败、取消';

ALTER TABLE task_plan ADD COLUMN scheduled_at DATETIME(6) NULL COMMENT '指定时间单次执行的原定时间 UTC';
ALTER TABLE task_plan MODIFY COLUMN trigger_type ENUM('IMMEDIATE','SCHEDULED','CRON') NOT NULL COMMENT '触发类型，立即执行、指定时间单次或 Cron';
ALTER TABLE task_plan DROP CONSTRAINT ck_plan_trigger_cron;
ALTER TABLE task_plan ADD CONSTRAINT ck_plan_trigger_cron CHECK ((trigger_type = 'CRON' AND cron_expression IS NOT NULL AND scheduled_at IS NULL) OR (trigger_type = 'IMMEDIATE' AND cron_expression IS NULL AND scheduled_at IS NULL) OR (trigger_type = 'SCHEDULED' AND cron_expression IS NULL AND scheduled_at IS NOT NULL));

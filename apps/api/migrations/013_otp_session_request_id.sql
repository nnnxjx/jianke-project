-- TASK-021: Session 创建幂等。同 channel + 同 request_id 的活动 Session 直接复用，
-- 避免网络响应丢失后重复申请占用。request_id 可空，空值不参与幂等。
-- MySQL 8.0+ / MariaDB 10.2+；不修改已发布迁移。

ALTER TABLE otp_session
  ADD COLUMN request_id VARCHAR(64) NULL COMMENT '客户端幂等请求号' AFTER expires_at;

ALTER TABLE otp_session
  ADD UNIQUE KEY ux_otp_session_channel_request (channel_id, request_id);

-- 数据修复说明：request_id 为新增可空列，历史数据保持 NULL，不参与幂等，无需回填。
-- 同一 channel_id + request_id 的历史重复行不存在（列新增），若后续手工回填需先去重。

-- 回滚（仅在无新数据时手工执行，勿直接粘贴本文件）：
-- 1) ALTER TABLE otp_session DROP INDEX ux_otp_session_channel_request
-- 2) ALTER TABLE otp_session DROP COLUMN request_id

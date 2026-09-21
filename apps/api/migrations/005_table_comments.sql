-- 为已存在的 OTP 表补充中文表描述；重复执行安全。
ALTER TABLE api_access_key COMMENT='API访问密钥表';
ALTER TABLE otp_device COMMENT='OTP设备表';
ALTER TABLE otp_queue COMMENT='OTP队列表';
ALTER TABLE otp_channel COMMENT='OTP短信通道表';
ALTER TABLE otp_message COMMENT='OTP消息表';
ALTER TABLE otp_session COMMENT='OTP会话表';
ALTER TABLE otp_active_session COMMENT='活动OTP会话锁表';

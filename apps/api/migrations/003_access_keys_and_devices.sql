CREATE TABLE IF NOT EXISTS api_access_key (
  id VARCHAR(64) NOT NULL PRIMARY KEY,
  name VARCHAR(128) NOT NULL,
  access_key VARCHAR(64) NOT NULL,
  secret_hash CHAR(64) NOT NULL,
  remark VARCHAR(500) NOT NULL DEFAULT '',
  enabled TINYINT(1) NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL,
  updated_at DATETIME(6) NOT NULL,
  last_used_at DATETIME(6) NULL,
  UNIQUE KEY ux_api_access_key_value (access_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='API访问密钥表';

CREATE TABLE IF NOT EXISTS otp_device (
  id VARCHAR(64) NOT NULL PRIMARY KEY,
  name VARCHAR(128) NOT NULL,
  access_key_id VARCHAR(64) NOT NULL,
  token_hash CHAR(64) NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
  created_at DATETIME(6) NOT NULL,
  last_seen_at DATETIME(6) NULL,
  UNIQUE KEY ux_otp_device_token_hash (token_hash),
  KEY ix_otp_device_access_key (access_key_id),
  CONSTRAINT fk_otp_device_access_key FOREIGN KEY (access_key_id) REFERENCES api_access_key(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='OTP设备表';

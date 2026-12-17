CREATE TABLE IF NOT EXISTS process (
  id VARCHAR(26) NOT NULL COMMENT '流程主键，应用生成的 ULID',
  code VARCHAR(64) NOT NULL COMMENT '流程编码，创建后不可修改',
  name VARCHAR(128) NOT NULL COMMENT '流程展示名称',
  description VARCHAR(1000) NOT NULL DEFAULT '' COMMENT '流程说明',
  owner VARCHAR(128) NOT NULL DEFAULT '' COMMENT '流程负责人或团队',
  enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否允许新建计划和触发执行',
  created_at DATETIME(6) NOT NULL COMMENT '创建时间，UTC',
  updated_at DATETIME(6) NOT NULL COMMENT '最后更新时间，UTC',
  PRIMARY KEY (id),
  UNIQUE KEY uk_process_code (code),
  KEY ix_process_enabled (enabled, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='RPA流程目录表';

CREATE TABLE IF NOT EXISTS process_version (
  id VARCHAR(26) NOT NULL COMMENT '流程版本主键，应用生成的 ULID',
  process_id VARCHAR(26) NOT NULL COMMENT '所属流程 ID',
  version VARCHAR(32) NOT NULL COMMENT '流程版本号，同一流程内唯一',
  published_sequence BIGINT NOT NULL AUTO_INCREMENT COMMENT '服务端发布顺序号，用于选择最新版本',
  status ENUM('PUBLISHED','RETIRED') NOT NULL DEFAULT 'PUBLISHED' COMMENT '版本状态，上传校验成功即发布，删除后归档',
  artifact_key VARCHAR(500) NOT NULL COMMENT '流程 ZIP 在 COS 中的对象路径',
  artifact_sha256 CHAR(64) NOT NULL COMMENT '流程 ZIP 的 SHA-256 内容指纹',
  artifact_size BIGINT UNSIGNED NOT NULL COMMENT '流程 ZIP 大小，单位字节',
  manifest_json JSON NOT NULL COMMENT '已校验的 rpa.yaml manifest 快照',
  parameter_schema_json JSON NOT NULL COMMENT '输入参数 JSON Schema 快照',
  result_schema_json JSON NULL COMMENT '输出结果 JSON Schema 快照',
  published_at DATETIME(6) NOT NULL COMMENT '进入 PUBLISHED 的时间，UTC',
  retired_at DATETIME(6) NULL COMMENT '进入 RETIRED 的时间，UTC',
  created_by VARCHAR(128) NOT NULL COMMENT '上传并发布该版本的用户名快照',
  PRIMARY KEY (id),
  UNIQUE KEY uk_process_version (process_id, version),
  UNIQUE KEY uk_process_version_sequence (published_sequence),
  UNIQUE KEY uk_process_artifact_sha256 (artifact_sha256),
  KEY ix_process_version_latest (process_id, status, published_sequence)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='RPA流程版本表';

CREATE TABLE IF NOT EXISTS agent_device (
  id VARCHAR(26) NOT NULL COMMENT 'Agent 设备主键，应用生成的 ULID',
  name VARCHAR(128) NOT NULL COMMENT '设备显示名称',
  fingerprint VARCHAR(256) NOT NULL COMMENT '设备指纹，用于识别同一台机器',
  fingerprint_hash CHAR(64) NULL COMMENT '设备指纹 SHA-256，用于唯一索引和快速查询',
  agent_version VARCHAR(64) NOT NULL DEFAULT '' COMMENT 'Agent 客户端版本',
  status ENUM('PENDING','ONLINE','OFFLINE','REVOKED') NOT NULL DEFAULT 'PENDING' COMMENT '设备连接状态',
  receive_enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否允许领取新任务',
  os VARCHAR(32) NOT NULL DEFAULT 'windows' COMMENT '操作系统类型',
  arch VARCHAR(32) NOT NULL DEFAULT 'x64' COMMENT 'CPU 架构',
  capabilities_json JSON NOT NULL COMMENT '设备能力摘要，如磁盘、会话和协议能力',
  browsers_json JSON NOT NULL COMMENT 'Chrome/Sincerely 的版本、路径和支持协议',
  interactive_session TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否存在可操作的 Windows 用户会话',
  last_seen_at DATETIME(6) NULL COMMENT '最近一次心跳时间，UTC',
  deleted_at DATETIME(6) NULL COMMENT '删除时间 UTC',
  token_hash CHAR(64) NULL COMMENT '设备 Token 的 SHA-256 哈希，服务端不保存明文',
  created_at DATETIME(6) NOT NULL COMMENT '设备创建时间，UTC',
  updated_at DATETIME(6) NOT NULL COMMENT '设备信息更新时间，UTC',
  PRIMARY KEY (id),
  UNIQUE KEY uk_agent_fingerprint_hash (fingerprint_hash),
  KEY ix_agent_status_heartbeat (status, receive_enabled, last_seen_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Windows桌面Agent设备表';

CREATE TABLE IF NOT EXISTS agent_bind_code (
  id VARCHAR(26) NOT NULL COMMENT '绑定码记录主键，应用生成的 ULID',
  code_hash CHAR(64) NOT NULL COMMENT '一次性绑定码的 SHA-256 哈希，不保存明文绑定码',
  created_by VARCHAR(128) NOT NULL COMMENT '生成绑定码的用户名快照',
  created_at DATETIME(6) NOT NULL COMMENT '绑定码创建时间，UTC',
  expires_at DATETIME(6) NOT NULL COMMENT '绑定码过期时间，UTC',
  used_at DATETIME(6) NULL COMMENT '绑定码兑换时间，UTC',
  target_agent_id VARCHAR(26) NULL COMMENT '重新绑定目标机器人 ID',
  used_agent_id VARCHAR(26) NULL COMMENT '兑换该绑定码的 Agent ID',
  PRIMARY KEY (id),
  UNIQUE KEY uk_agent_bind_code_hash (code_hash),
  KEY ix_agent_bind_code_expiry (expires_at, used_at),
  KEY ix_agent_bind_code_agent (used_agent_id),
  KEY ix_agent_bind_code_target_agent (target_agent_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Agent一次性绑定码表';

CREATE TABLE IF NOT EXISTS task_plan (
  id VARCHAR(26) NOT NULL COMMENT '任务计划主键，应用生成的 ULID',
  process_id VARCHAR(26) NOT NULL COMMENT '流程 ID',
  process_version_id VARCHAR(26) NOT NULL COMMENT '创建计划时解析并固定的流程版本 ID',
  agent_id VARCHAR(26) NULL COMMENT '待分配或固定执行 Agent ID',
  name VARCHAR(128) NOT NULL COMMENT '计划名称',
  trigger_type ENUM('IMMEDIATE','CRON') NOT NULL COMMENT '触发类型，立即执行或 Cron',
  cron_expression VARCHAR(128) NULL COMMENT 'Cron 表达式，IMMEDIATE 时为空',
  parameters_json JSON NOT NULL COMMENT '计划参数快照，敏感值加密后保存',
  browser_json JSON NOT NULL COMMENT '浏览器选择和运行策略快照',
  enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否继续生成新执行',
  next_fire_at DATETIME(6) NULL COMMENT '下一次 Cron 触发时间，UTC',
  last_fire_at DATETIME(6) NULL COMMENT '上一次 Cron 处理时间，UTC',
  created_by VARCHAR(128) NOT NULL COMMENT '计划创建用户名快照',
  created_at DATETIME(6) NOT NULL COMMENT '计划创建时间，UTC',
  updated_at DATETIME(6) NOT NULL COMMENT '计划更新时间，UTC',
  PRIMARY KEY (id),
  KEY ix_plan_scheduler (enabled, trigger_type, next_fire_at),
  KEY ix_plan_agent (agent_id, enabled),
  KEY ix_plan_process_version (process_id, process_version_id),
  CONSTRAINT ck_plan_trigger_cron CHECK ((trigger_type = 'CRON' AND cron_expression IS NOT NULL) OR (trigger_type = 'IMMEDIATE' AND cron_expression IS NULL))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='RPA任务计划表';

CREATE TABLE IF NOT EXISTS task_execution (
  id VARCHAR(26) NOT NULL COMMENT '任务执行主键，应用生成的 ULID',
  plan_id VARCHAR(26) NULL COMMENT '来源计划 ID',
  request_id VARCHAR(128) NOT NULL COMMENT '客户端幂等请求号，防止重复创建执行',
  request_id_hash CHAR(64) NOT NULL COMMENT '客户端幂等请求号 SHA-256，用于唯一索引',
  scheduled_fire_time DATETIME(6) NULL COMMENT 'Cron 原定触发时间，UTC；手工执行为空',
  process_version_id VARCHAR(26) NOT NULL COMMENT '本次实际使用的流程版本 ID',
  artifact_sha256 CHAR(64) NOT NULL COMMENT '本次实际使用流程包的 SHA-256 指纹',
  agent_id VARCHAR(26) NULL COMMENT '领取并执行该任务的 Agent ID',
  status ENUM('PENDING_ASSIGNMENT','QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED') NOT NULL DEFAULT 'QUEUED' COMMENT '任务执行状态：待分配、排队、运行中、成功、失败、取消',
  attempt INT UNSIGNED NOT NULL DEFAULT 1 COMMENT '执行尝试次数，MVP 固定为 1',
  lease_token_hash CHAR(64) NULL COMMENT '当前租约 Token 的 SHA-256 哈希',
  lease_generation BIGINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '租约 fencing 递增版本',
  lease_until DATETIME(6) NULL COMMENT '当前租约过期时间，UTC',
  exit_code INT NULL COMMENT 'Python 进程退出码',
  error_code VARCHAR(64) NULL COMMENT '稳定错误码',
  error_message VARCHAR(2000) NULL COMMENT '脱敏错误摘要',
  input_snapshot_json JSON NOT NULL COMMENT '执行时实际输入参数快照，敏感值加密或掩码',
  output_snapshot_json JSON NULL COMMENT '通过结果 Schema 校验后的输出快照',
  cancel_requested_at DATETIME(6) NULL COMMENT '取消请求时间，UTC',
  started_at DATETIME(6) NULL COMMENT '开始准备或运行时间，UTC',
  finished_at DATETIME(6) NULL COMMENT '结束时间，UTC',
  created_at DATETIME(6) NOT NULL COMMENT '执行记录创建时间，UTC',
  PRIMARY KEY (id),
  UNIQUE KEY uk_execution_request_hash (request_id_hash),
  UNIQUE KEY uk_execution_schedule (plan_id, scheduled_fire_time),
  KEY ix_execution_queue (status, created_at),
  KEY ix_execution_agent (agent_id, status, created_at),
  KEY ix_execution_version (process_version_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='RPA任务执行表';

CREATE TABLE IF NOT EXISTS execution_log (
  execution_id VARCHAR(26) NOT NULL COMMENT '任务执行 ID',
  seq BIGINT UNSIGNED NOT NULL COMMENT '单次执行内从 1 开始递增的日志序号',
  event_time DATETIME(6) NOT NULL COMMENT '事件发生时间，UTC',
  log_source VARCHAR(16) NOT NULL DEFAULT 'PROCESS' COMMENT '日志来源，PLATFORM表示平台日志，PROCESS表示流程日志',
  level VARCHAR(16) NOT NULL COMMENT '日志级别，如 INFO/WARN/ERROR',
  event VARCHAR(128) NOT NULL COMMENT '结构化事件名称，不表示日志来源',
  message TEXT NOT NULL COMMENT '脱敏后的日志消息',
  step VARCHAR(128) NULL COMMENT '业务步骤名称',
  fields_json JSON NOT NULL COMMENT '结构化字段，敏感值必须脱敏',
  ingested_at DATETIME(6) NOT NULL COMMENT '服务端接收时间，UTC',
  PRIMARY KEY (execution_id, seq),
  KEY ix_execution_log_time (execution_id, event_time),
  CONSTRAINT ck_execution_log_source CHECK (log_source IN ('PLATFORM','PROCESS'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务执行日志表';

CREATE TABLE IF NOT EXISTS execution_artifact (
  id VARCHAR(26) NOT NULL COMMENT '运行文件记录主键，应用生成的 ULID',
  execution_id VARCHAR(26) NOT NULL COMMENT '所属任务执行 ID',
  type VARCHAR(32) NOT NULL COMMENT '文件类型，如 SCREENSHOT/HTML/DOWNLOAD/RESULT_FILE/LOG_ARCHIVE',
  file_name VARCHAR(255) NOT NULL COMMENT '原始文件名或展示名称',
  object_key VARCHAR(500) NOT NULL COMMENT '文件在 COS 中的对象路径',
  object_key_hash CHAR(64) NOT NULL COMMENT 'COS 对象路径 SHA-256，用于幂等唯一索引',
  sha256 CHAR(64) NOT NULL COMMENT '文件内容 SHA-256 指纹',
  size_bytes BIGINT UNSIGNED NOT NULL COMMENT '文件大小，单位字节',
  content_type VARCHAR(128) NOT NULL DEFAULT 'application/octet-stream' COMMENT '文件 MIME 类型',
  created_at DATETIME(6) NOT NULL COMMENT '文件登记时间，UTC',
  PRIMARY KEY (id),
  UNIQUE KEY uk_execution_artifact_object_hash (execution_id, object_key_hash),
  KEY ix_execution_artifact_type (execution_id, type, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务运行文件元数据表';

CREATE TABLE IF NOT EXISTS scheduler_lock (
  lock_name VARCHAR(64) NOT NULL COMMENT '锁名称，MVP 固定为 cron',
  owner_id VARCHAR(128) NOT NULL COMMENT '当前持有锁的 API Pod 标识',
  lease_until DATETIME(6) NOT NULL COMMENT 'Scheduler leader 租约过期时间，UTC',
  updated_at DATETIME(6) NOT NULL COMMENT '租约最后更新时间，UTC',
  PRIMARY KEY (lock_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Scheduler leader租约表';

CREATE TABLE IF NOT EXISTS audit_event (
  id VARCHAR(26) NOT NULL COMMENT '审计事件主键，应用生成的 ULID',
  actor_type VARCHAR(32) NOT NULL COMMENT '操作者类型，如 USER/AGENT/SYSTEM',
  actor_id VARCHAR(64) NULL COMMENT '操作者 ID，系统操作可为空',
  action VARCHAR(128) NOT NULL COMMENT '操作名称',
  resource_type VARCHAR(64) NOT NULL COMMENT '资源类型，如 PROCESS/TASK_PLAN/AGENT',
  resource_id VARCHAR(26) NULL COMMENT '资源 ID',
  before_json JSON NULL COMMENT '变更前快照，敏感值需脱敏',
  after_json JSON NULL COMMENT '变更后快照，敏感值需脱敏',
  trace_id VARCHAR(64) NULL COMMENT '链路追踪 ID',
  created_at DATETIME(6) NOT NULL COMMENT '审计时间，UTC',
  PRIMARY KEY (id),
  KEY ix_audit_resource (resource_type, resource_id, created_at),
  KEY ix_audit_time (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='RPA操作审计事件表';



-- 015_shop_profile: shop runtime resources and compatibility columns
-- 店铺绑定、共享Profile和登录配置；无物理外键。旧任务默认LEGACY。

CREATE TABLE IF NOT EXISTS shop_agent_binding (
	id VARCHAR(26) NOT NULL COMMENT '资源主键，应用生成ULID',
	origin_type VARCHAR(128) NOT NULL COMMENT '上游店铺唯一标识，保留原始字符串',
	origin_type_hash CHAR(64) NOT NULL COMMENT '店铺唯一标识SHA256哈希',
	created_by VARCHAR(128) NOT NULL COMMENT '创建用户名快照',
	updated_by VARCHAR(128) NOT NULL COMMENT '最近修改用户名快照',
	created_at DATETIME(6) NOT NULL COMMENT '创建时间UTC',
	updated_at DATETIME(6) NOT NULL COMMENT '最近修改时间UTC',
	agent_id VARCHAR(26) NOT NULL COMMENT '固定执行Agent主键，无物理外键',
	status VARCHAR(16) NOT NULL COMMENT '绑定状态ACTIVE或MIGRATING' DEFAULT 'ACTIVE',
	revision BIGINT NOT NULL COMMENT '绑定代次，迁移成功后递增' DEFAULT '1',
	migration_id VARCHAR(26) COMMENT '最近迁移操作ULID',
	migration_target_agent_id VARCHAR(26) COMMENT '迁移目标Agent，完成前不替换当前机器',
	migration_started_at DATETIME(6) COMMENT '当前迁移开始时间UTC',
	PRIMARY KEY (id),
	KEY ix_shop_binding_agent_status (agent_id, status),
	UNIQUE KEY uk_shop_binding_origin_hash (origin_type_hash)
)CHARSET=utf8mb4 ENGINE=InnoDB COMMENT='跨流程共享的店铺固定Agent绑定' COLLATE utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS shop_browser_profile (
	id VARCHAR(26) NOT NULL COMMENT '资源主键，应用生成ULID',
	origin_type VARCHAR(128) NOT NULL COMMENT '上游店铺唯一标识，保留原始字符串',
	origin_type_hash CHAR(64) NOT NULL COMMENT '店铺唯一标识SHA256哈希',
	created_by VARCHAR(128) NOT NULL COMMENT '创建用户名快照',
	updated_by VARCHAR(128) NOT NULL COMMENT '最近修改用户名快照',
	created_at DATETIME(6) NOT NULL COMMENT '创建时间UTC',
	updated_at DATETIME(6) NOT NULL COMMENT '最近修改时间UTC',
	browser_type VARCHAR(32) NOT NULL COMMENT '共享浏览器类型chrome或sincerely',
	generation BIGINT NOT NULL COMMENT 'Profile重建代次' DEFAULT '1',
	environment_revision BIGINT NOT NULL COMMENT '本机运行用户环境代次' DEFAULT '1',
	status VARCHAR(16) NOT NULL COMMENT 'Profile资源状态READY或MAINTENANCE，不承诺登录有效' DEFAULT 'READY',
	PRIMARY KEY (id),
	UNIQUE KEY uk_shop_profile_origin_hash (origin_type_hash)
)CHARSET=utf8mb4 ENGINE=InnoDB COMMENT='店铺共享浏览器Profile资源，不保存Cookie' COLLATE utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS shop_login_config (
	id VARCHAR(26) NOT NULL COMMENT '资源主键，应用生成ULID',
	origin_type VARCHAR(128) NOT NULL COMMENT '上游店铺唯一标识，保留原始字符串',
	origin_type_hash CHAR(64) NOT NULL COMMENT '店铺唯一标识SHA256哈希',
	created_by VARCHAR(128) NOT NULL COMMENT '创建用户名快照',
	updated_by VARCHAR(128) NOT NULL COMMENT '最近修改用户名快照',
	created_at DATETIME(6) NOT NULL COMMENT '创建时间UTC',
	updated_at DATETIME(6) NOT NULL COMMENT '最近修改时间UTC',
	login_method VARCHAR(32) NOT NULL COMMENT '默认登录方式',
	login_account VARCHAR(256) NOT NULL COMMENT '默认登录账号' DEFAULT '',
	password_ciphertext TEXT COMMENT '由Nacos Fernet密钥加密的页面录入密码，不回显不写执行快照',
	login_phone VARCHAR(32) NOT NULL COMMENT '默认登录手机号' DEFAULT '',
	otp_channel_id VARCHAR(64) COMMENT '短信OTP通道标识，与业务渠道编码不同',
	revision BIGINT NOT NULL COMMENT '登录配置修订号' DEFAULT '1',
	PRIMARY KEY (id),
	UNIQUE KEY uk_shop_login_origin_hash (origin_type_hash)
)CHARSET=utf8mb4 ENGINE=InnoDB COMMENT='店铺RPA默认登录配置及数据库加密密码' COLLATE utf8mb4_unicode_ci;

ALTER TABLE process ADD COLUMN routing_policy VARCHAR(32) NOT NULL COMMENT '流程路由策略，LEGACY兼容旧入口' DEFAULT 'LEGACY';

ALTER TABLE process ADD COLUMN routing_config_json JSON COMMENT '流程路由配置，不含凭据';

ALTER TABLE process ADD COLUMN routing_revision BIGINT NOT NULL COMMENT '流程路由配置修订号' DEFAULT '1';

ALTER TABLE task_plan ADD COLUMN origin_type VARCHAR(128) COMMENT '本次绑定的上游店铺标识';

ALTER TABLE task_plan ADD COLUMN profile_id VARCHAR(26) COMMENT '店铺共享Profile资源主键';

ALTER TABLE task_plan ADD COLUMN routing_policy VARCHAR(32) NOT NULL COMMENT '创建时固定的路由策略' DEFAULT 'LEGACY';

ALTER TABLE task_plan ADD COLUMN shop_binding_id VARCHAR(26) COMMENT '店铺Agent绑定主键';

ALTER TABLE task_plan ADD COLUMN binding_revision BIGINT COMMENT '绑定代次快照';

ALTER TABLE task_plan ADD COLUMN routing_snapshot_json JSON COMMENT '店铺路由快照，不含凭据';

ALTER TABLE task_plan ADD KEY ix_task_plan_shop_binding (shop_binding_id);

ALTER TABLE task_execution ADD COLUMN origin_type VARCHAR(128) COMMENT '本次绑定的上游店铺标识';

ALTER TABLE task_execution ADD COLUMN profile_id VARCHAR(26) COMMENT '店铺共享Profile资源主键';

ALTER TABLE task_execution ADD COLUMN routing_policy VARCHAR(32) NOT NULL COMMENT '创建时固定的路由策略' DEFAULT 'LEGACY';

ALTER TABLE task_execution ADD COLUMN shop_binding_id VARCHAR(26) COMMENT '店铺Agent绑定主键';

ALTER TABLE task_execution ADD COLUMN binding_revision BIGINT COMMENT '绑定代次快照';

ALTER TABLE task_execution ADD COLUMN routing_snapshot_json JSON COMMENT '店铺路由快照，不含凭据';

ALTER TABLE task_execution ADD COLUMN profile_generation BIGINT COMMENT '本次执行Profile代次';

ALTER TABLE task_execution ADD COLUMN browser_snapshot_json JSON COMMENT '本次执行浏览器快照，历史为空时兼容读取计划';

ALTER TABLE task_execution ADD KEY ix_task_execution_shop_binding (shop_binding_id);

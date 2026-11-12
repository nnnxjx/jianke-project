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
  fingerprint_hash CHAR(64) NOT NULL COMMENT '设备指纹 SHA-256，用于唯一索引和快速查询',
  agent_version VARCHAR(64) NOT NULL DEFAULT '' COMMENT 'Agent 客户端版本',
  status ENUM('PENDING','ONLINE','OFFLINE','REVOKED') NOT NULL DEFAULT 'PENDING' COMMENT '设备连接状态',
  receive_enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否允许领取新任务',
  os VARCHAR(32) NOT NULL DEFAULT 'windows' COMMENT '操作系统类型',
  arch VARCHAR(32) NOT NULL DEFAULT 'x64' COMMENT 'CPU 架构',
  capabilities_json JSON NOT NULL COMMENT '设备能力摘要，如磁盘、会话和协议能力',
  browsers_json JSON NOT NULL COMMENT 'Chrome/Sincerely 的版本、路径和支持协议',
  interactive_session TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否存在可操作的 Windows 用户会话',
  last_seen_at DATETIME(6) NULL COMMENT '最近一次心跳时间，UTC',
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
  used_agent_id VARCHAR(26) NULL COMMENT '兑换该绑定码的 Agent ID',
  PRIMARY KEY (id),
  UNIQUE KEY uk_agent_bind_code_hash (code_hash),
  KEY ix_agent_bind_code_expiry (expires_at, used_at),
  KEY ix_agent_bind_code_agent (used_agent_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Agent一次性绑定码表';

CREATE TABLE IF NOT EXISTS task_plan (
  id VARCHAR(26) NOT NULL COMMENT '任务计划主键，应用生成的 ULID',
  process_id VARCHAR(26) NOT NULL COMMENT '流程 ID',
  process_version_id VARCHAR(26) NOT NULL COMMENT '创建计划时解析并固定的流程版本 ID',
  agent_id VARCHAR(26) NOT NULL COMMENT '固定执行 Agent ID',
  name VARCHAR(128) NOT NULL COMMENT '计划名称',
  trigger_type ENUM('IMMEDIATE','SCHEDULED','CRON') NOT NULL COMMENT '触发类型，立即执行、指定时间单次或 Cron',
  cron_expression VARCHAR(128) NULL COMMENT 'Cron 表达式，仅周期任务填写',
  scheduled_at DATETIME(6) NULL COMMENT '指定时间单次执行的原定时间 UTC',
  parameters_json JSON NOT NULL COMMENT '计划参数快照，敏感值加密后保存',
  browser_json JSON NOT NULL COMMENT '浏览器选择和运行策略快照',
  enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否继续生成新执行',
  next_fire_at DATETIME(6) NULL COMMENT '下一次调度触发时间，UTC',
  last_fire_at DATETIME(6) NULL COMMENT '上一次调度处理时间，UTC',
  created_by VARCHAR(128) NOT NULL COMMENT '计划创建用户名快照',
  created_at DATETIME(6) NOT NULL COMMENT '计划创建时间，UTC',
  updated_at DATETIME(6) NOT NULL COMMENT '计划更新时间，UTC',
  PRIMARY KEY (id),
  KEY ix_plan_scheduler (enabled, trigger_type, next_fire_at),
  KEY ix_plan_agent (agent_id, enabled),
  KEY ix_plan_process_version (process_id, process_version_id),
  CONSTRAINT ck_plan_trigger_cron CHECK ((trigger_type = 'CRON' AND cron_expression IS NOT NULL AND scheduled_at IS NULL) OR (trigger_type = 'IMMEDIATE' AND cron_expression IS NULL AND scheduled_at IS NULL) OR (trigger_type = 'SCHEDULED' AND cron_expression IS NULL AND scheduled_at IS NOT NULL))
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
  status ENUM('QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED') NOT NULL DEFAULT 'QUEUED' COMMENT '执行状态：排队、运行中、成功、失败、取消',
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
  event_id VARCHAR(64) NULL COMMENT '执行内稳定日志标识，旧日志可为空',
  payload_hash CHAR(64) NULL COMMENT '规范化日志内容 SHA-256，用于重传冲突校验',
  event_time DATETIME(6) NOT NULL COMMENT '事件发生时间，UTC',
  log_source VARCHAR(16) NOT NULL DEFAULT 'PROCESS' COMMENT '日志来源，PLATFORM表示平台日志，PROCESS表示流程日志',
  level VARCHAR(16) NOT NULL COMMENT '日志级别，如 INFO/WARN/ERROR',
  event VARCHAR(128) NOT NULL COMMENT '结构化事件名称，不表示日志来源',
  message TEXT NOT NULL COMMENT '日志消息，本期不新增脱敏处理',
  step VARCHAR(128) NULL COMMENT '业务步骤名称',
  fields_json JSON NOT NULL COMMENT '结构化日志上下文',
  ingested_at DATETIME(6) NOT NULL COMMENT '服务端接收时间，UTC',
  PRIMARY KEY (execution_id, seq),
  UNIQUE KEY uk_execution_log_event (execution_id, event_id),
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


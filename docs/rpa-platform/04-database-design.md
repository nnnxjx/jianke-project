# 04. MySQL 数据库设计

## 1. 设计原则

> **当前 MVP 数据库基线**：仓库实际迁移以 `migrations/007_rpa_mvp_schema.sql` 和 `mvp_platform_schema.sql` 为准。MVP 不创建物理外键；本文件中旧的目标态 SQL 外键仅作为历史设计草案，不得照此执行。新字段必须带中文 COMMENT，长度大于 64 的字符串不直接建索引。

- 生产基线为 MySQL 8.0+，当前开发库使用 MariaDB 10.2 兼容验证。
- 所有业务表带 `tenant_id`；MySQL 不使用 PostgreSQL RLS，租户条件由 Repository 和 API 依赖统一注入。
- 主键使用 ULID 字符串或 64 位业务 ID；时间统一保存 UTC `DATETIME(6)`。
- 结构化配置使用 MySQL `JSON`；敏感值使用应用层加密后保存 `VARBINARY`。
- 大日志按月分表或归档 COS；数据库只保存检索字段和对象引用。
- 表统一使用 InnoDB、`utf8mb4` 和明确的应用级关联/索引，不创建物理外键。

### MVP 流程生命周期

- `process.enabled` 是派生缓存：存在 `process_version.status=PUBLISHED` 时为 1，否则为 0。
- `process_version.status` 只有 `PUBLISHED`、`RETIRED`。
- 版本删除时清理对应 COS 制品；删除最后一个版本时删除流程记录。
- `created_by` 保存操作用户名快照；业务时区固定 `Asia/Shanghai`，数据库不保存 timezone 字段。
- `task_plan.process_version_id` 在计划创建时固定绑定最新已发布版本；后续发布不更新该字段。

## 2. 核心表关系

以下通用平台 SQL 是历史目标态示例，包含物理外键，不能直接用于当前 MVP。当前可执行基线是 `migrations/007_rpa_mvp_schema.sql` 和 `mvp_platform_schema.sql`，其关联约束全部由应用层实现。

```mermaid
erDiagram
    tenant ||--o{ app_user : owns
    tenant ||--o{ process : owns
    process ||--o{ process_version : has
    process ||--o{ task_plan : schedules
    task_plan ||--o{ task_execution : creates
    agent_device ||--o{ task_execution : runs
    task_execution ||--o{ execution_log : emits
    otp_queue ||--o{ otp_channel : authorizes
    otp_channel ||--o{ otp_message : receives
    otp_channel ||--o{ otp_session : locks
    otp_channel ||--o| otp_active_session : guards
```

## 3. 租户和身份

```sql
CREATE TABLE tenant (
  id VARCHAR(26) PRIMARY KEY,
  code VARCHAR(64) NOT NULL UNIQUE,
  name VARCHAR(128) NOT NULL,
  status VARCHAR(16) NOT NULL,
  created_at DATETIME(6) NOT NULL,
  updated_at DATETIME(6) NOT NULL,
  CHECK (status IN ('ACTIVE', 'DISABLED'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='租户信息表';

CREATE TABLE app_user (
  id VARCHAR(26) PRIMARY KEY,
  tenant_id VARCHAR(26) NOT NULL,
  username VARCHAR(128) NOT NULL,
  display_name VARCHAR(128) NOT NULL,
  password_hash VARBINARY(512),
  status VARCHAR(16) NOT NULL,
  last_login_at DATETIME(6),
  created_at DATETIME(6) NOT NULL,
  UNIQUE KEY ux_user_tenant_name (tenant_id, username),
  FOREIGN KEY (tenant_id) REFERENCES tenant(id),
  CHECK (status IN ('ACTIVE', 'LOCKED', 'DISABLED'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='应用用户表';

CREATE TABLE role (
  id VARCHAR(26) PRIMARY KEY,
  tenant_id VARCHAR(26),
  code VARCHAR(64) NOT NULL,
  name VARCHAR(128) NOT NULL,
  permissions JSON NOT NULL,
  UNIQUE KEY ux_role_tenant_code (tenant_id, code),
  FOREIGN KEY (tenant_id) REFERENCES tenant(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='角色权限表';
```

## 4. 流程、版本和 Agent

流程版本制品不可变，任务计划保存 `FIXED` 或 `LATEST_PUBLISHED` 策略，执行创建时固化实际版本。

```sql
CREATE TABLE process (
  id VARCHAR(26) PRIMARY KEY,
  tenant_id VARCHAR(26) NOT NULL,
  code VARCHAR(96) NOT NULL,
  name VARCHAR(128) NOT NULL,
  execution_mode VARCHAR(16) NOT NULL,
  parallel_limit_per_agent INT NOT NULL DEFAULT 1,
  allowed_browsers JSON NOT NULL,
  status VARCHAR(16) NOT NULL,
  created_at DATETIME(6) NOT NULL,
  updated_at DATETIME(6) NOT NULL,
  UNIQUE KEY ux_process_tenant_code (tenant_id, code),
  FOREIGN KEY (tenant_id) REFERENCES tenant(id),
  CHECK (execution_mode IN ('SERIAL', 'PARALLEL'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='自动化流程表';

CREATE TABLE process_version (
  id VARCHAR(26) PRIMARY KEY,
  tenant_id VARCHAR(26) NOT NULL,
  process_id VARCHAR(26) NOT NULL,
  version VARCHAR(64) NOT NULL,
  published_sequence BIGINT,
  status VARCHAR(16) NOT NULL,
  python_version VARCHAR(32) NOT NULL,
  entrypoint VARCHAR(512) NOT NULL,
  manifest JSON NOT NULL,
  parameter_schema JSON NOT NULL,
  artifact_object_key VARCHAR(1024) NOT NULL,
  artifact_sha256 CHAR(64) NOT NULL,
  created_at DATETIME(6) NOT NULL,
  published_at DATETIME(6),
  UNIQUE KEY ux_process_version (process_id, version),
  UNIQUE KEY ux_process_artifact (artifact_sha256),
  KEY ix_process_latest (process_id, status, published_sequence),
  FOREIGN KEY (tenant_id) REFERENCES tenant(id),
  FOREIGN KEY (process_id) REFERENCES process(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='流程版本表';

CREATE TABLE agent_device (
  id VARCHAR(26) PRIMARY KEY,
  tenant_id VARCHAR(26) NOT NULL,
  name VARCHAR(128) NOT NULL,
  fingerprint VARCHAR(256) NOT NULL,
  agent_version VARCHAR(64) NOT NULL,
  status VARCHAR(16) NOT NULL,
  capabilities JSON NOT NULL,
  labels JSON NOT NULL,
  last_seen_at DATETIME(6),
  credential_version INT NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL,
  UNIQUE KEY ux_agent_tenant_fingerprint (tenant_id, fingerprint),
  KEY ix_agent_route (tenant_id, status, last_seen_at),
  FOREIGN KEY (tenant_id) REFERENCES tenant(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Agent设备表';
```

## 5. 任务计划和执行

```sql
CREATE TABLE task_plan (
  id VARCHAR(26) PRIMARY KEY,
  tenant_id VARCHAR(26) NOT NULL,
  process_id VARCHAR(26) NOT NULL,
  version_policy VARCHAR(24) NOT NULL,
  fixed_version_id VARCHAR(26),
  trigger_type VARCHAR(16) NOT NULL,
  cron_expression VARCHAR(128),
  timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Shanghai',
  agent_mode VARCHAR(16) NOT NULL,
  specified_agent_id VARCHAR(26),
  agent_selector JSON NOT NULL,
  parameters_encrypted VARBINARY(8192) NOT NULL,
  browser_spec JSON NOT NULL,
  retry_policy JSON NOT NULL,
  status VARCHAR(16) NOT NULL,
  created_at DATETIME(6) NOT NULL,
  updated_at DATETIME(6) NOT NULL,
  KEY ix_plan_status (tenant_id, status, created_at),
  FOREIGN KEY (tenant_id) REFERENCES tenant(id),
  FOREIGN KEY (process_id) REFERENCES process(id),
  FOREIGN KEY (fixed_version_id) REFERENCES process_version(id),
  FOREIGN KEY (specified_agent_id) REFERENCES agent_device(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='任务计划表';

CREATE TABLE task_execution (
  id VARCHAR(26) PRIMARY KEY,
  tenant_id VARCHAR(26) NOT NULL,
  plan_id VARCHAR(26),
  request_id VARCHAR(128) NOT NULL,
  resolved_version_id VARCHAR(26),
  agent_id VARCHAR(26),
  status VARCHAR(32) NOT NULL,
  attempt INT NOT NULL DEFAULT 1,
  lease_token_hash CHAR(64),
  lease_generation BIGINT NOT NULL DEFAULT 0,
  lease_until DATETIME(6),
  result JSON,
  error_code VARCHAR(64),
  created_at DATETIME(6) NOT NULL,
  started_at DATETIME(6),
  ended_at DATETIME(6),
  UNIQUE KEY ux_execution_request (tenant_id, request_id),
  KEY ix_execution_queue (tenant_id, status, created_at),
  KEY ix_execution_agent (agent_id, status, created_at),
  FOREIGN KEY (tenant_id) REFERENCES tenant(id),
  FOREIGN KEY (plan_id) REFERENCES task_plan(id),
  FOREIGN KEY (resolved_version_id) REFERENCES process_version(id),
  FOREIGN KEY (agent_id) REFERENCES agent_device(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='任务执行表';
```

Agent 领取任务使用 `SELECT ... FOR UPDATE` 后更新 lease。MySQL 8.0 可在任务队列表增加 `SKIP LOCKED`；当前 MariaDB 开发环境使用短事务和状态条件更新兼容实现。

## 6. 日志和审计

```sql
CREATE TABLE execution_log (
  execution_id VARCHAR(26) NOT NULL,
  attempt INT NOT NULL,
  seq BIGINT NOT NULL,
  event_time DATETIME(6) NOT NULL,
  level VARCHAR(16) NOT NULL,
  event VARCHAR(128) NOT NULL,
  message TEXT NOT NULL,
  step VARCHAR(128),
  fields JSON NOT NULL,
  PRIMARY KEY (execution_id, attempt, seq),
  FOREIGN KEY (execution_id) REFERENCES task_execution(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='执行日志表';

CREATE TABLE audit_event (
  id VARCHAR(26) PRIMARY KEY,
  tenant_id VARCHAR(26),
  actor_type VARCHAR(32) NOT NULL,
  actor_id VARCHAR(26),
  action VARCHAR(128) NOT NULL,
  resource_type VARCHAR(64) NOT NULL,
  resource_id VARCHAR(26),
  before_data JSON,
  after_data JSON,
  trace_id VARCHAR(64),
  created_at DATETIME(6) NOT NULL,
  KEY ix_audit_tenant_time (tenant_id, created_at),
  FOREIGN KEY (tenant_id) REFERENCES tenant(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='审计事件表';
```

## 7. OTP 表和活动 Session 锁

```sql
CREATE TABLE api_access_key (
  id VARCHAR(64) PRIMARY KEY,
  name VARCHAR(128) NOT NULL,
  access_key VARCHAR(64) NOT NULL UNIQUE,
  secret_hash CHAR(64) NOT NULL,
  remark VARCHAR(500) NOT NULL DEFAULT '',
  enabled TINYINT(1) NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL,
  updated_at DATETIME(6) NOT NULL,
  last_used_at DATETIME(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='API访问密钥表';

CREATE TABLE otp_device (
  id VARCHAR(64) PRIMARY KEY,
  name VARCHAR(128) NOT NULL,
  access_key_id VARCHAR(64) NOT NULL,
  token_hash CHAR(64) NOT NULL UNIQUE,
  status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
  created_at DATETIME(6) NOT NULL,
  last_seen_at DATETIME(6),
  KEY ix_otp_device_access_key (access_key_id),
  FOREIGN KEY (access_key_id) REFERENCES api_access_key(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='OTP设备表';

CREATE TABLE otp_queue (
  id VARCHAR(26) PRIMARY KEY,
  tenant_id VARCHAR(26) NOT NULL,
  code VARCHAR(96) NOT NULL,
  name VARCHAR(128) NOT NULL,
  retention_seconds INT NOT NULL DEFAULT 300,
  enabled TINYINT(1) NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL,
  UNIQUE KEY ux_otp_queue_tenant_code (tenant_id, code),
  FOREIGN KEY (tenant_id) REFERENCES tenant(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='OTP队列表';

CREATE TABLE otp_channel (
  id VARCHAR(26) PRIMARY KEY,
  tenant_id VARCHAR(26) NOT NULL,
  device_id VARCHAR(64),
  phone_number_ciphertext VARBINARY(512) NOT NULL,
  queue_id VARCHAR(26) NOT NULL,
  sender_pattern VARCHAR(255) NOT NULL,
  keyword_patterns JSON NOT NULL,
  code_regex VARCHAR(512) NOT NULL,
  ttl_seconds INT NOT NULL,
  match_mode VARCHAR(32) NOT NULL DEFAULT 'CHANNEL_SERIAL',
  enabled TINYINT(1) NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL,
  KEY ix_otp_channel_queue (tenant_id, queue_id, enabled),
  FOREIGN KEY (tenant_id) REFERENCES tenant(id),
  FOREIGN KEY (device_id) REFERENCES otp_device(id),
  FOREIGN KEY (queue_id) REFERENCES otp_queue(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='OTP短信通道表';

CREATE TABLE otp_message (
  id VARCHAR(26) PRIMARY KEY,
  tenant_id VARCHAR(26) NOT NULL,
  queue_id VARCHAR(26) NOT NULL,
  channel_id VARCHAR(26) NOT NULL,
  idempotency_key VARCHAR(128) NOT NULL,
  sender_masked VARCHAR(128),
  code_ciphertext VARBINARY(512) NOT NULL,
  received_at DATETIME(6) NOT NULL,
  expires_at DATETIME(6) NOT NULL,
  status VARCHAR(16) NOT NULL,
  reserved_by_execution_id VARCHAR(26),
  consumed_at DATETIME(6),
  created_at DATETIME(6) NOT NULL,
  UNIQUE KEY ux_otp_message_idempotency (tenant_id, idempotency_key),
  KEY ix_otp_match (channel_id, status, received_at),
  FOREIGN KEY (tenant_id) REFERENCES tenant(id),
  FOREIGN KEY (queue_id) REFERENCES otp_queue(id),
  FOREIGN KEY (channel_id) REFERENCES otp_channel(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='OTP消息表';

CREATE TABLE otp_session (
  id VARCHAR(26) PRIMARY KEY,
  tenant_id VARCHAR(26) NOT NULL,
  execution_id VARCHAR(26) NOT NULL,
  channel_id VARCHAR(26) NOT NULL,
  status VARCHAR(16) NOT NULL,
  started_at DATETIME(6) NOT NULL,
  expires_at DATETIME(6) NOT NULL,
  closed_at DATETIME(6),
  KEY ix_otp_session_channel_status (channel_id, status),
  FOREIGN KEY (tenant_id) REFERENCES tenant(id),
  FOREIGN KEY (channel_id) REFERENCES otp_channel(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='OTP会话表';

-- MySQL 没有 PostgreSQL 部分唯一索引，用该表保证活动 Session 的唯一性。
CREATE TABLE otp_active_session (
  channel_id VARCHAR(26) PRIMARY KEY,
  session_id VARCHAR(26) NOT NULL UNIQUE,
  tenant_id VARCHAR(26) NOT NULL,
  created_at DATETIME(6) NOT NULL,
  FOREIGN KEY (channel_id) REFERENCES otp_channel(id),
  FOREIGN KEY (session_id) REFERENCES otp_session(id),
  FOREIGN KEY (tenant_id) REFERENCES tenant(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='活动OTP会话锁表';
```

当前迁移 `003_access_keys_and_devices.sql` 创建 AK/SK 与设备表，`004_device_channel_ownership.sql` 给 `otp_channel` 增加可空的 `device_id`，`005_table_comments.sql` 为已部署的 OTP 表补充中文表描述，`006_field_comments.sql` 补充中文字段描述。完整初始化使用 `rpa_platform_schema_v2.sql`。设备 Token 创建的新通道必须写入设备 ID；旧管理端通道保持空值以兼容既有接口。设备上报时服务端校验通道归属，禁止跨设备写入。

创建 Session 时在同一事务插入 `otp_session` 和 `otp_active_session`。如果 `channel_id` 主键冲突，接口返回 `CHANNEL_BUSY`。关闭、超时或消费时删除锁表记录。Redis 锁只能减少冲突，不能替代这张表。

消费事务使用 `SELECT ... FOR UPDATE` 锁定 `otp_message`，检查 `AVAILABLE`、`expires_at`、`channel_id` 和执行权限，更新为 `CONSUMED` 后提交，提交成功才返回验证码。

## 8. 备份、保留和验收

- MySQL 每日全量备份，binlog 持续归档，目标 RPO 15 分钟、RTO 2 小时。
- 任务元数据保留 365 天，普通日志 90 天，COS 完整日志 365 天，截图 30 天，OTP 消息 7 天，审计 730 天。
- 所有跨租户查询带 `tenant_id`，Repository 测试验证越权查询为空。
- 消息幂等键、任务请求号和计划触发时间重复写入安全失败。
- 两个执行竞争同一 `channel_id` 时只有一个活动 Session，第二个返回 `CHANNEL_BUSY`。
- MySQL 主库、备份恢复、binlog 回放和 Redis 重启需要定期演练。

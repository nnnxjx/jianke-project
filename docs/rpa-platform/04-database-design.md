# 04. MySQL 数据库设计

## 1. 设计原则

可选结果采集（2026-11-03）：开关位于 process_version.manifest_json 的 outputs.enabled，缺省 false；result_schema_json 和 task_execution.output_snapshot_json 现有字段均可空，无新增列、索引、外键或数据迁移。关闭采集的新版执行 output_snapshot_json 为空；历史快照不回写。启用时失败执行也可保存合法输出用于诊断，执行状态与退出码独立记录。

> **当前 MVP 数据库基线**：仓库实际迁移以 `migrations/007_rpa_mvp_schema.sql`、`008_execution_log_reliability.sql` 和 `mvp_platform_schema.sql` 为准。MVP 不创建物理外键；本文件中旧的目标态 SQL 外键仅作为历史设计草案，不得照此执行。新字段必须带中文 COMMENT，长度大于 64 的字符串不直接建索引。

客户端安装包分发不新增数据库表或列。APK 与桌面安装器的版本、文件名、SHA-256 和大小保存在 COS `artifact_prefix` 下的各自 `latest.json` 清单中，API 下载时校验对象完整性。

任务 Excel 输入表由 `apps/api/migrations/010_task_input_file.sql` 创建。没有物理外键；仅对长度 26 的 `process_version_id` 创建普通索引。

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

以下通用平台 SQL 是历史目标态示例，包含物理外键，不能直接用于当前 MVP。当前可执行基线是 `migrations/007_rpa_mvp_schema.sql`、`008_execution_log_reliability.sql` 和 `mvp_platform_schema.sql`，其关联约束全部由应用层实现。

```mermaid
erDiagram
    tenant ||--o{ app_user : owns
    tenant ||--o{ process : owns
    process ||--o{ process_version : has
    process ||--o{ task_plan : schedules
    process_version ||--o{ task_input_file : accepts
    task_plan ||--o{ task_execution : creates
    agent_device ||--o{ task_execution : runs
    task_execution ||--o{ execution_log : emits
    execution_log {
      string execution_id PK
      bigint seq PK
      string event_id UK
      string payload_hash
      string log_source
      datetime event_time
      string level
      string event
      string message
      json fields_json
    }
    task_input_file {
      string id PK
      string process_version_id
      string parameter_name
      string file_name
      string object_key
      string sha256
      bigint size_bytes
      string content_type
      string created_by
      datetime created_at
    }
    otp_queue ||--o{ otp_channel : authorizes
    otp_channel ||--o{ otp_message : receives
    otp_channel ||--o{ otp_session : locks
    otp_channel ||--o| otp_active_session : guards
    otp_session ||--o| otp_active_phone_session : occupies
```

> 本期改造目标（本期已实施，MySQL live 已验证、真机待验证）：新增 `otp_active_phone_session`（手机号级占用），`otp_session` 增加 `expires_at` 与可空 `request_id`。关系图先列出目标关系，落地迁移见第 7 节末尾改造说明。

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
  scheduled_at DATETIME(6) NULL COMMENT '指定时间单次执行的原定时间 UTC',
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
  seq BIGINT NOT NULL,
  event_id VARCHAR(64) NULL,
  payload_hash CHAR(64) NULL,
  event_time DATETIME(6) NOT NULL,
  log_source VARCHAR(16) NOT NULL DEFAULT 'PROCESS',
  level VARCHAR(16) NOT NULL,
  event VARCHAR(128) NOT NULL,
  message TEXT NOT NULL,
  step VARCHAR(128),
  fields JSON NOT NULL,
  ingested_at DATETIME(6) NOT NULL,
  PRIMARY KEY (execution_id, seq),
  UNIQUE KEY uk_execution_log_event (execution_id, event_id),
  KEY ix_execution_log_time (execution_id, event_time),
  CHECK (log_source IN ('PLATFORM','PROCESS'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='执行日志表';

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

### OTP 单手机号多队列改造表结构（TASK-020 迁移已新增）

保留 `otp_channel` 的单 `queue_id` 结构，不增加 `queue_ids` 数组。新增手机号活动占用表已由迁移 `012_otp_phone_session.sql` 落地，当前建库脚本 `rpa_platform_schema_v2.sql` 已同步：

```sql
CREATE TABLE otp_active_phone_session (
  id VARCHAR(26) NOT NULL COMMENT '主键，应用生成的26位ULID',
  phone_hash CHAR(64) NOT NULL COMMENT '规范化手机号的SHA-256十六进制值',
  session_id VARCHAR(64) NOT NULL COMMENT '当前持有者Session ID',
  channel_id VARCHAR(64) NOT NULL COMMENT '当前channel ID',
  created_at DATETIME(6) NOT NULL COMMENT '占用开始时间UTC',
  expires_at DATETIME(6) NOT NULL COMMENT '占用到期时间UTC',
  PRIMARY KEY (id),
  UNIQUE KEY ux_otp_active_phone_hash (phone_hash),
  KEY ix_otp_active_phone_session_id (session_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='OTP手机号活动占用表';
```

`otp_session` 已由同一迁移增加 `expires_at DATETIME(6) NULL COMMENT 'Session服务端到期时间UTC'`；`otp_channel.enabled` 已用于逻辑退役，channel 配置版本和审计字段仍未实施。迁移 `013_otp_session_request_id.sql` 再增加可空 `request_id VARCHAR(64) COMMENT '客户端幂等请求号'` 和唯一键 `ux_otp_session_channel_request (channel_id, request_id)`，支持请求级幂等复用。手机号哈希使用 `CHAR(64)` 唯一约束解决并发抢占，长度大于 64 的字符串列不建索引；无新增物理外键。迁移文件、SQLAlchemy schema、当前建库脚本与字段注释保持一致。

占用与释放规则：创建 Session 时在同一事务占用 `phone_hash`、写入 Session 并维护现有 channel 约束；释放必须匹配持有者 `session_id`，重复关闭幂等；旧 Session 的延迟关闭不得删除新 Session 的手机号或 channel 锁。服务端到期回收与新申请竞争时原子处理已过期占用。

迁移要求：

- 已新增迁移 `012_otp_phone_session.sql` 与 `013_otp_session_request_id.sql`，不修改已发布迁移。
- 已同步 SQLAlchemy schema、增量 SQL、当前建库脚本 `rpa_platform_schema.sql` 与 `rpa_platform_schema_v2.sql`、ER 图和字段说明。
- 遵循 `utf8mb4`、`utf8mb4_unicode_ci`、中文 `COMMENT`、UTC `DATETIME(6)` 和无新增物理外键规范。
- 新主键采用 ULID；既有 channel/session ID 不顺带改名或截断。

`014_otp_channel_soft_delete.sql` 为 `otp_channel` 增加可空 `deleted_at DATETIME(6) NULL COMMENT '软删除时间，NULL 表示未删除'`。队列删除语义调整为：仅当队列下不存在 `enabled=1` 且未软删的通道时允许删除；删除队列前先把该队列下所有已退役通道置为 `enabled=0, deleted_at=now()`，保留 `otp_message` / `otp_session` 的历史引用，再物理删除 `otp_queue` 行。这样既允许清理不再使用的队列，又不丢失历史消息与会话归属。
- 迁移前排查规范化后重复手机号及已有并发活动 Session，明确关闭、等待排空或人工处理策略；若增加 channel 唯一约束，先清理历史重复记录并保留消息／Session 关联。
- 明确回退方案：多 channel 数据存在后不能直接回退到仅 channel 互斥的旧服务并继续接收新 Session。

## 8. 备份、保留和验收

- MySQL 每日全量备份，binlog 持续归档，目标 RPO 15 分钟、RTO 2 小时。
- 任务元数据保留 365 天，普通日志 90 天，COS 完整日志 365 天，截图 30 天，OTP 消息 7 天，审计 730 天。
- 所有跨租户查询带 `tenant_id`，Repository 测试验证越权查询为空。
- 消息幂等键、任务请求号和计划触发时间重复写入安全失败。
- 两个执行竞争同一 `channel_id` 时只有一个活动 Session，第二个返回 `CHANNEL_BUSY`。
- 本期改造后（本期已实施，MySQL live 已验证、真机待验证）：同手机号不同 channel／queue／device 并发申请最多一个成功；不同手机号可并行；消费、关闭、到期清理与新申请并发不产生双持有者；旧 Session 延迟关闭不删除新 Session 的锁。
- MySQL 主库、备份恢复、binlog 回放和 Redis 重启需要定期演练。


## 中文用户名传输修复（2026-11-03）

本次无需数据库迁移。created_by 等字段按既有 utf8mb4 字符集存储解码后的用户名原文；不得存储百分号编码串。版本/计划 createdBy 通过 API 回读用于验证。


## 从流程创建任务与入参校验（2026-11-03）

流程列表和流程详情提供"创建任务"，禁用流程禁止创建。复用任务计划页面的创建弹窗，并预选流程；主菜单仍保持四个。
创建时读取最新 PUBLISHED 版本的 parameterSchema，展示版本号、必填标记、中文说明、默认值。基础类型使用表单控件；对象/数组使用 JSON 编辑。服务端按最终绑定版本再次校验 JSON Schema（required/type/enum/范围/嵌套等），失败时不写入计划或执行，返回 422 PARAMETERS_INVALID 和 details（path/message）。Schema 无效返回 PARAMETER_SCHEMA_INVALID。
客户端提交 expectedVersionId，服务端在创建事务中选择最新 PUBLISHED；若预览版本已变化，返回 409 TASK_PLAN_VERSION_CHANGED，要求重载并核对参数。创建成功固定绑定版本，后续发布不改变该计划。
立即一次性任务使用 IMMEDIATE，创建后只生成一次执行；周期定时任务使用 CRON，Cron 必填并校验，固定北京时间，展示下次触发时间。一次性任务不展示暂停/恢复周期调度操作。参数文件路径指向执行 Agent 机器，平台不验证本机文件存在。
用户已确认：一次性任务可立即执行（IMMEDIATE）或指定时间执行一次（SCHEDULED）；周期任务使用 CRON。SCHEDULED 使用 scheduledAt（必须带时区且晚于当前时间），前端按北京时间解释所选时间，后端转 UTC 存储 scheduled_at DATETIME(6)。非 SCHEDULED 禁止 scheduledAt；非 CRON 禁止 cronExpression。Scheduler 到期只生成一次执行，并原子完成已触发状态/next_fire_at 清空，暂停与恢复保留原定时间，已触发后禁止恢复。任务列表展示中文类型、原定时间、下次触发时间；创建后版本固定。数据库迁移 009 扩展类型枚举、增加 scheduled_at 中文描述并更新 CHECK，保留无外键及索引规范。


### 任务计划触发字段（当前 MVP）

| 字段 | 类型 | 中文说明 |
|---|---|---|
| trigger_type | ENUM(IMMEDIATE,SCHEDULED,CRON) | 立即执行、指定时间单次、周期任务 |
| scheduled_at | DATETIME(6) NULL | 指定时间单次执行的原定时间 UTC，触发后保留 |
| next_fire_at | DATETIME(6) NULL | 下次调度时间 UTC，单次执行触发后清空 |
| last_fire_at | DATETIME(6) NULL | 上次实际调度时间 UTC |

```mermaid
erDiagram
    PROCESS_VERSION ||--o{ TASK_PLAN : binds
    TASK_PLAN ||--o{ TASK_EXECUTION : creates
    TASK_PLAN {
        string id PK
        string trigger_type
        datetime scheduled_at
        datetime next_fire_at
        datetime last_fire_at
        boolean enabled
    }
```

ER 连线只表达逻辑关联，不创建物理外键。完整当前建表 SQL 以 apps/api/migrations/007_rpa_mvp_schema.sql 和 MVP 分册为准；已部署数据库执行 009_task_plan_scheduled.sql（通过迁移脚本，兼容 MariaDB/MySQL CHECK 删除语法并重复执行）。无新增字符串索引。


## 带类型参数与 Excel 输入（2026-11-03）

参数使用 JSON Schema 标准类型 string/integer/number/boolean/object/array，properties 的命名字段须声明 type（或 $ref/组合 Schema）。Excel 字段定义为 type:string + format:excel，不使用非标准 type:excel；Web 显示类型并提供上传控件，仍兼容手填 Agent 本地路径。旧已发布版本的 string excelPath 视为 Excel 字段，保留原版本快照不改写。
上传链路：Web multipart POST /api/v1/task-input-files（processId、expectedVersionId、parameterName、file）；校验真实 XLSX/XLS 工作簿、扩展名、20 MiB 限制后上传 COS，保存 task_input_file 元数据，返回 reference=rpa-file://ID。计划/执行参数快照保存引用字符串，服务端核对文件所属版本、参数名和上传用户名，不接收任意 COS key/URL；定时任务重复使用相同不可变文件。
Agent claim 返回 inputFiles 元数据；下载使用 POST /api/v1/executions/{executionId}/input-files/{fileId}/download，携带 agentId/leaseToken/leaseGeneration。服务器校验当前租约及执行快照实际引用该文件。Agent 下载并核对 SHA-256/字节数，保存到本次执行 input-files 目录；仅运行 input.json 将引用替换为绝对本地路径，数据库快照仍保留引用。失败记录 FAILED、错误码及 PLATFORM 日志，业务脚本不启动。
COS 使用原 execution_prefix 下的 inputs/{id}/file.xlsx 或 file.xls；新增 task_input_file 表，26 位应用 ID、UTC DATETIME(6)、中文 COMMENT、无物理外键，长度超过 64 的列不建立索引。上传/删除写审计；已绑定计划的输入文件保留，禁止删除；未使用文件可由同一上传用户删除，Web 取消/替换草稿时清理。
原流程仍以 excelPath 本地路径读取 Excel，无需理解 COS 或文件引用。新增/上传版本先验证参数类型；原已发布版本不批量重写。所有日期和展示时区按北京时间。


## 执行状态（2026-11-05）

TaskExecution.status 包含 `PENDING_ASSIGNMENT`、`QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELLED`。Scheduler 分配 Agent 前保持 `PENDING_ASSIGNMENT`，claim 成功即转为 `RUNNING` 并写 `started_at`；本机输入、制品及 venv 准备阶段均保持 `RUNNING`。Agent 进程启动后的状态上报是幂等确认。取消通过 `cancel_requested_at` 表达，Agent 停止执行后置为 `CANCELLED`。
已领取执行的租约/心跳过期统一转为 `FAILED/AGENT_LEASE_EXPIRED`，清除租约且不回队列；只有从未领取的 `QUEUED` 执行可以被 claim。取消中的已领取执行租约过期转为 `CANCELLED`。
当前数据库/API/Agent/Web 执行状态统一为 `PENDING_ASSIGNMENT`、`QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELLED`；Migration 012 增加待分配状态，旧值仅在 Migration 011 中作为迁移输入。

Agent 操作日志 V1 的接口、模型和服务身份边界见 [Agent 操作日志 V1](25-agent-operation-log-v1.md)。


## SDK OTP 占用等待统一封装（2026-12-02）

`rpa-sdk` 新增 `OtpClient.acquire()`：先成功申请 Session，再进入上下文执行发送验证码；仅对 PHONE_BUSY/CHANNEL_BUSY 按间隔重试，提供总等待预算、取消回调及异常清理。原 open_session 保持立即返回占用错误；服务端依旧负责手机号/channel 互斥、Session到期和消费释放，不增加服务端排队。详细接口及HTTP超时边界见 07-rpa-sdk-and-script-contract.md 第6节。本次无Web页面、数据库字段或HTTP契约变更；原有Session接口沿用。


## 店铺固定路由与共享Profile实施（2026-12-03）

新增能力按[实施契约](26-shop-profile-implementation.md)及[开发测试任务](../plans/2026-12-03-shop-profile-development-test-tasks.md)逐项交付。originType来自上游店铺目录；Web配置策略，同店跨流程/同机独立RPA共用受管理Profile。GET /api/v1/shops及SHOP_DIRECTORY_NOT_CONFIGURED、SHOP_DIRECTORY_UNAVAILABLE见实施契约。绑定/Profile/账号配置、迁移和浏览器接入仍按测试状态实施，旧流程/计划不自动改写。


### 店铺资源Migration 015字段与ER

三张运行表shop_agent_binding、shop_browser_profile、shop_login_config，以及process/plan/execution扩展字段，以[实施契约](26-shop-profile-implementation.md) DEV-03数据契约及apps/api/migrations/015_shop_profile.sql、016_shop_login_password_only.sql为字段依据。shop_login_config.password_ciphertext存Fernet加密密文，不保存credential_ref；Nacos密钥仅用于应用加解密。无物理外键、origin_type_hash唯一、中文COMMENT、UTC DATETIME(6)。升级app.rpa_platform.shop_migration.upgrade可重复；016删除旧凭据引用列前检查无非空引用。downgrade要求暂停写入、无配置和亲和任务快照。历史routing_policy=LEGACY，不改旧机器或登录目录。


## 店铺登录配置交互优化（2026-12-07）

本次仅从现有shop_login_config读取摘要，无新增表、字段、索引或迁移；既有SQLAlchemy schema、ER结构及字段说明不变。


## 登录方式精简与展示手机号（2026-12-07）

复用shop_login_config.login_phone保存选填展示信息，无字段/表/索引/迁移变化，旧数据不批量改写。

2026-12-08凭据模型修订：015历史迁移保持不变；016删除旧credential_ref列。唯一密码列为password_ciphertext，API需先确认旧credential_ref无非空数据；如有数据先页面录入后再迁移。

## 机器人解绑、重绑和删除

迁移 017 将 agent_device.fingerprint_hash 改为可空，并新增 deleted_at DATETIME(6) 记录删除时间 UTC。删除清空哈希以释放唯一键，保留历史记录。agent_bind_code.target_agent_id VARCHAR(26) 可空。逻辑 ER 关系为 agent_device 1 ← 0..N agent_bind_code（target_agent_id），无物理外键。

## 店铺任务领取异常隔离

领取前店铺校验失败复用 task_execution 的 error_code、error_message、finished_at，保留 started_at 为空，不分配租约，无需迁移。

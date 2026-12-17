# RPA 平台 MVP：流程管理、计划配置与 Windows 桌面 Agent

> **口径提示（2026-11-11）**：本文保留早期完整设计和演进背景；当前权威基线为 [当前 MVP 完整设计](当前rpa平台mvp设计.md)。Agent 从 Python 常驻服务全面迁移为 Tauri 2 + Rust 桌面应用及 Rust 核心；流程业务代码仍以 Python 运行。执行状态、指定 Agent、参数表单、日志来源和结果采集等业务契约仍以当前基线、API 契约和迁移 SQL 为准。

## 1. 文档目的

本文定义第一阶段可开发、可联调、可上线试运行的 MVP 设计。MVP 只解决一条闭环：

```text
流程登记/上传版本
  -> 发布流程版本
  -> 创建立即或定时计划
  -> Windows Agent 领取任务
  -> 本机准备环境并启动流程
  -> 回传状态、日志和结果
```

本文是 MVP 的实现基线。接口、数据库字段、状态机和 Agent 行为以本文为准；完整平台中的 OTP、自动路由、并行执行、复杂审批等能力不属于本阶段。

### 当前已冻结的流程管理规则

- 新增正式流程必须同时提交首个版本号和流程 ZIP；包校验成功后版本直接发布，失败时回滚流程和 COS 对象。
- 流程没有独立人工启停操作。存在 `PUBLISHED` 版本为“启动”，否则为“禁用”。
- 流程列表展示最新版本、`/` 拼接的版本列表、状态和更新时间，操作为编辑、详情、删除；主要新增按钮位于 Header。
- 版本详情展示版本信息列表，并支持版本启用、停用和删除。删除最后一个版本时同步删除流程和对应流程包对象。

## 2. MVP 范围

### 2.1 必须包含

| 能力 | MVP 行为 |
|---|---|
| 流程管理 | 创建首版本、编辑、查看、删除流程；状态由版本派生 |
| 流程版本 | 上传 ZIP、manifest 校验、上传即发布、启用/停用/删除、查看版本 |
| 计划配置 | 立即执行、Cron 定时执行、暂停/恢复、手工触发 |
| 机器人管理（Agent） | 绑定设备、心跳、在线状态、暂停领取、解绑 |
| 任务执行 | Agent 轮询、领取、准备环境、启动、取消、完成 |
| 运行记录 | 状态、耗时、退出码、错误摘要、基础日志和输出结果 |
| 浏览器 | Agent 检测 Chrome/Sincerely，按计划选择一个浏览器 |
| 环境隔离 | 每个流程版本独立 Python venv，依赖按 lock 文件安装 |
| 可靠性 | lease、幂等、断网本地日志、Agent 重启恢复裁决 |

### 2.2 明确不包含

- Android OTP、短信队列和 `rpa_sdk.otp`。
- 计划创建时允许不指定版本，由服务端绑定当时最新的 `PUBLISHED` 版本；计划创建后版本绑定不再变化。
- 多 Agent 自动路由；MVP 计划必须指定一个 Agent。
- 并行执行；MVP 每台 Agent 同时最多运行一个任务，所有流程按 `SERIAL` 执行。
- 流程审批流、多人会签、复杂 RBAC 和多租户运营后台。
- WebSocket/SSE 实时推送；Web 端通过 HTTP 查询和轮询刷新。
- 远程重启、诊断包、灰度发布、自动更新和外部 Secret Manager。
- 服务端直接执行 Python；服务端只生成任务，Agent 执行脚本。

后续功能不能通过修改 MVP 现有字段语义实现，必须增加可选字段和新状态，并保持旧 Agent/流程包兼容。

## 3. 总体架构

### 3.1 组件

```text
                    +----------------------+
                    | React Web Console    |
                    | 流程/版本/计划/任务  |
                    +----------+-----------+
                               | HTTPS
                    +----------v-----------+
                    | RPA API Server       |
                    | FastAPI + 内置 Scheduler|
                    +---+--------------+---+
                        |              |
                 +------v-----+  +-----v------+
                 | MySQL      |  | 文件/COS   |
                 | 事实状态源 |  | 流程与附件 |
                 +------------+  +------------+
                               ^
                               | HTTPS poll/claim/heartbeat
                    +----------+-----------+
                    | Windows Desktop Agent|
                    | Tauri + Rust         |
                    +----------+-----------+
                               |
                    +----------v-----------+
                    | Python venv 流程进程 |
                    | Chrome/Sincerely     |
                    +----------------------+
```

### 3.2 MVP 部署形态

首期只部署 API，不单独部署 Scheduler。每个 API Pod 都启动 Scheduler 循环，但通过 MySQL 租约选举出一个 active leader，只有 leader 执行 Cron 扫描；其他 Pod 只提供 API 和等待接管。leader 持有短租约并持续续租，故障后其他 Pod 可在租约过期后接管。任务生成仍依赖数据库唯一约束兜底，因此即使 leader 切换或重复扫描也不会重复生成。

开发、测试、预发布和生产均使用 COS，不使用环境特有的 LocalStorage 分支。COS endpoint、bucket、region、prefix、secret 引用和 URL 有效期统一从 Nacos 配置读取；Kubernetes 只注入 Nacos 地址、namespace、group 和 data id。

```text
Web -> API -> MySQL
          -> ObjectStore
Scheduler（API Pod 内 leader） -> MySQL
Agent -> API
Agent -> ObjectStore（短期下载/上传 URL）
```

MVP 不强依赖 Redis。若已有 Redis，可只用于唤醒通知；通知丢失不能影响任务正确性，Agent 必须继续定时轮询。

### 3.3 技术选型

| 模块 | 选择 |
|---|---|
| API | FastAPI + SQLAlchemy 2 + Alembic |
| Web | React + TypeScript + Ant Design |
| 数据库 | MySQL 8.0 或 MariaDB 10.2+，UTC `DATETIME(6)` |
| 对象存储 | 腾讯云 COS，所有环境一致；连接配置来自 Nacos |
| Agent | Tauri 2 + Rust + React/TypeScript |
| Python 环境 | Agent 侧 uv + 独立 venv |
| 进程管理 | Windows Job Object |
| 通信 | HTTPS JSON；MVP 不要求 WebSocket |

### 3.4 Nacos 与 COS 配置

所有环境统一使用 COS。API 不把 bucket、密钥或 endpoint 写死在代码和 Kubernetes manifest 中，只读取 Nacos 配置：

```yaml
storage:
  provider: cos
  region: ap-guangzhou
  bucket: rpa-platform-${ENV}
  endpoint: https://cos.ap-guangzhou.myqcloud.com
  artifact_prefix: artifacts/
  execution_prefix: executions/
  signed_url_expire_seconds: 900
  secret_id: ${secret-ref}
  secret_key: ${secret-ref}
```

`artifact_prefix` 和 `execution_prefix` 是 COS 对象 key 的目录前缀，不是本地目录，也不是 Bucket 名称：

```text
artifact_prefix  = artifacts/
execution_prefix = executions/

流程包：artifacts/{process_id}/{version}/{sha256}/{upload_id}/package.zip；首版本及已有历史版本可能没有 upload_id，下载使用版本保存的完整 key。
运行附件：executions/{execution_id}/{type}/{file_name}
```

通常不需要修改，保持 `artifacts/`、`executions/` 即可。只有多个系统共用同一 Bucket、需要按项目/环境隔离，或已有约定目录时，才改成例如 `rpa-prod/artifacts/` 和 `rpa-prod/executions/`；修改后新对象会进入新前缀，历史对象不会自动搬迁。

Kubernetes 只注入 `NACOS_SERVER_ADDRESSES`、`NACOS_NAMESPACE`、`NACOS_GROUP`、`NACOS_DATA_ID`。开发、测试、预发布和生产使用不同 COS bucket 或 prefix，但 API、Agent 和上传下载流程保持一致。COS 访问失败时任务进入明确错误状态，不回退到本地文件存储。

## 4. 领域模型

### 4.1 对象关系

```text
Process 1 --- N ProcessVersion
Process 1 --- N TaskPlan
ProcessVersion 1 --- N TaskPlan
ProcessVersion 1 --- N TaskInputFile
TaskPlan 1 --- N TaskExecution
AgentDevice 1 --- N TaskExecution
TaskExecution 1 --- N ExecutionLog
TaskExecution 1 --- N ExecutionArtifact
ProcessVersion 1 --- N TaskInputFile
```

### 4.2 Process 流程

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | ULID | 主键 |
| `code` | varchar(64) | 租户内唯一，创建后不可修改 |
| `name` | varchar(128) | 展示名称 |
| `description` | varchar(1000) | 说明 |
| `enabled` | bool | 由是否存在 `PUBLISHED` 版本派生的状态缓存 |
| `owner` | varchar(128) | 负责人 |
| `created_at/updated_at` | datetime | UTC 时间 |

没有 `PUBLISHED` 版本时不能创建计划或产生新执行；历史版本和历史执行仍可查询。

### 4.3 ProcessVersion 流程版本

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | ULID | 主键 |
| `process_id` | ULID | 所属流程 |
| `version` | varchar(32) | 流程内唯一，例如 `1.0.0` |
| `status` | enum | `PUBLISHED/RETIRED` |
| `artifact_key` | varchar(500) | ZIP 对象路径 |
| `artifact_sha256` | char(64) | 下载后必须重新校验 |
| `artifact_size` | bigint | 字节数 |
| `manifest` | JSON | 已校验后的 manifest 快照 |
| `parameter_schema` | JSON | 参数 JSON Schema 快照 |
| `result_schema` | JSON | 输出 JSON Schema 快照，可为空 |
| `published_at` | datetime | 发布时间 |
| `created_by` | varchar(128) | 创建/发布操作用户名快照 |

状态只有两个：

```text
上传并校验成功 -> PUBLISHED
PUBLISHED --删除/停用--> RETIRED
```

上传并通过校验后版本立即进入 `PUBLISHED`，不存在草稿状态。版本停用把状态改为 `RETIRED`；版本删除会删除版本记录和流程包对象，但不删除历史执行或日志。停用版本后，已绑定该版本的计划不能再次触发，页面显示版本不可用并返回 `VERSION_UNAVAILABLE` 错误码。将 `RETIRED` 改回 `PUBLISHED` 即为版本启用，必须写审计记录。删除最后一个版本时流程记录一并删除。

### 4.4 TaskPlan 任务计划

MVP 计划固定指定 Agent。创建计划时如果请求未提供 `processVersionId`，服务端在同一事务中查询该流程最新的 `PUBLISHED` 版本并写入 `process_version_id`。计划创建完成后，即使上传了更新版本，原计划仍绑定创建时的版本；需要使用新版本时，编辑计划重新选择版本或新建计划。

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | ULID | 主键 |
| `process_id` | ULID | 流程 |
| `process_version_id` | ULID | 创建计划时解析并固定的已发布版本 |
| `agent_id` | ULID | 固定执行 Agent |
| `name` | varchar(128) | 计划名称 |
| `trigger_type` | enum | `IMMEDIATE/SCHEDULED/CRON` |
| `cron_expression` | varchar(128) | CRON 时填写 |
| `scheduled_at` | datetime(6) | 指定时间单次执行的原定时间 UTC；SCHEDULED 必填 |
| `parameters` | JSON | 参数快照，敏感值加密存储 |
| `browser` | JSON | 浏览器类型、profile 策略 |
| `enabled` | bool | 是否启用 |
| `next_fire_at` | datetime | 下一次触发时间，UTC |
| `created_by` | varchar(128) | 创建计划的用户名快照 |
| `created_at/updated_at` | datetime | 创建/更新时间，UTC |

规则：

- `IMMEDIATE` 创建计划时只生成一次执行；重复提交依靠 `X-Request-Id` 幂等。
- `CRON` 计划由 API 内置 Scheduler 扫描，到点生成一次执行。业务时区固定为 `Asia/Shanghai`，不在数据库保存 timezone 字段。
- MVP 的重叠策略固定为 `SKIP`：同一计划已有 `QUEUED/RUNNING` 执行时，本次触发只记录跳过，不创建第二个执行。
- MVP 的失火策略固定为 `FIRE_ONCE`：服务停止期间错过多个触发点，恢复后最多补一次，并记录原定 `scheduled_fire_time`。

`overlap_policy` 解决“上一次还没结束，下一次是否允许再开一份”的问题；MVP 固定 `SKIP`，因为 Agent 单任务运行，避免同一店铺或账号被重复操作。`misfire_policy` 解决“服务停机或 Scheduler 故障，错过触发时间后怎么办”的问题；MVP 固定 `FIRE_ONCE`，恢复后只补一次，不按错过的每个时间点批量追跑。二者是调度算法规则，MVP 不作为可编辑数据库字段保存。

### 4.5 TaskExecution 任务执行

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | ULID | 执行 ID |
| `plan_id` | ULID | 来源计划，可为空（手工单次执行时保留来源） |
| `request_id` | varchar(128) | 客户端请求幂等键，用于防止重复创建执行 |
| `request_id_hash` | char(64) | `request_id` 的 SHA-256，用于唯一索引；原字段不建索引 |
| `scheduled_fire_time` | datetime | Cron 原定触发时间 |
| `process_version_id` | ULID | 实际版本快照 |
| `artifact_sha256` | char(64) | 执行实际使用的流程包内容指纹，防止制品被替换 |
| `agent_id` | ULID | 领取后的 Agent |
| `status` | enum | 见状态机 |
| `attempt` | int | 第几次执行尝试；MVP 自动重试关闭，固定为 1，保留给后续重试链路 |
| `lease_token_hash` | char(64) | 本次 Agent 租约秘密的哈希，服务端不保存明文 |
| `lease_generation` | bigint | 单调递增的 fencing 版本，拒绝旧 Agent 写入 |
| `lease_until` | datetime | 租约失效时间，超过后任务可被服务端回收 |
| `exit_code` | int | 进程退出码 |
| `error_code/error_message` | ... | 脱敏错误摘要 |
| `started_at/finished_at` | datetime | 运行时间 |
| `input_snapshot` | JSON | 执行时实际收到的参数快照，用于审计和复现；敏感值加密/掩码 |
| `output_snapshot` | JSON | 流程输出结果快照，用于 Web 展示、审计和下游读取 |

### 4.6 AgentDevice

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | ULID | 主键 |
| `name` | varchar(128) | 设备名称 |
| `fingerprint` | varchar(256) | 设备指纹，不直接建立索引 |
| `fingerprint_hash` | char(64) | 设备指纹 SHA-256，用于唯一索引；原字段不建索引 |
| `agent_version` | varchar(32) | Agent 版本 |
| `status` | enum | `PENDING/ONLINE/OFFLINE/REVOKED` |
| `receive_enabled` | bool | 是否允许领取新任务 |
| `os/arch` | varchar | 能力 |
| `browsers` | JSON | Chrome/Sincerely 版本、路径和协议能力 |
| `interactive_session` | bool | 是否存在可操作桌面会话 |
| `last_seen_at` | datetime | 最后心跳 |
| `token_hash` | char(64) | 设备 Token 哈希 |

### 4.7 日志和附件

`execution_log` 最小字段：

```text
execution_id, seq, timestamp, log_source, level, event, message, fields
```

`log_source` 用于区分日志产生方，取值只有 `PLATFORM` 和 `PROCESS`；`event` 只表示具体事件名称，不承担来源语义。

流程脚本、SDK 和流程依赖产生的日志统一为 `PROCESS`。SDK 的 `SYSTEM/BUSINESS` 兼容参数不再作为分类输出；执行服务、API、Scheduler 的监管事件为 `PLATFORM`。SDK 本地级别/组件属于日志内容元数据，不参与来源分类。本期不新增日志脱敏逻辑，现有 SDK 行为维持。

- `PLATFORM`：API、Scheduler、Agent 产生的生命周期和基础设施事件，例如 `execution.created`、`execution.claimed`、`environment.preparing`、`browser.started`、`lease.renewed`、`execution.completed`。
- `PROCESS`：流程脚本通过结构化日志或 stdout/stderr 适配器产生的业务事件，例如 `order.opened`、`login.started`、`review.completed`、`legacy.stdout`、`legacy.stderr`。

Web 按 `execution_id` 分页查询时可使用 `log_source` 筛选；排序仍以 `(execution_id, seq)` 为准。平台和流程日志共用同一条 seq 序列，便于断网补报和还原完整时序。DDL 的默认值 `PROCESS` 仅用于兼容未携带来源的旧流程日志；平台写入必须显式传 `PLATFORM`。

`(execution_id, seq)` 是展示游标主键；可重试日志由 `(execution_id, event_id)` 唯一键保证幂等，payload hash 用于检测相同 ID 的内容冲突。MVP 热日志先存 MySQL，单次任务超过限制时后续归档到 COS 并在数据库保存引用。截图、HTML、下载文件只保存对象元数据，不直接塞入日志字段。本期不新增日志脱敏处理；SDK 现有处理保持不变。

`ExecutionArtifact` 是一次任务产生的非结构化文件登记表，不是流程包本身。它把任务和 COS 对象关联起来：

```text
execution_artifact:
  id, execution_id, type, file_name, object_key, object_key_hash,
  sha256, size, content_type, created_at
```

典型 `type`：`SCREENSHOT`、`HTML`、`DOWNLOAD`、`RESULT_FILE`、`LOG_ARCHIVE`。Agent 上传文件到 COS 后，服务端保存 metadata；Web 通过短期下载 URL 查看或下载。作用是：

1. 避免把二进制和大文本塞进 MySQL 或日志表。
2. 让任务详情可以列出、鉴权和审计所有输出文件。
3. 通过 `sha256/size` 校验文件完整性并支持幂等重传。
4. 按 execution、租户和保留策略统一清理。

流程包属于 `ProcessVersion.artifact_key`；`ExecutionArtifact` 只记录某次运行产生的文件，二者生命周期和权限不同。

### 4.8 审计事件写入时机

`audit_event` 只记录需要追责的低频控制面操作，不替代执行日志。审计记录与业务变更使用同一数据库事务，采用只追加模型；`before_json`/`after_json` 保存脱敏快照，敏感参数只保存掩码或摘要。`actor_type` 取 `USER`、`AGENT`、`SYSTEM`。

| 领域 | `action`（示例） | 写入时机 |
|---|---|---|
| 流程 | `PROCESS_CREATED`、`PROCESS_UPDATED`、`PROCESS_DELETED` | 流程创建、编辑、删除成功时；流程状态由版本状态派生 |
| 流程版本 | `PROCESS_VERSION_PUBLISHED`、`PROCESS_VERSION_RETIRED`、`PROCESS_VERSION_DELETED` | ZIP 上传并校验成功发布、启停或删除时 |
| 计划 | `TASK_PLAN_CREATED`、`TASK_PLAN_UPDATED`、`TASK_PLAN_PAUSED`、`TASK_PLAN_RESUMED`、`TASK_PLAN_DISABLED`、`TASK_PLAN_TRIGGERED` | 计划创建/编辑/启停及用户手工触发成功时 |
| 执行 | `EXECUTION_CANCEL_REQUESTED`、`EXECUTION_CANCELLED`、`EXECUTION_MANUAL_RETRIGGERED` | 用户发起取消、执行确认取消、用户再次触发时 |
| Agent | `AGENT_BIND_CODE_CREATED`、`AGENT_BOUND`、`AGENT_RECEIVE_PAUSED`、`AGENT_RECEIVE_RESUMED`、`AGENT_UNBOUND`、`AGENT_REBOUND`、`AGENT_DELETED` | 绑定码生成、兑换绑定或恢复、暂停/恢复领取、解绑、删除 |
| Agent 状态 | `AGENT_ONLINE`、`AGENT_OFFLINE` | 心跳导致在线状态真正发生变化时去重写入；普通 heartbeat 不写 |
| 数据运维 | `EXECUTION_ARTIFACT_DELETED`、`EXECUTION_LOG_ARCHIVED`、`DATA_RETENTION_CLEANED` | 实际删除/归档/保留期清理完成时（未实现的能力不产生事件） |

Scheduler 自动生成每次 Cron 执行、lease 续租、普通状态轮询和每条日志不写 `audit_event`，这些信息通过 `execution_log`（`log_source=PLATFORM`）及执行状态字段追踪。

`actor_id` 在 `USER`/`AGENT` 场景保存操作者标识；系统动作可为空或填系统实例标识。审计失败必须使同一事务回滚，避免出现“业务已变更但无审计”。

## 5. 流程包和 manifest

### 5.1 包结构

```text
douyin-prescription-1.0.0.zip
  rpa.yaml
  requirements.lock
  src/main.py
  schemas/result.json
  tests/smoke_test.py
  resources/
```

### 5.2 MVP manifest

```yaml
schemaVersion: 1
code: douyin-prescription
version: 1.0.0
runtime:
  python: "3.12"
  entrypoint: "src/main.py"
  lockfile: "requirements.lock"
execution:
  mode: SERIAL
  timeoutSeconds: 3600
  gracefulShutdownSeconds: 15
browsers:
  allowed: [chrome, sincerely]
  default: chrome
  automationMode: drissionpage_cdp
parameters:
  type: object
  required: [serviceUrl, shopName]
  properties:
    serviceUrl:
      type: string
      format: uri
      title: 服务地址
    shopName:
      type: string
      minLength: 1
      title: 店铺名称
    password:
      type: string
      format: password
      x-secret: true
outputs:
  enabled: true
  resultSchema: schemas/result.json
```

### 5.4 `schemas/result.json`

面向流程开发者的编写规范、字段说明、原子写入示例及自测命令统一见 [流程输出规范 v1](../../apps/process-cli/docs/result-schema.md)；可复制的 Schema 和成功/失败结果样例位于 `apps/process-cli/templates/result-contract/`。默认不采集业务结果；只有显式 outputs.enabled:true 才必须提供 Schema。PDD 的商品/上传字段不作为全平台必填字段。新流程推荐通用结果结构，历史流程兼容自己的版本契约。

这是流程定义的输出 JSON Schema，不是 Python 代码。它约束脚本写入 `RPA_OUTPUT_FILE` 的最终结果，让平台可以判断“进程退出码为 0”是否真的代表业务结果合法，并让 Web 按稳定字段展示结果。

示例：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": ["processed", "failed"],
  "properties": {
    "processed": {"type": "integer", "minimum": 0},
    "failed": {"type": "integer", "minimum": 0},
    "message": {"type": "string"}
  },
  "additionalProperties": false
}
```

默认流程省略 outputs 或 enabled:false，仅按退出码和控制异常判定状态，结果不采集、无需 Schema。仅 enabled:true 要求 Schema/结果文件；退出码 0 但缺文件报 OUTPUT_FILE_MISSING，JSON 非法或已实现 Schema 检查失败报 RESULT_SCHEMA_INVALID。非零退出仍失败，启用时合法输出可保留用于诊断。完整 JSON Schema 校验尚未全面接入，enum/items/范围等需本地自测。日志始终采集。

MVP 只允许 `SERIAL`。即使未来某个脚本理论上可并行，也不能在 MVP manifest 中声明并行。

### 5.3 发布校验

服务端必须校验：

1. ZIP 大小和文件数量限制。
2. 禁止绝对路径、`..` 路径和符号链接，防止 Zip Slip。
3. `rpa.yaml` 只能存在一个，`code/version` 与请求一致。
4. 入口文件、lock 文件存在且路径在包内；仅 outputs.enabled:true 时要求结果 Schema。
5. 入口、manifest 和 lock 的哈希登记。
6. 版本号在同一流程内唯一。
7. 流程包不能包含未允许的可执行文件。

MVP 使用 SHA-256 完整性校验；正式签名和密钥轮换属于后续生产化增强，但接口预留 `signature` 和 `key_id` 字段。

## 6. 流程接入步骤

```text
1. 创建 Process
2. 整理旧脚本的配置、浏览器和文件依赖
3. 增加 manifest、lock、结果 Schema 和 smoke test
4. 用 RPA_INPUT_FILE 替代硬编码配置
5. 保留 print() 兼容，逐步迁移结构化日志
6. 本地执行 smoke test
7. 创建版本并上传 ZIP（校验通过后立即发布）
8. 创建固定版本、指定 Agent 的测试计划；不填版本时服务端绑定当前最新版本
10. 立即触发并检查结果
11. 再启用 Cron 计划
```

### 6.1 发布 CLI

`create/publish --package` 接受流程目录或现有 ZIP。传目录时，目录根部必须有 `rpa.yaml`；CLI 先生成临时 ZIP（根目录直接是 rpa.yaml/src/...，不嵌套项目目录名），完成与 ZIP 输入相同的校验后上传到现有 API，成功或失败均清理临时包，不在源码目录生成/覆盖 package.zip。`validate <目录或ZIP>` 使用同一打包校验路径，输出实际待上传 ZIP 的大小和 SHA-256。文件内容不变时，排序/ZIP 元数据保持稳定，使两条命令的哈希一致。

目录打包排除 `.git/.hg/.svn`、`.venv/venv`、Python/测试/类型检查缓存、`node_modules`、`build/dist`、IDE 配置目录、`.env` 及其派生文件，和根部已有 ZIP。资源子目录内 ZIP 仍保留。被纳入包的符号链接/目录联接会报错；不追踪到项目外。入口、lock 文件必须被纳入包；只有显式开启结果采集时才要求结果 Schema，否则在请求前报错。打包限制沿用服务端 200 MiB ZIP、2,000 个文件；上传仍是 multipart ZIP，API、COS 和数据库契约不变。

仓库已提供 `apps/process-cli` 下的 `rpa-process` CLI，把打包校验和首版本创建固化下来：

```text
rpa-process validate
rpa-process create --api https://rpa.example.com --package ./process.zip --username alice
```

发布工具入口与实现统一放在 `apps/process-cli/`，根目录 `scripts/` 属于旧版本。未安装 CLI 时可直接运行源码入口：`python apps/process-cli/rpa-process.py validate ./process.zip` 或 `python apps/process-cli/rpa-process.py create --api ... --package ... --username ...`；已安装的 `rpa-process` 命令保持不变。

开发者手动填写的内容只有业务契约，CLI 自动生成技术字段：

```text
手动填写：入口、Python 版本、参数定义、浏览器允许列表、超时、结果字段；流程 code/version 以及名称、说明、负责人（如需要展示）必须写在 `rpa.yaml`
CLI/平台读取：流程名称、说明、负责人、code、version（均以包内 manifest 为首建事实来源；CLI 不提供同名覆盖参数）
CLI 生成：ZIP 校验报告、artifact_sha256、artifact_size、版本创建请求
平台生成：process_version_id、artifact_key、published_at、published_by
```

发布前 CLI 至少要求：

1. `rpa.yaml` 中必须存在 `code/version/entrypoint`；CLI 不接受另填一套 code/version，服务端以包内值为事实来源。
2. `requirements.lock` 存在且可在干净 venv 安装。
3. 入口文件和 smoke test 存在；仅 outputs.enabled:true 时要求结果 Schema。
4. `browsers.allowed` 只能是 `chrome` 或 `sincerely`。
5. `browsers.automationMode` 只能是 `drissionpage_cdp` 或 `webdriver`，且必须与计划的 `browser.automationMode` 一致。
6. 运行单元测试、smoke test 和结果 Schema 样例校验。
7. 生成 ZIP 后重新计算 SHA-256，提交给服务端复核。

上传成功且服务端校验通过后，版本立即为 `PUBLISHED`。CLI 不提供覆盖已发布版本的操作；同一流程需要新版本时必须使用新的版本号。

流程脚本统一读取：

```text
RPA_EXECUTION_ID
RPA_INPUT_FILE
RPA_OUTPUT_FILE
RPA_SERVER_URL（MVP 可不使用）
RPA_EXECUTION_TOKEN（MVP 可不使用）
RPA_BROWSER_SPEC_FILE
```

MVP 允许先不引入完整 `rpa_sdk`，但必须固定输入文件、输出文件、退出码和日志格式。后续 SDK 接入不能改变这些环境变量名称。

## 7. 计划配置设计

### 7.1 创建任务字段

```json
{
  "processId": "01P...",
  "expectedVersionId": "01V...",
  "agentId": "01A...",
  "name": "明天9点执行一次",
  "triggerType": "SCHEDULED",
  "scheduledAt": "2026-11-04T09:00:00+08:00",
  "cronExpression": null,
  "browser": {"type": "chrome", "automationMode": "drissionpage_cdp"},
  "parameters": {"excelPath": "D:/data/products.xlsx"}
}
```

`expectedVersionId` 为界面预览版本的并发校验值，服务端仍自行绑定最新可用版本。立即执行使用 IMMEDIATE 且 scheduledAt/cronExpression 均为 null；周期任务使用 CRON、填写五段 cronExpression 且 scheduledAt 为 null。返回 scheduledAt/nextFireAt/lastFireAt 均为 UTC ISO 8601（Z）。

### 7.2 Web 页面

MVP 只需要四个页面：

1. **流程列表**：流程状态、当前发布版本、版本列表、负责人、创建任务/编辑/详情/删除操作。
2. **流程详情**：流程信息、版本列表、上传版本、版本启停/删除、manifest 摘要。
3. **任务计划**：流程版本、Agent、一次性（立即/指定时间）或 Cron、参数、浏览器、调度暂停/恢复。
4. **任务列表/详情**：状态、时间、日志、结果、取消、再次触发。
5. **Agent 管理**：Agent 列表、在线状态、能力、当前任务、暂停/恢复领取、解绑、删除、生成一次性绑定码或重绑码。

计划编辑时可以不指定 `processVersionId`。服务端会在创建计划事务中查询该流程最新的 `PUBLISHED` 版本并写入计划；返回结果中必须显示实际绑定的版本。计划编辑时只展示该版本 Schema 定义的参数；服务端创建计划时再次校验。敏感参数只显示掩码，不能回显明文。

### 7.3 计划状态

```text
ENABLED -> PAUSED -> ENABLED
ENABLED -> DISABLED
PAUSED  -> DISABLED
```

暂停计划只阻止后续生成执行，不取消已经运行的任务。停用流程版本后，关联计划显示不可用并禁止触发。

## 8. 执行状态机

```mermaid
stateDiagram-v2
    [*] --> QUEUED
    QUEUED --> RUNNING: Agent claim 成功
    RUNNING --> SUCCEEDED: 退出码 0 + 结果合法
    RUNNING --> FAILED: 非零退出或结果非法
    QUEUED --> CANCELLED: 调度前取消
    RUNNING --> FAILED: 租约过期
    RUNNING --> CANCELLED: 收到取消并终止
    SUCCEEDED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

claim 成功即将执行状态改为 RUNNING；本机准备与流程子进程执行均属运行阶段。取消请求和分配情况分别由 `cancel_requested_at` 与租约字段表示。claim 后若本机准备失败，执行直接进入 FAILED。

MVP 不自动重试带副作用的任务。任务详情提供“使用相同参数新建执行”按钮，由用户显式确认后创建新 execution，并记录 `retry_of`。

## 9. Scheduler 设计

Scheduler 每 10 秒扫描 `ENABLED` 的 Cron 计划：

```text
读取当前 UTC 时间
  -> 按固定 Asia/Shanghai 计算下一个 fire time
  -> 判断是否到期/失火
  -> 检查固定重叠策略 SKIP
  -> 固化流程版本、参数、浏览器和 scheduled_fire_time
  -> 事务内创建 QUEUED execution
  -> 更新 next_fire_at
```

必须建立唯一约束：

```text
UNIQUE(plan_id, scheduled_fire_time)
```

这样 Scheduler 重启、多 Pod 重复扫描或 leader 切换都不会重复生成任务。MySQL leader lease 是效率控制，`UNIQUE(plan_id, scheduled_fire_time)` 是最终正确性防线。

Leader 实现可以使用一张 `scheduler_lock` 表：

```text
lock_name=cron, owner_id=<pod-id>, lease_until=<UTC>
```

每 10 秒执行带条件的 `UPDATE ... WHERE lease_until < NOW() OR owner_id = ?`；更新成功的 Pod 执行扫描并续租，失败的 Pod 不扫描。Pod 崩溃后等待租约过期，其他 Pod 自动接管。不要使用进程内锁或 Kubernetes leader election 作为唯一正确性保证。

Cron 边界测试至少覆盖：

- Asia/Shanghai 固定时区。
- 服务停止后恢复。
- 同一计划已有运行任务。
- 月末、跨日和无效表达式。
- 计划暂停、停用和版本停用。

## 10. Windows Agent 设计

### 10.1 Agent 组件

```text
desktop-agent/
  src/                         # React UI
    pages/Status.tsx
    pages/Tasks.tsx
    pages/Settings.tsx
  src-tauri/src/
    main.rs                    # 单实例和后台任务
    api_client/                # 登录、心跳、claim、状态、日志
    supervisor/                # 任务生命周期
    environment/               # Python/uv/venv/制品
    browser/                   # Chrome/Sincerely 发现与启动适配
    process/                   # Job Object 和进程树
    spool/                     # 离线日志
    commands.rs                # 受限 UI 命令
```

### 10.2 首次绑定

MVP 使用 Web 生成的一次性绑定码：

```text
Web 创建绑定码
  -> Agent 输入绑定码
  -> API 校验并创建 agent_device
  -> API 返回设备 Token
  -> Agent 使用 DPAPI/Credential Manager 保存 Token
  -> Agent 上报能力并进入 ONLINE
```

绑定码短期有效、只能使用一次。设备撤销后，旧 Token 立即失效。

### 10.3 Agent 主循环

```text
启动
  -> 单实例锁
  -> 读取设备 Token
  -> 查询并恢复本地 execution journal
  -> 上报系统/浏览器/磁盘/交互会话能力
  -> 每 5 秒 heartbeat + claim
  -> 本地串行闸门检查
  -> 下载并校验制品
  -> 准备或复用 venv
  -> 创建 Job Object 并启动 Python
  -> 采集 stdout/stderr 和进度
  -> 续租、上传日志
  -> 校验 output.json
  -> complete
  -> 清理临时文件和锁
```

MVP 每个 Agent 同时最多一个 execution，不实现本地等待队列。服务端 claim 前后状态变化由 lease 和数据库条件更新保证；Agent 忙时不 claim 新任务。

### 10.4 Agent UI

主窗口显示：

- Agent 在线/离线状态
- 服务地址和 Agent 版本
- 当前任务、流程版本、运行时长、进度
- 暂停/恢复领取开关
- 取消当前任务
- 最近错误和本地日志目录

关闭窗口默认缩到托盘，后台任务继续运行。退出 Agent 时，如果有任务必须让用户选择“继续后台运行”或“取消任务后退出”。

## 11. Agent 环境准备

### 11.1 本地目录

```text
%ProgramData%\RpaAgent\
  artifacts\<sha256>\package.zip
  packages\<sha256>\
  runtimes\python-3.12\
  envs\<sha256>\.venv\
  work\<execution-id>\input.json
  work\<execution-id>\output.json
  work\<execution-id>\logs.ndjson
  work\<execution-id>\artifacts\
  spool\
  journal\executions.json
```

### 11.2 准备步骤

1. 校验当前用户存在交互式桌面会话。
2. 校验磁盘剩余空间和浏览器能力。
3. 使用短期 URL 下载 ZIP 到临时文件。
4. 计算 SHA-256，与 execution 固化哈希比较。
5. 安全解压到临时目录。
6. 检查或安装 manifest 指定的 Python runtime。
7. 创建 `<sha256>/.venv`，执行 `uv pip sync requirements.lock`。
8. 运行 `tests/smoke_test.py`，通过后写入 `environment.ready`。
9. 原子移动到正式缓存目录。

环境安装失败不得留下可复用的半成品。多个任务虽然在 MVP 中不能并发，但仍要用文件锁防止 Agent 重启期间重复安装。

### 11.3 浏览器

Agent 启动时发现 Chrome/Sincerely 的完整版本、可执行路径和协议能力。计划只能选择已上报且被流程 manifest 允许的浏览器。

当前字段可以表达浏览器选择，但对 DrissionPage 还缺少“启动归属”和“连接端点”语义。浏览器字段分为三层：

1. 计划配置：用户允许选择的浏览器和运行策略。
2. Agent 解析结果：本机真实可执行路径、driver/CDP 能力和临时 profile。
3. 脚本运行时：Agent 启动后注入的连接端点，脚本不能自行猜测本机路径。

Agent 能力上报/内部解析结果：

```json
{
  "type": "chrome | sincerely",
  "version": "151.0.1",
  "executablePath": "C:/Program Files/.../browser.exe",
  "driverPath": "C:/ProgramData/RpaAgent/drivers/.../driver.exe",
  "protocols": ["webdriver", "cdp"],
  "headless": false,
  "profileMode": "ephemeral | named",
  "profileName": "shop-a",
  "window": {"width": 1440, "height": 900},
  "downloadDirectory": "work/downloads"
}
```

其中 `driverPath`、实际 profile 目录和下载目录由 Agent 解析，计划只保存类型、版本约束、profile 模式/名称、是否 headless、窗口尺寸和下载目录策略。Sincerely 若提供兼容 ChromeDriver，则 `protocol=webdriver`；若只提供 Chromium DevTools 协议，则 Agent 使用 `protocol=cdp` 适配器，流程代码不感知差异。

计划中的 `browser` 字段建议固定为：

```json
{
  "type": "chrome | sincerely",
  "versionConstraint": ">=151 <152",
  "automationMode": "drissionpage_cdp | webdriver",
  "headless": false,
  "profileMode": "ephemeral | named",
  "profileName": "shop-a",
  "window": {"width": 1440, "height": 900},
  "downloadPolicy": "task_directory"
}
```

计划只保存 `type`、版本约束、`automationMode`、profile 模式/名称、是否 headless、窗口尺寸和下载策略。`executablePath`、`driverPath`、profile 绝对路径、CDP 端口和真实下载目录不由 Web 填写，全部来自 Agent 能力发现和本次 execution 工作目录，防止计划注入任意本机路径。

### 11.3.1 DrissionPage 适配

DrissionPage 常用的 `ChromiumPage`/`WebPage` Chromium 模式通过 CDP 连接浏览器，通常不需要 ChromeDriver。MVP 对 DrissionPage 的推荐运行方式是：

```text
Agent 根据 browser.type 找到 Chrome/Sincerely 可执行文件
  -> 为本次 execution 创建独立 profile
  -> 使用随机可用端口启动浏览器和 --remote-debugging-port
  -> 等待 /json/version 或 CDP 握手成功
  -> 写入 RPA_BROWSER_SPEC_FILE
  -> Python 脚本用 DrissionPage 连接该 CDP 地址
```

脚本侧示例：

```python
import json
import os
from DrissionPage import ChromiumOptions, ChromiumPage

spec = json.loads(open(os.environ["RPA_BROWSER_SPEC_FILE"], encoding="utf-8").read())
options = ChromiumOptions()
# DrissionPage expects host:port here, for example 127.0.0.1:49321.
options.set_address(spec["cdpEndpoint"])
page = ChromiumPage(options)
```

此模式下：

- `driverPath` 不参与运行，Agent 只负责浏览器进程和 CDP 生命周期。
- `cdpEndpoint` 由 Agent 生成，格式为 `127.0.0.1:<random-port>`，只写入本次任务工作目录和环境文件，不允许计划或 Web 直接填写。
- Agent 启动 CDP 浏览器时必须同时传入本次任务专属的 `--user-data-dir=<managed-profile>`；不能复用用户默认 Chrome profile，否则会产生 profile 锁冲突和跨任务登录态污染。
- Agent 必须把浏览器加入该 execution 的 Job Object；脚本退出后 Agent 关闭 CDP 浏览器并释放 profile 锁。
- `ephemeral` profile 使用任务临时目录；`named` profile 使用 Agent 管理的固定目录，不能把绝对路径传给脚本。
- 脚本不能再调用 `ChromiumPage()` 让 DrissionPage 自己启动第二个浏览器，除非 manifest 明确声明 `launchOwnership=script`。MVP 只支持 `launchOwnership=agent`。

如果后续使用 DrissionPage 的 Selenium 模式，则将 `automationMode` 设为 `webdriver`，Agent 才准备匹配的 driver，并在运行时注入 `webdriverEndpoint` 或受控 driver 配置。两种模式不能同时配置，避免一个任务同时启动 CDP 浏览器和 WebDriver 浏览器。

MVP 支持两种 profile：

- `ephemeral`：每次任务创建临时 profile，任务结束删除。
- `named`：固定目录保留登录态，同一 Agent 同一时间只能被一个任务使用。

浏览器 driver 由 Agent 管理和缓存，流程脚本不能自行下载 driver。Chrome 与 Sincerely 分别维护发现器和 driver/CDP 启动适配器，但对流程暴露同一浏览器配置文件。

## 12. 进程控制与取消

启动结构（DrissionPage/CDP 模式）：

```text
Windows Job Object
  +-- browser.exe --remote-debugging-port=<random>
  +-- python.exe
```

启动结构（WebDriver 模式）：

```text
Windows Job Object
  +-- python.exe
      +-- chromedriver.exe / sincerelydriver.exe
          +-- chrome.exe / sincerely.exe
```

两种模式下浏览器和 Python 都必须加入同一个 Job Object。CDP 模式中 Agent 先启动浏览器并把 `cdpEndpoint` 写入运行时文件；WebDriver 模式中 Agent 为脚本准备受控 driver 配置。Agent 根据 manifest 和计划选择的 `automationMode` 只执行其中一种启动路径。

取消流程：

```text
Web 请求取消
  -> API 写 cancel_requested_at
  -> Agent heartbeat 发现取消
  -> cancel_requested_at 标记取消请求
  -> 写取消文件/发送优雅停止信号
  -> 等待 gracefulShutdownSeconds
  -> 仍未退出则结束 Job Object
  -> 确认子进程树结束
  -> complete cancel
```

Agent 只接受平台返回的已发布 execution，不接受任意脚本路径、PowerShell 或 shell 命令。UI 的取消命令必须带明确 `execution_id`，不能使用“取消当前任务”这种服务端隐式语义。

## 13. Lease、心跳和断网

### 13.1 Lease

MVP 默认 lease 有效期 60 秒，Agent 每 20 秒续租。所有执行写接口都校验：

```text
execution_id + agent_id + lease_generation + lease_token
```

服务端只保存 `lease_token` 哈希。租约过期后，旧 Agent 不能继续写日志、状态和结果。

### 13.2 断网

| 情况 | 行为 |
|---|---|
| claim 前断网 | 不领取任务，继续退避轮询 |
| 下载中断 | 删除/保留临时文件，恢复后重新校验 |
| 执行中断网 | 任务继续运行，日志和结果写本地 |
| lease 续租失败 | 标记 `LEASE_AT_RISK`，停止新的副作用动作；MVP 流程在宽限期后停止 |
| 网络恢复 | 按日志 seq 补报，结果只提交一次 |
| Agent 重启 | 查询服务端 execution 状态和 lease，不凭本地记录重启业务 |

MVP 的脚本需要支持取消文件或安全停止检查；Agent 运行中失联时任务标记为 `FAILED/AGENT_LEASE_EXPIRED`，不自动重放。

## 14. API 契约

### 14.1 流程和版本

```text
GET    /api/v1/processes
POST   /api/v1/processes
GET    /api/v1/processes/{id}
PATCH  /api/v1/processes/{id}
POST   /api/v1/processes/{id}/versions
POST   /api/v1/process-versions/{id}/upload-authorize
POST   /api/v1/process-versions/{id}/submit
POST   /api/v1/process-versions/{id}/retire
POST   /api/v1/process-versions/{id}/restore
DELETE /api/v1/process-versions/{id}
GET    /api/v1/process-versions/{id}
```

### 14.2 计划和任务

```text
GET    /api/v1/task-plans
POST   /api/v1/task-plans
GET    /api/v1/task-plans/{id}
PATCH  /api/v1/task-plans/{id}
POST   /api/v1/task-plans/{id}/pause
POST   /api/v1/task-plans/{id}/resume
POST   /api/v1/task-plans/{id}/trigger
GET    /api/v1/executions
GET    /api/v1/executions/{id}
POST   /api/v1/executions/{id}/cancel
GET    /api/v1/executions/{id}/logs?afterSeq={seq}&logSource={PLATFORM|PROCESS}
```

### 14.3 Agent

```text
POST   /api/v1/agents/bind-codes
GET    /api/v1/agents
GET    /api/v1/agents/{id}
POST   /api/v1/agents/{id}/pause-receive
POST   /api/v1/agents/{id}/resume-receive
POST   /api/v1/agents/{id}/unbind
DELETE /api/v1/agents/{id}
POST   /api/v1/agents/bind/complete
POST   /api/v1/agents/{id}/heartbeat
POST   /api/v1/executions/claim
POST   /api/v1/executions/{id}/lease/renew
POST   /api/v1/executions/{id}/status
POST   /api/v1/executions/{id}/logs:batch
POST   /api/v1/executions/{id}/artifacts/authorize
POST   /api/v1/executions/{id}/complete
```

`GET /executions/{id}/logs` 的 `logSource` 为可选参数；不传时返回合并时序，传 `PLATFORM` 或 `PROCESS` 时只返回对应来源。当前 MVP `POST /executions/{id}/logs:batch` 使用 `{agentId, leaseToken, leaseGeneration, entries}`；条目使用 `eventId/eventTime/logSource/level/event/message/step/fields`。API 返回 `acknowledgedEventIds`，相同 eventId 和内容可安全重试；相同 ID 而内容不同则返回 `LOG_EVENT_CONFLICT`。日志查询支持 afterSeq/limit 游标分页。本期不新增服务端脱敏处理。

`POST /agents/bind-codes` 由 Web 的 Agent 管理页面调用，生成一次性绑定码。响应包含绑定码、过期时间和使用状态；绑定码只展示一次，不能查询明文。Agent 输入绑定码调用 `POST /agents/bind/complete`，成功后换取设备 Token。管理页面还要支持按状态筛选、查看最后心跳/浏览器能力/当前任务、暂停或恢复领取、解绑、重绑和删除。

### 14.4 claim 请求和响应

请求：

```json
{
  "agentId": "01A...",
  "capabilities": {
    "os": "windows",
    "arch": "x64",
    "interactiveSession": true,
    "browsers": [{"type": "chrome", "version": "151.0.1"}]
  },
  "receiveEnabled": true,
  "requestId": "agent-claim-20260904-001"
}
```

响应：

```json
{
  "executionId": "01E...",
  "lease": {
    "token": "opaque-token",
    "generation": 1,
    "until": "2026-09-04T10:30:00Z"
  },
  "process": {
    "code": "douyin-prescription",
    "version": "1.0.0",
    "artifact": {
      "downloadUrl": "https://object-store/signed-url",
      "sha256": "..."
    }
  },
  "runtime": {
    "python": "3.12",
    "entrypoint": "src/main.py",
    "lockfile": "requirements.lock"
  },
  "parameters": {"serviceUrl": "https://example.internal", "shopName": "A 店"},
  "browser": {"type": "chrome", "profileMode": "ephemeral"},
  "timeoutSeconds": 3600
}
```

无任务时返回 `204`。Agent 忙、浏览器不匹配或暂停领取时不能领取任务。

## 15. 认证和安全

MVP 采用最小可用安全模型：

- Web 用户使用 access token；写操作记录操作者。
- Agent 使用绑定后设备 Token，服务端只存哈希，可撤销。
- HTTPS 强制启用；生产禁止明文 HTTP。
- 流程包下载使用短期 URL，Agent 下载后校验 SHA-256。
- `x-secret: true` 参数服务端加密存储，Web 只显示掩码。
- Agent Token 存 Windows Credential Manager 或 DPAPI，不写普通配置文件。
- 日志过滤 `password/token/cookie/authorization/phone/code/secret` 等字段。
- Agent 不接受任意 shell；所有可执行路径必须来自已校验 manifest 和本机白名单。
- 任务、流程版本、Agent 操作带 `trace_id` 和基础审计记录。

MVP 暂不实现完整租户 RBAC，但数据库字段和查询接口应预留 `tenant_id`，禁止后续再用资源名称作为隔离边界。

## 16. Web 运行详情

任务详情至少展示：

```text
流程名称 / 版本
计划名称 / 触发类型
Agent / 浏览器
当前状态 / 状态时间线
创建、开始、结束时间 / 耗时
退出码 / 错误摘要
输入参数（敏感字段掩码）
输出结果
日志列表（按 seq 分页）
取消按钮
使用相同参数重新触发按钮
```

MVP Web 端每 3 秒刷新运行中的任务。日志列表按 `seq` 增量查询，不依赖推送通道。

## 17. 测试设计

### 17.1 后端单元测试

- manifest、ZIP、路径穿越和版本唯一校验。
- JSON Schema 参数校验和敏感字段脱敏。
- Cron 时区、失火和重叠跳过。
- 状态机合法迁移。
- lease 过期、generation fencing 和 complete 幂等。
- 设备撤销后 Token 失效。

### 17.2 Agent 单元测试

- 单实例锁和 Token 存取。
- 浏览器发现和版本匹配。
- 环境缓存命中/未命中/安装失败清理。
- Job Object 取消整个进程树。
- 本地 journal 状态恢复。
- 日志 seq、断网 spool 和补报。

### 17.3 MVP E2E

```text
创建流程 -> 上传 1.0.0 -> 发布
  -> 绑定 Agent -> 创建 IMMEDIATE 计划
  -> Agent claim -> venv -> 启动 Python
  -> 完成 -> Web 查看结果和日志
```

额外必须通过：

1. Cron 计划按 `Asia/Shanghai` 正确触发。
2. 同一计划任务运行中再次到点时被 `SKIP`。
3. Agent 断网后恢复，日志不丢序，结果不重复提交。
4. 取消任务能结束 Python、driver 和浏览器。
5. Agent 重启后不会仅凭 journal 重跑任务。
6. 停用版本后计划触发返回 `VERSION_UNAVAILABLE` 错误码，不创建执行。
7. 重复 POST 使用相同 `X-Request-Id` 不生成重复计划或执行。

## 18. 交付拆分

### M0：契约和基础设施

- API 工程、MySQL migration、对象存储 adapter。
- 流程/版本/计划/执行/Agent 表。
- 通用错误格式、request_id、trace_id。

### M1：流程管理

- Process CRUD。
- 版本上传授权、提交、manifest 校验、发布/停用。
- Web 流程列表、详情和版本管理。

### M2：计划和 Scheduler

- 立即计划、Cron 计划。
- `SKIP` 重叠和 `FIRE_ONCE` 失火。
- 任务列表、详情、取消和手工触发。

### M3：Agent 首条运行链路

- Tauri 绑定、心跳、claim。
- Chrome/Sincerely 能力发现。
- ZIP 下载、SHA-256、Python/venv、脚本启动。
- 状态、退出码和基础日志回传。

### M4：稳定性和验收

- lease renew、fencing、断网 spool、Agent journal。
- Job Object 取消和浏览器清理。
- 完成 E2E、故障测试和试运行部署。

## 19. MVP 验收标准

### 功能

- [ ] 可以创建流程并上传一个不可变版本。
- [ ] 版本 manifest、依赖和入口校验失败时不能发布。
- [ ] 可以创建立即计划和 Cron 计划。
- [ ] 计划创建时解析并固定版本、固定 Agent 和浏览器；未指定版本时绑定创建时最新发布版本。
- [ ] Agent 可以绑定、上线、领取并运行流程。
- [ ] Web 可以查看状态、输出和错误，并可按 `PLATFORM/PROCESS` 筛选日志。
- [ ] Web 可以暂停计划、暂停 Agent 领取和取消任务。

### 正确性

- [ ] Cron 不因 Scheduler 重启重复生成执行。
- [ ] 计划重叠时按 `SKIP` 处理。
- [ ] 版本停用后不再生成可运行执行。
- [ ] 旧 lease 不能提交新日志或结果。
- [ ] complete、日志和创建请求幂等。
- [ ] Agent 断网/重启不重复启动副作用流程。

### 运维

- [ ] Agent 日志、任务状态和错误带 execution ID。
- [ ] 流程包、运行目录和本地 spool 有清理策略。
- [ ] MySQL 有备份和迁移回滚脚本。
- [ ] Agent 绑定 Token 可撤销。
- [ ] 关键失败有明确错误码和可定位日志。
- [ ] 关键控制面变更按审计触发时机写入 `audit_event`，普通 heartbeat/lease 不产生审计噪声。

## 20. MVP 之后的扩展顺序

```text
MVP
  -> LATEST_PUBLISHED 版本影响预检（计划创建时绑定规则已在 MVP 支持）
  -> 多 Agent AUTO 路由
  -> PARALLEL 和资源配额
  -> WebSocket/SSE 实时日志
  -> 审批、灰度、回滚编排
  -> SDK 结构化日志/进度
  -> Android OTP 与 rpa_sdk OTP
  -> Agent 签名更新和诊断包
```

扩展时保持以下稳定边界：

1. 服务端是任务状态事实源。
2. Agent 是桌面进程生命周期唯一所有者。
3. 流程版本不可变。
4. 所有写接口幂等并受 lease fencing 保护。
5. 流程业务代码不依赖 Agent 内部实现。

## 21. MVP 数据库设计

### 21.1 数据库基线

- 数据库使用 MySQL 8.0 或 MariaDB 10.2+，字符集 `utf8mb4`，排序规则 `utf8mb4_unicode_ci`。
- 数据库保存控制面和执行元数据；流程 ZIP、截图、HTML、下载文件和日志归档保存在 COS。
- 所有时间字段使用 UTC `DATETIME(6)`；业务 Cron 计算固定使用 `Asia/Shanghai`，不在数据库保存 timezone 字段。
- 主键使用 26 位 ULID 字符串，由应用生成；数据库不负责生成业务 ID。
- 流程版本上传并校验成功后直接为 `PUBLISHED`；删除/停用只把状态改为 `RETIRED`，不物理删除历史数据。
- `LATEST_PUBLISHED` 是创建计划时的解析策略，不是每次触发时动态解析：API 在事务内查询最新 `PUBLISHED` 版本并写入 `task_plan.process_version_id`。
- `misfire_policy=FIRE_ONCE` 和 `overlap_policy=SKIP` 是 Scheduler 固定算法，不保存为 TaskPlan 字段。
- 生产和开发均使用 COS；COS bucket、endpoint、prefix、凭据引用和 URL 有效期从 Nacos 读取，不进入数据库。
- MVP 建表不创建物理外键；Repository/Application Service 在事务内校验逻辑关联。版本停用使用 `RETIRED`，版本删除清理流程包对象并在删除最后版本时删除流程；历史执行通过自身快照保留。
- 长度大于 64 的字符串列不直接建立索引；幂等或唯一查询使用应用计算的 SHA-256 `CHAR(64)` 哈希列建立索引，并在哈希命中后比较原文。

### 21.2 ER 图

下图表示逻辑关联，不表示数据库物理外键。关联 ID 保留普通索引，由应用层事务校验被引用记录是否存在及状态是否允许。

```mermaid
erDiagram
    PROCESS ||--o{ PROCESS_VERSION : contains
    PROCESS ||--o{ TASK_PLAN : schedules
    PROCESS_VERSION ||--o{ TASK_PLAN : binds
    TASK_PLAN ||--o{ TASK_EXECUTION : creates
    PROCESS_VERSION ||--o{ TASK_EXECUTION : executes
    AGENT_DEVICE ||--o{ TASK_PLAN : assigned_to
    AGENT_DEVICE ||--o{ TASK_EXECUTION : runs
    AGENT_DEVICE ||--o{ AGENT_BIND_CODE : consumes
    TASK_EXECUTION ||--o{ EXECUTION_LOG : emits
    TASK_EXECUTION ||--o{ EXECUTION_ARTIFACT : produces

    PROCESS {
        string id PK
        string code UK
        string name
        string description
        string owner
        boolean enabled
        datetime created_at
        datetime updated_at
    }
    PROCESS_VERSION {
        string id PK
        string process_id
        string version UK
        int published_sequence UK
        string status
        string artifact_key
        string artifact_sha256
        json manifest_json
        json parameter_schema_json
        json result_schema_json
        string created_by
    }
    TASK_PLAN {
        string id PK
        string process_id
        string process_version_id
        string agent_id
        string trigger_type
        string cron_expression
        datetime scheduled_at
        json parameters_json
        json browser_json
        boolean enabled
        string created_by
    }
    TASK_EXECUTION {
        string id PK
        string plan_id
        string request_id
        string request_id_hash UK
        string process_version_id
        string agent_id
        string status
        int attempt
        int lease_generation
        datetime lease_until
    }
    AGENT_DEVICE {
        string id PK
        string name
        string fingerprint
        string fingerprint_hash UK
        string status
        boolean receive_enabled
        json browsers_json
        datetime last_seen_at
    }
    AGENT_BIND_CODE {
        string id PK
        string code_hash UK
        string created_by
        datetime expires_at
        datetime used_at
        string used_agent_id
    }
    EXECUTION_LOG {
        string execution_id
        int seq PK
        string log_source
        string event
        text message
        json fields_json
    }
    EXECUTION_ARTIFACT {
        string id PK
        string execution_id
        string type
        string object_key
        string object_key_hash UK
        string sha256
    }
    SCHEDULER_LOCK {
        string lock_name PK
        string owner_id
        datetime lease_until
        datetime updated_at
    }
    AUDIT_EVENT {
        string id PK
        string actor_type
        string actor_id
        string action
        string resource_type
        string resource_id
        datetime created_at
    }
```

### 21.3 表职责和关键约束

| 表 | 职责 | 关键约束 |
|---|---|---|
| `process` | 流程业务能力目录 | `code` 唯一；停用后不生成新执行 |
| `process_version` | 不可变流程包和 manifest 快照 | `(process_id, version)` 唯一；只允许 `PUBLISHED/RETIRED`；逻辑关联由应用校验 |
| `task_plan` | 固定版本、固定 Agent 的立即/指定时间单次/Cron 配置 | 保存创建时解析的 `process_version_id`；不保存 timezone/misfire/overlap |
| `task_execution` | 一次实际运行和 lease | `request_id_hash` 幂等；`(plan_id, scheduled_fire_time)` 防 Cron 重复 |
| `agent_device` | Windows Agent 设备、能力和心跳 | `fingerprint_hash` 唯一；原 fingerprint 不索引；Token 只保存哈希 |
| `agent_bind_code` | Web 生成、Agent 一次性兑换的绑定码 | code_hash 唯一、过期一次性使用 |
| `execution_log` | 运行结构化日志 | `log_source` 区分 `PLATFORM/PROCESS`；`(execution_id, seq)` 唯一，支持断网补报 |
| `execution_artifact` | 运行文件的 COS 元数据 | 使用 `object_key_hash` 幂等，长 object key 本身不索引 |
| `scheduler_lock` | API Pod 内 Scheduler leader 租约 | `lock_name` 单行；只有持有未过期租约的 Pod 扫描 Cron |
| `audit_event` | 关键操作审计 | 仅记录低频可追责操作；与业务变更同事务、只追加 |

### 21.4 建表语句（MySQL 8.0 / MariaDB 10.2+）

下面 SQL 是 MVP 的初始化基线，不创建 `FOREIGN KEY`。每个列都包含中文 `COMMENT`；长度大于 64 的字符串原值列不建索引，需要唯一或幂等查询时改用 SHA-256 `CHAR(64)` 辅助列。完整可执行文件见 [`mvp_platform_schema.sql`](mvp_platform_schema.sql)。生产迁移应拆为带版本号的 Alembic/SQL migration，不直接修改已执行的建表文件。

```sql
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
  agent_id VARCHAR(26) NULL COMMENT '待分配或固定执行 Agent ID',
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
  event_id VARCHAR(64) NULL COMMENT '执行内稳定日志标识',
  payload_hash CHAR(64) NULL COMMENT '规范化日志内容 SHA-256',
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
```

### 21.5 LATEST_PUBLISHED 的数据库事务

创建计划时，API 不把“最新版本”留给 Scheduler 再解析，而是在同一个事务中完成：

```sql
START TRANSACTION;
SELECT id
  FROM process_version
 WHERE process_id = :process_id
   AND status = 'PUBLISHED'
 ORDER BY published_sequence DESC
 LIMIT 1
 FOR UPDATE;

INSERT INTO task_plan (
  id, process_id, process_version_id, agent_id, name,
  trigger_type, cron_expression, parameters_json, browser_json,
  enabled, created_by, created_at, updated_at
) VALUES (...);
COMMIT;
```

如果调用方显式传入版本，服务端校验该版本属于流程且状态为 `PUBLISHED`；如果不传，服务端绑定查询到的最新版本。以后上传新版本只新增 `process_version` 行，不更新已有 `task_plan.process_version_id`。

### 21.6 Scheduler leader 伪代码

2026-12-08 任务 01 已实现独立续租和失锁协作停止，本地有效期保护仍由任务 02 交付。方案及已接受边界见 [后端设计](03-backend-design.md#scheduler-独立续租设计2026-12-08已确认待实现)。当前调度方式如下。

```text
每个 API Pod 启动 scheduler_loop
  -> 尝试抢占 scheduler_lock(lock_name='cron')
  -> 未持有租约：等待配置的 scheduler_poll_seconds 后重试
  -> 持有租约：独立线程每 10 秒续租 30 秒领导租约
  -> 同步执行 tick：回收执行租约、分配待分配执行、扫描到期 CRON/SCHEDULED 计划
  -> 阶段切换、每个计划及创建执行/推进时间前检查本轮停止标记
       - 续租失败或异常：设置停止标记，本轮不重试续租
       - 已开始事务允许完成，检查点之后停止后续操作
       - CRON 保持已有活动执行检查及 FIRE_ONCE；创建执行与推进时间仍为两个事务
       - SCHEDULED 保持创建执行与消费计划的同事务语义
       - 保留 UNIQUE(plan_id, scheduled_fire_time) 作为最终幂等约束
  -> finally 通知续租退出，并等待在途续租完成；本轮返回后才可重新竞争
  -> 等待配置的 scheduler_poll_seconds 后开始下一轮
```

### 21.7 数据保留和删除

- `process_version`、`task_plan`、`task_execution` 不物理删除，使用 `RETIRED` 或状态字段保留历史关联。
- `execution_log`、`execution_artifact` 和 COS 对象按租户/环境策略定期清理；清理动作写入 `audit_event`。
- 删除流程版本前必须检查是否存在活动计划；存在时先停用计划或返回 `VERSION_IN_USE`。
- Agent 绑定码只保留哈希和必要审计信息，过期绑定码可定期删除；已使用绑定码的 `used_agent_id` 保留用于追溯。



## 拼多多非药商品流程（2026-09-18）

新增独立流程包 `processes/pdd-non-drug-sale`，使用 DrissionPage 接入 Agent 的 CDP 浏览器。输入为 Excel 路径及明确的售价规则；一行商品对应一个单规格商品。按商品名搜索分类、选择弹窗首项、等待分类加载、选择精确品牌，再填写图片、标题、库存、价格、规格编码并提交。完整契约见 [13-pdd-non-drug-sale.md](13-pdd-non-drug-sale.md)。本次不变更平台 Web、后端 API、数据库或表结构。SDK 本地运行能力现包含 OTP、控制台日志与浏览器直启；日志 JSON/text 均只写 stdout，Agent 的结构化上报和附件上报属于后续扩展。


## SDK 本地运行更新（2026-09-20）

以 [14-sdk-local-runtime.md](14-sdk-local-runtime.md) 为本地运行、控制台日志与浏览器启动的现行契约。PDD 1.1.0 使用 SDK 本地直启，无需 RPA_BROWSER_SPEC_FILE。历史 SDK 控制台的系统/业务分类仅用于旧版本地输出，不作为平台来源；当前 SDK 统一标记 `PROCESS`。平台执行服务实时采集、缓存和上报。本段关于平台托管/日志补报属于当时记录，现由日志模块任务清单更新。


## 中文用户名传输修复（2026-11-03）

中文用户名从发布 CLI/Web 请求到 API、数据库快照、JSON 回读和 Web 发布人/创建人展示贯通。新头 X-Username-UTF8 严格解码一次；旧 X-Username 保持兼容。默认 Web 身份仍为 web-user，本变更不引入登录模块。


## 从流程创建任务与入参校验（2026-11-03）

流程列表和流程详情提供“创建任务”，禁用流程禁止创建。复用任务计划页面的创建弹窗，并预选流程；主菜单仍保持四个。
创建时读取最新 PUBLISHED 版本的 parameterSchema，展示版本号、必填标记、中文说明、默认值。基础类型使用表单控件；对象/数组使用 JSON 编辑。服务端按最终绑定版本再次校验 JSON Schema（required/type/enum/范围/嵌套等），失败时不写入计划或执行，返回 422 PARAMETERS_INVALID 和 details（path/message）。Schema 无效返回 PARAMETER_SCHEMA_INVALID。
客户端提交 expectedVersionId，服务端在创建事务中选择最新 PUBLISHED；若预览版本已变化，返回 409 TASK_PLAN_VERSION_CHANGED，要求重载并核对参数。创建成功固定绑定版本，后续发布不改变该计划。
立即一次性任务使用 IMMEDIATE，创建后只生成一次执行；周期定时任务使用 CRON，Cron 必填并校验，固定北京时间，展示下次触发时间。一次性任务不展示暂停/恢复周期调度操作。参数文件路径指向执行 Agent 机器，平台不验证本机文件存在。
用户已确认：一次性任务可立即执行（IMMEDIATE）或指定时间执行一次（SCHEDULED）；周期任务使用 CRON。SCHEDULED 使用 scheduledAt（必须带时区且晚于当前时间），前端按北京时间解释所选时间，后端转 UTC 存储 scheduled_at DATETIME(6)。非 SCHEDULED 禁止 scheduledAt；非 CRON 禁止 cronExpression。Scheduler 到期只生成一次执行，并原子完成已触发状态/next_fire_at 清空，暂停与恢复保留原定时间，已触发后禁止恢复。任务列表展示中文类型、原定时间、下次触发时间；创建后版本固定。数据库迁移 009 扩展类型枚举、增加 scheduled_at 中文描述并更新 CHECK，保留无外键及索引规范。


## 带类型参数与 Excel 输入（2026-11-03）

参数使用 JSON Schema 标准类型 string/integer/number/boolean/object/array，properties 的命名字段须声明 type（或 $ref/组合 Schema）。Excel 字段定义为 type:string + format:excel，不使用非标准 type:excel；Web 显示类型并提供上传控件，仍兼容手填 Agent 本地路径。旧已发布版本的 string excelPath 视为 Excel 字段，保留原版本快照不改写。
上传链路：Web multipart POST /api/v1/task-input-files（processId、expectedVersionId、parameterName、file）；校验真实 XLSX/XLS 工作簿、扩展名、20 MiB 限制后上传 COS，保存 task_input_file 元数据，返回 reference=rpa-file://ID。计划/执行参数快照保存引用字符串，服务端核对文件所属版本、参数名和上传用户名，不接收任意 COS key/URL；定时任务重复使用相同不可变文件。
Agent claim 返回 inputFiles 元数据；下载使用 POST /api/v1/executions/{executionId}/input-files/{fileId}/download，携带 agentId/leaseToken/leaseGeneration。服务器校验当前租约及执行快照实际引用该文件。Agent 下载并核对 SHA-256/字节数，保存到本次执行 input-files 目录；仅运行 input.json 将引用替换为绝对本地路径，数据库快照仍保留引用。失败记录 FAILED、错误码及 PLATFORM 日志，业务脚本不启动。
COS 使用原 execution_prefix 下的 inputs/{id}/file.xlsx 或 file.xls；新增 task_input_file 表，26 位应用 ID、UTC DATETIME(6)、中文 COMMENT、无物理外键，长度超过 64 的列不建立索引。上传/删除写审计；已绑定计划的输入文件保留，禁止删除；未使用文件可由同一上传用户删除，Web 取消/替换草稿时清理。

`task_input_file` 列定义：`id VARCHAR(26)` 文件 ID，`process_version_id VARCHAR(26)` 流程版本，`parameter_name VARCHAR(128)` 顶层 Excel 参数，`file_name VARCHAR(255)` 文件名，`object_key VARCHAR(500)` COS 路径，`sha256 CHAR(64)` 内容摘要，`size_bytes BIGINT` 文件大小，`content_type VARCHAR(128)` 文件媒体类型，`created_by VARCHAR(128)` 上传用户名，`created_at DATETIME(6)` UTC 上传时间。除主键及版本 ID 普通索引外，不建索引；全部字段带中文 COMMENT；没有物理外键。
原流程仍以 excelPath 本地路径读取 Excel，无需理解 COS 或文件引用。新增/上传版本先验证参数类型；原已发布版本不批量重写。所有日期和展示时区按北京时间。

MVP SQLite/API 与桌面 Agent 的参考测试已包含 Excel 实际子进程读取；真实 Nacos/MySQL/COS opt-in 测试命令：`RPA_CONFIG_SOURCE=nacos RPA_RUN_EXCEL_LIVE=1 python -m pytest apps/api/tests/rpa_mvp/test_excel_execution.py -k live`。测试需检测 MySQL 中无其他 QUEUED 执行，按唯一测试标识清理数据库行和精确 COS 对象。

```sql
CREATE TABLE IF NOT EXISTS task_input_file (
  id VARCHAR(26) NOT NULL COMMENT '输入文件主键，应用生成的 ULID',
  process_version_id VARCHAR(26) NOT NULL COMMENT '文件绑定的流程版本 ID',
  parameter_name VARCHAR(128) NOT NULL COMMENT '对应的顶层参数名称',
  file_name VARCHAR(255) NOT NULL COMMENT '上传文件名快照',
  object_key VARCHAR(500) NOT NULL COMMENT '不可变 COS 对象路径',
  sha256 VARCHAR(64) NOT NULL COMMENT '文件 SHA-256 校验值',
  size_bytes BIGINT NOT NULL COMMENT '文件字节数',
  content_type VARCHAR(128) NOT NULL COMMENT '校验后的文件媒体类型',
  created_by VARCHAR(128) NOT NULL COMMENT '上传用户名快照',
  created_at DATETIME(6) NOT NULL COMMENT '上传时间 UTC',
  PRIMARY KEY (id),
  KEY ix_task_input_file_process_version_id (process_version_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务 Excel 输入文件';
```

增量迁移的唯一来源为 `apps/api/migrations/010_task_input_file.sql`。

```mermaid
erDiagram
    PROCESS_VERSION ||--o{ TASK_INPUT_FILE : accepts
    TASK_INPUT_FILE {
        string id PK
        string process_version_id
        string parameter_name
        string file_name
        string object_key
        string sha256
        int size_bytes
        string content_type
        string created_by
        datetime created_at
    }
```


## 任务参数表单与平台执行模式（2026-11-04）

任务创建页面默认显示必填参数；可选字段必须使用 Schema 扩展 `x-task-visible: true` 明确允许 Web 展示。PDD 创建任务仅需 excelPath；其他参数使用流程内部默认值。平台来源固定正式上架，mode=validate/prepare 仅供本地开发测试，不能由 Web 任务选择。

可选字段可用 `x-task-hidden-when: [SHOP_AFFINITY]` 在匹配的分配策略下隐藏，优先于 `x-task-visible: true`。全局必填字段始终显示。快手流程在店铺固定分配时隐藏手填店铺名称、账号和密码，保留店铺选择和 Excel 上传。


## 流程创建任务表单精简（2026-11-04）

普通 Web 创建表单只显示 Schema.required 与明确设置 `x-task-visible: true` 的字段，避免所有可选调试参数自动铺满页面。PDD Web 任务只要求 excelPath；实际上架模式由 Agent 的 RPA_EXECUTION_SOURCE=platform 固定。mode=validate/prepare 只供流程开发及本地运行。



## Agent 在线状态与租约恢复（2026-11-04）

Agent 默认每 5 秒在 run_cycle 起始处向中心发送心跳。`agent_device.status` 是最后一次上报状态，不代表实时在线；有效在线以 `last_seen_at` 距服务端 UTC 当前时间不超过 30 秒计算。Agent 列表 API 返回过期 ONLINE 为 OFFLINE，领取接口也必须拒绝过期心跳，避免孤儿 Agent 接新任务。Web Agent 页面每 5 秒刷新机器列表。

Tauri Agent 运行于当前登录 Windows 用户交互会话，以支持可见浏览器自动化；不是 Session 0 服务。自动启动复选框写入当前用户 Run 项，启动 watchdog 监护桌面进程；异常退出后自动重启，正常退出则停止。用户登出或关机后停止心跳。

Agent claim 成功即进入 `RUNNING`；已领取租约过期转 `FAILED/AGENT_LEASE_EXPIRED`，不重新排队、不自动重领。只有未领取的 `QUEUED` 执行可以再次 claim。claim 和回收写 `PLATFORM` 日志。

桌面 Agent 自动启动使用当前用户 Run 项；开启后启动 watchdog 监护桌面进程，异常退出后自动重启，正常退出则停止。服务端租约负责识别失联执行，Agent 重启后不重放已 claim 任务。


## 执行状态最小集合（2026-11-04）

TaskExecution.status 包含 `PENDING_ASSIGNMENT`、`QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELLED`。无 Agent 的 SVC 新执行先进入待分配；Scheduler 选定空闲在线 Agent 后转 `QUEUED`。claim 成功即转 `RUNNING` 并写 `started_at`；本机输入、制品及 venv 准备阶段也属于运行阶段。Agent 进程启动后的状态上报是幂等确认。claim 后准备失败或已领取租约/心跳过期转为 `FAILED`，不回队列、不自动重放。取消通过 `cancel_requested_at` 表达，Agent 停止执行后确认为 `CANCELLED`。版本不可用通过错误响应表示，不是执行状态。
当前数据库/API/Agent/Web 执行状态为 `PENDING_ASSIGNMENT`、`QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELLED`。Migration 012 增加待分配状态并允许任务计划 agent_id 为空；Migration 011 归并历史状态。


## MVP 调度选主修正（2026-12-07）

调度 owner_id 按主机、PID 和随机实例标识隔离；抢锁更新仅影响一行时成功，首次建锁遇 MySQL 1062 时在外层事务回滚后返回未抢到，其他错误抛出。保持现有租期与触发语义；本次不包含 tick 超时续期或 fencing，单轮须在租期内结束。
## 机器人解绑、重绑和删除

重绑保留原机器的任务和店铺关联，由管理员检查并恢复领取。仅已解绑机器可删除，有效定时计划或未终结的已分配执行阻止删除。未启用的计划引用已删除机器人时禁止恢复。历史执行可继续查询。


## 快手员工短信登录（2026-12-16）

快手 0.2.9 固定店铺时隐藏 shopName、loginPhone、otpChannelId，普通策略改用手机号和可选短信通道 ID。

快手上架 0.2.11 起，固定店铺的 PASSWORD 配置将 11 位登录账号用作员工手机号。缓存失效后流程填好手机号，由操作者在可见的快手页面发送、输入验证码并登录，默认等待 300 秒。流程不填写密码、不读取验证码、不发起 OTP 会话。SMS 配置仍通过 SDK 自动收码。

## 店铺任务领取异常隔离

店铺任务领取前校验失败只影响该执行。绑定迁移或目录服务异常时保留排队，后续轮询重试。

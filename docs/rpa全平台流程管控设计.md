# RPA 全平台技术评审

## 1. 系统定位

平台用于管理和执行 Python RPA 流程。用户在 Web 端发布流程版本、生产任务计划，Windows Agent 在用户桌面会话中领取并执行任务，Android App 负责短信验证码上报，流程通过 `rpa_sdk` 直接访问服务端获取验证码。

```text
React Web       配置流程、版本、计划和任务
RPA Server      保存配置、调度任务、记录执行和日志
Tauri Agent     准备环境、启动流程、监管进程
Python 流程     在独立 venv 中执行浏览器和业务动作
Android App     采集并上报短信验证码
rpa_sdk         提供日志、进度、附件和 OTP 运行时接口
```

## 2. 业务边界

### 2.1 平台负责

- 流程、流程版本和制品发布。
- 立即/定时任务计划。
- 指定/自动选择在线 Agent。
- 任务租约、串并行调度、取消、重试和执行记录。
- 浏览器能力、输入参数、日志、截图和运行附件。
- Android OTP 设备、队列和验证码审计。
- 用户、角色、租户和操作审计。

### 2.2 平台不负责

- 流程业务代码本身。
- 业务网站的账号体系和页面变化。
- 服务端直接控制 Windows 桌面。
- 由 Web 端代替 Agent 执行 Python 进程。
- Windows Agent 代理验证码请求。

## 3. 核心设计结论

### 3.1 流程和版本

```text
流程
  └── 流程版本（不可变制品、lock、入口、参数 Schema）
        └── 任务计划
              └── 任务执行
```

任务计划的版本策略有两种：

| 策略 | 计划保存 | 触发时处理 |
|---|---|---|
| `FIXED` | 指定 `version_id` | 始终使用该版本；版本停用后不自动切换 |
| `LATEST_PUBLISHED` | 只保存 `process_id` | 每次触发读取最新已发布版本，并固化到本次执行 |

历史任务保存实际版本、制品 SHA-256 和参数 Schema 版本，不受后续发布影响。

### 3.2 Agent 和流程的关系

- Agent 使用 Tauri 2 + Rust + React/TypeScript，发布为签名 EXE/MSI。
- 业务流程不使用 PyInstaller，Agent 通过 `uv` 为每个流程版本准备独立 Python `venv`。
- Agent 的能力只用于任务调度和执行准入。
- 验证码由流程内的 `rpa_sdk` 直接访问服务端处理，Agent 不参与。

### 3.3 串行和并行

| 模式 | 适用流程 | 同一 Agent 行为 |
|---|---|---|
| `SERIAL` | 键盘、鼠标、前台窗口、共享 profile | Agent 空闲时启动，运行期间独占 |
| `PARALLEL` | 无桌面交互、独立 profile、可并发流程 | 资源允许时可同时运行 |

Agent 队列按优先级和入队时间排序。串行任务排在队首等待时，后到的并行任务不能插队。

## 4. 总体架构

```mermaid
flowchart TB
    Web[React Web] --> API[RPA Server API]
    Android[Android OTP App] --> API
    Agent[Tauri Windows Agent] --> API
    Agent --> Script[Python Flow Process]
    Script --> SDK[rpa_sdk]
    SDK --> API
    API --> DB[(MySQL 8.0)]
    API --> Redis[(Redis)]
    API --> COS[(Tencent COS)]
    API --> Realtime[WebSocket/SSE]
    Web --> Realtime
```

## 5. C4 设计

### 5.1 Context

```mermaid
flowchart LR
    Operator[运营/管理员] --> Web[React Web Console]
    Developer[流程开发者] --> Web
    AndroidAdmin[Android 管理员] --> App[Android OTP App]
    Web --> Platform[RPA Platform Server]
    App --> Platform
    Agent[Windows Agent] --> Platform
    Flow[Python 流程] --> Platform
    Platform --> COS[Tencent COS]
    Platform --> DB[MySQL 8.0]
```

### 5.2 Container

| 容器 | 主要职责 | 技术 |
|---|---|---|
| React Web | 流程、版本、计划、任务、Agent、OTP 管理 | React、TypeScript、Vite、Ant Design |
| API Server | 认证、配置、任务命令、授权和查询 | FastAPI、SQLAlchemy |
| Scheduler | Cron、版本解析、参数校验、Agent 路由 | Python Worker |
| Worker | 租约回收、日志归档、通知、清理 | Celery/Dramatiq、Redis |
| Tauri Agent | 领取任务、准备环境、启动和监管进程 | Tauri 2、Rust、React |
| Android OTP | 采集短信、规则解析、outbox、上报 | Kotlin、Compose、WorkManager |
| `rpa_sdk` | 脚本运行时、日志、进度、OTP、附件 | Python |
| MySQL | 配置、任务、执行、日志、OTP 状态 | MySQL 8.0 / MariaDB 10.2 开发兼容 |
| COS | 流程 ZIP、截图、附件、日志归档 | 腾讯云 COS |

## 6. 服务端模块

```text
server/app/modules/
  identity/          # 租户、用户、角色、Token
  process_catalog/   # 流程、版本、发布、制品
  task_planning/     # 任务计划、立即/定时、版本策略
  scheduling/        # 版本解析、参数校验、Agent 路由
  execution/         # lease、状态、取消、重试、结果
  agent_registry/    # 注册、心跳、浏览器和资源能力
  logs/              # 批量日志、SSE、附件、归档
  otp/               # 队列、消息、wait、consume
  audit/             # 操作和安全审计
```

### 6.1 流程发布

```mermaid
flowchart TD
    A[创建流程版本草稿] --> B[获取 COS 上传授权]
    B --> C[上传 ZIP]
    C --> D[提交 manifest、大小、SHA256]
    D --> E{校验}
    E -->|失败| F[REJECTED]
    E -->|成功| G[运行 smoke test]
    G -->|失败| F
    G -->|成功| H[REVIEWING]
    H --> I[审批发布]
    I --> J[PUBLISHED]
```

发布校验：manifest、入口、lock 文件、Schema、压缩包路径、符号链接、大小、哈希和流程执行模式。已发布版本不可覆盖，只能新建版本。

### 6.2 任务计划生成执行

```mermaid
flowchart TD
    A[计划触发] --> B{启用且在有效期}
    B -->|否| Z[结束]
    B -->|是| C{版本策略}
    C -->|FIXED| D[读取固定版本]
    C -->|LATEST| E[读取最新 published_sequence]
    D --> F[按版本 Schema 校验参数]
    E --> F
    F -->|失败| G[CONFIGURATION_ERROR]
    F -->|成功| H[固化版本、参数、浏览器]
    H --> I[创建 QUEUED 执行]
    I --> J[通知候选 Agent]
```

定时任务唯一键：`plan_id + scheduled_fire_time`。多个 Scheduler 实例同时运行时，依赖数据库唯一约束防止重复生成。

### 6.3 Agent 路由

指定 Agent：只投递给指定设备，设备离线时继续排队。

自动选择：先过滤租户、授权、在线状态、心跳、用户会话、系统、浏览器、标签、Agent 版本和资源，再按预计等待时间、CPU、内存和环境缓存命中情况评分。

服务端只产生候选分配，最终串并行准入由 Agent 本地完成。

## 7. 任务执行设计

### 7.1 状态机

```mermaid
stateDiagram-v2
    [*] --> QUEUED
    QUEUED --> LEASED
    LEASED --> WAITING_LOCAL_CAPACITY
    LEASED --> PREPARING
    WAITING_LOCAL_CAPACITY --> PREPARING
    PREPARING --> RUNNING
    RUNNING --> SUCCEEDED
    RUNNING --> FAILED
    RUNNING --> CANCELLING
    CANCELLING --> CANCELLED
    PREPARING --> LOST
    RUNNING --> LOST
    [*] --> CONFIGURATION_ERROR
    [*] --> VERSION_UNAVAILABLE
```

lease 包含 `lease_token`、`lease_generation` 和 `lease_until`。心跳、日志、状态和完成请求都需要携带并校验，旧 Agent 不能覆盖新执行者的结果。

### 7.2 执行时序

```mermaid
sequenceDiagram
    participant W as React Web
    participant S as Server
    participant A as Tauri Agent
    participant C as COS
    participant P as Python 流程
    participant SDK as rpa_sdk
    W->>S: 保存计划/触发任务
    S->>S: 解析版本、校验参数、创建执行
    A->>S: claim
    S-->>A: lease、制品授权、执行 Token
    A->>C: 下载并校验流程 ZIP
    A->>A: 准备独立 venv
    A->>P: 启动入口脚本
    P->>A: 日志/进度/附件
    P->>SDK: otp.wait()
    SDK->>S: 直接等待和消费验证码
    P-->>A: 结果文件和退出码
    A->>S: complete
    S-->>W: 推送状态和日志
```

## 8. React Web 设计

### 8.1 页面

```text
/dashboard
/processes
/task-plans
/executions
/agents
/otp/queues
/otp/devices
/audit
/settings/users
/settings/roles
```

`/otp/queues` 是 OTP 队列管理页。列表展示队列名称、待消费数量、已消费数量、消费顺序、备注、失效时间和状态；支持新增、编辑、删除、搜索和状态筛选。队列详情展示基本配置及分页消息列表，消息字段包含消息 ID、状态、入队时间、失效时间、消费时间、消费者、发送方和消息内容。

新增或编辑队列可配置 `FIFO`（先进先出）或 `LIFO`（后进先出）、备注和可选失效时间。未配置失效时间的队列长期有效；到达失效时间后服务端在入队、Session 创建、消费和查询时自动判定为 `EXPIRED`，禁止新增和消费消息。消息仍按自身 TTL 独立过期。

### 8.2 流程管理

流程列表展示名称/编码、状态、最新版本、执行模式、负责人和更新时间。

流程详情包含：基本信息、版本、关联计划、运行统计和审计。版本详情展示参数 Schema、lock、浏览器、执行模式、制品哈希、smoke test 和最新版本计划影响预检。

### 8.3 生产任务计划

使用四步表单：

```text
选择流程和版本策略
  -> 配置参数和浏览器
  -> 选择 Agent
  -> 配置触发和确认
```

默认版本策略是 `LATEST_PUBLISHED`，同时允许选择 `FIXED`。立即执行保存后生成一次任务，定时执行配置 Cron、时区、有效期和失火策略。

Agent 选择支持指定一个设备，或按标签、浏览器和系统自动选择。

### 8.4 任务列表和详情

任务列表字段：任务 ID、流程、实际版本、来源计划、Agent、模式、状态、计划时间、开始/结束时间、耗时。

任务详情分三块：

1. 流程信息：流程、实际版本、制品哈希、Schema 版本。
2. 执行信息：计划、参数快照、浏览器、Agent、租约、退出码和结果。
3. 执行情况：状态时间线、当前步骤、实时日志、截图、附件和错误摘要。

日志使用 SSE，支持按级别、步骤、关键词过滤，断线后从最后 seq 补拉。取消任务先进入 `CANCELLING`，超过宽限时间后才允许强制结束。

### 8.5 Agent 页面

展示在线状态、Agent 版本、用户会话、浏览器、标签、运行数、排队数、资源和最后心跳。操作包括暂停领取、修改标签、撤销绑定、清理空闲缓存和更新。不提供任意命令执行。

## 9. Tauri Agent 设计

### 9.1 目录

```text
desktop-agent/
  src/                         # React UI
  src-tauri/src/
    api_client/                # HTTPS、claim、heartbeat、renew
    supervisor/                # 任务 actor、状态和 Job Object
    concurrency_gate/          # 串并行准入
    environment/               # uv、Python、venv、COS
    browser/                   # 浏览器和 driver
    log_spool/                 # stdout、SDK IPC、补报
    updater/                   # 签名更新
```

### 9.2 本地运行目录

```text
%ProgramData%\RpaAgent\
  runtimes\python-3.12.4\
  artifacts\<sha256>\package.zip
  envs\<sha256>\.venv\
  work\<execution-id>\
  spool\
```

流程版本 SHA-256、Python、架构和 uv 版本共同决定 venv 缓存。安装使用临时目录和文件锁，smoke test 通过后原子移动。

### 9.3 进程监管

使用 Windows Job Object 管理 Python、driver 和 Chrome/Edge 子进程。取消先优雅等待，再结束整个 Job。stdout/stderr 写入本地 NDJSON spool，联网后按 seq 补报。

Agent 本机通道只提供日志、进度和附件能力，不提供 OTP 方法。UI 关闭默认隐藏到托盘，Rust 后端继续监管任务。

## 10. Python 流程和 `rpa_sdk`

### 10.1 流程包

```text
process-package.zip
  rpa.yaml
  requirements.lock
  src/main.py
  schemas/result.json
  tests/smoke_test.py
```

### 10.2 运行变量

```text
RPA_EXECUTION_ID
RPA_INPUT_FILE
RPA_OUTPUT_FILE
RPA_SERVER_URL
RPA_EXECUTION_TOKEN
RPA_AGENT_ENDPOINT
RPA_BROWSER_SPEC_FILE
```

### 10.3 SDK 接口

```python
from rpa_sdk import context, log, progress, artifact, otp

log.info("login.started", "开始登录", step="login")
session = otp.open_session(
    channel=context.inputs["otpChannel"],
    timeout_seconds=120,
)
page.click_send_code()
code = session.wait_code()
progress.update(40, step="login")
artifact.upload("screen.png", type="screenshot")
context.complete({"processed": 18})
```

SDK 直接 HTTPS 访问服务端 OTP 接口。日志、进度和附件可以通过 Agent 本机通道上报。SDK 内部处理 Token、轮询、退避、原子消费、超时和脱敏。

短信验证码固定使用 Session 方式。流程必须在点击“发送验证码”前先申请通道：

```python
session = otp.open_session(
    channel=context.inputs["otpChannel"],
    timeout_seconds=120,
)
page.click_send_code()
code = session.wait_code()
```

`otp.open_session()` 先申请该通道的唯一活动 Session；`session.wait_code()` 只匹配当前 Session 创建之后、发送方和关键字规则均符合的下一条有效短信。OTP 接口由流程直接访问服务端，不经过 Windows Agent。

## 11. Android OTP App

Android App 负责设备绑定、队列选择、短信/通知采集、规则解析、加密 outbox 和 WorkManager 上报。

```mermaid
sequenceDiagram
    participant SMS as 短信/通知
    participant App as Android App
    participant DB as Room Outbox
    participant S as Server OTP
    participant SDK as rpa_sdk
    participant Browser as 业务页面
    SDK->>S: open_session(channel)
    S-->>SDK: Session 创建成功
    SDK->>Browser: 点击发送验证码
    Browser-->>SMS: 业务系统发送短信
    SMS->>App: 新消息
    App->>App: 按发送方、关键字和规则提取验证码
    App->>DB: 加密写入
    App->>S: 幂等上报
    SDK->>S: wait_code 长轮询
    S-->>SDK: 匹配并原子消费
```

App 只有队列写权限，SDK 只有当前执行授权队列的读取消费权限，Agent 没有 OTP scope。

App 的通道设置需要填写手机号。手机号是实际短信线路的标识，服务端加密保存，Web 和 App 只显示掩码；用户不需要填写 `channel_id`，它由服务端生成。

通道设置字段：

| 字段 | 说明 |
|---|---|
| 手机号 | 必填，用于标识实际短信线路 |
| 队列 | 选择服务端授权队列 |
| 发送方 | 例如“拼多多” |
| 关键字 | 例如“验证码”“拼多多管理后台” |
| 验证码正则 | 例如 6 位数字 |
| 匹配模式 | 固定为 `CHANNEL_SERIAL` |

### 11.2 OTP 通道的实现

这里的通道不是 Redis queue，而是一个逻辑资源：

```text
OTP Channel = phone_number + 发送方/关键字/验证码规则 + CHANNEL_SERIAL
```

`channel_id` 是服务端生成的内部 ID，指向一个具体手机号和通道规则。它用于 Session 锁、消息匹配和审计，不需要用户填写，也不等同于手机号本身。

消息和 Session 状态以 MySQL 为准。Redis 只用于：

```text
otp:channel:{channel_id}:lock      # CHANNEL_SERIAL 短租约，SET NX PX
otp:wait:{wait_id}:notify          # Pub/Sub/Stream 唤醒 rpa_sdk
otp:session:{session_id}:expires   # Sorted Set 过期扫描
```

Session 创建仍需通过 MySQL 事务写入 `otp_active_session` 锁表确认，Redis 重启或锁过期不能直接放行第二个 Session。SDK 收不到 Redis 通知时继续调用 wait API 轮询。

### 11.1 同一流程多开和短信串码

同一个流程同时启动，不代表验证码可以按“最新一条”分配。关键字只能识别业务通道，例如发送方“拼多多”且正文包含“验证码”“拼多多管理后台”；它不能区分同一手机号上的两个登录窗口。

短信规则示例：

```yaml
channelId: pdd-admin-phone-01
phoneNumber: "+8613800138000"
senderPattern: "拼多多"
keywordPatterns: ["验证码", "拼多多管理后台"]
codeRegex: "(?<!\\d)\\d{6}(?!\\d)"
matchMode: CHANNEL_SERIAL
ttlSeconds: 600
```

同一流程多开时采用以下规则：

1. 流程在点击“发送验证码”前调用 `rpa_sdk.otp.open_session()`。
2. 同一手机号/短信线路一次只允许一个有效 Session。
3. 后启动的执行进入 `CHANNEL_BUSY`，前一个 Session 消费、超时或取消后再继续。
4. 需要并发时，为不同执行配置不同手机号或短信线路。

因此，桌面流程即使设置为 `PARALLEL`，共享手机号的 OTP 通道仍然必须串行。Agent 的并发闸门不能替代 OTP 通道锁。

## 12. API 设计

### 12.1 流程、计划、执行

```text
GET/POST /api/v1/processes
POST /api/v1/processes/{id}/versions
POST /api/v1/process-versions/{id}/upload-authorize
POST /api/v1/process-versions/{id}/publish
GET/POST /api/v1/task-plans
POST /api/v1/task-plans/{id}/trigger
GET /api/v1/executions
GET /api/v1/executions/{id}
POST /api/v1/executions/{id}/cancel
POST /api/v1/executions/{id}/retry
```

### 12.2 Agent

```text
POST /api/v1/agents/bind/complete
POST /api/v1/agents/{id}/heartbeat
POST /api/v1/executions/claim
POST /api/v1/executions/{id}/lease/renew
POST /api/v1/executions/{id}/logs:batch
POST /api/v1/executions/{id}/complete
```

### 12.3 OTP

```text
POST /api/v1/otp/devices/{id}/messages
POST /api/v1/otp/sessions
POST /api/v1/otp/waits
GET  /api/v1/otp/waits/{id}?timeout=30
POST /api/v1/otp/messages/{id}/consume
```

通用请求包含 `Authorization`、`X-Request-Id` 和 `X-Trace-Id`。日志唯一键为 `execution + attempt + seq`；Cron 唯一键为 `plan + scheduled_fire_time`；App 上报使用 `idempotency_key`。

错误码：`VALIDATION_ERROR`、`TOKEN_EXPIRED`、`FORBIDDEN`、`IDEMPOTENCY_CONFLICT`、`LEASE_FENCED`、`CONFIGURATION_ERROR`、`VERSION_UNAVAILABLE`、`OTP_ALREADY_CONSUMED`、`OTP_CHANNEL_BUSY`、`RATE_LIMITED`。

## 13. 数据库设计

### 13.1 核心表

```text
tenant / app_user / role / user_role
process / process_version
agent_device
task_plan / task_execution
execution_log / execution_event / execution_artifact
otp_queue / otp_channel / otp_message / otp_wait / otp_session
audit_event
```

### 13.2 关键字段

```text
task_plan:
  process_id, version_policy, fixed_version_id, trigger_type,
  cron_expression, timezone, agent_mode, specified_agent_id,
  agent_selector, parameters_encrypted, browser_spec, retry_policy

task_execution:
  plan_id, request_id, resolved_version_id, resolved_version,
  artifact_sha256, parameter_schema_version, agent_id, status,
  lease_token_hash, lease_generation, lease_until, result, error_code

agent_device:
  fingerprint, agent_version, status, interactive_session,
  capabilities, labels, resource_snapshot, last_seen_at
```

### 13.3 约束和索引

- `task_plan` 的版本策略和 `fixed_version_id` 互相校验。
- `tenant_id + request_id` 唯一。
- `plan_id + scheduled_fire_time` 唯一。
- `execution_id + attempt + seq` 唯一。
- 队列、状态、优先级和创建时间建立任务领取索引。
- OTP 匹配索引包含 `channel_id + status + received_at`；并对 `channel_id` 建有效 Session 唯一约束。
- 所有业务查询带租户条件。

```sql
create unique index ux_otp_channel_active_session
  on otp_session(channel_id)
  where status in ('WAITING', 'RESERVED');
```

任务元数据建议保存 365 天，普通日志 90 天，COS 归档 365 天，截图 30 天，OTP 消息 7 天，审计 730 天。

## 14. COS 对象设计

```text
cos://rpa-prod/
  artifacts/{tenant}/{process}/{version}/{sha256}.zip
  executions/{tenant}/{execution}/{type}/{file}
  logs/{tenant}/{yyyy}/{mm}/{execution}.ndjson.gz
```

服务端向 Web、Agent 和流程签发短期上传/下载 URL。Bucket 不公开，长期密钥不下发客户端。

## 15. 安全设计

- Web 用户使用短期 access token 和 refresh token 轮换。
- Agent、Android 设备凭证可撤销。
- 流程包、更新包和 driver 校验签名和 SHA-256。
- Tauri capability 最小化，禁止任意 shell。
- 流程 Token 限制到执行 ID、日志/进度/附件和授权 OTP 队列。
- 密码、Cookie、Token、验证码和手机号加密或脱敏。
- 发布、计划、取消、重试、设备绑定、OTP 消费和撤销写审计。

## 16. 监控和运维

核心指标：

```text
execution_queue_wait_seconds
execution_duration_seconds
agent_online
agent_heartbeat_lag_seconds
environment_prepare_seconds
log_upload_lag_seconds
otp_delivery_seconds
otp_match_rate
otp_expired_total
```

后台任务：Cron 扫描、lease 回收、Agent 离线检测、日志归档、OTP 过期、数据清理和通知。

生产部署至少包含两个 API 实例、两个 Worker 实例、MySQL 全量备份/binlog、Redis 和私有 COS。Redis 只做通知和队列，不作为任务或 OTP 状态事实源。

## 17. 测试和验收

### 17.1 单元测试

- 版本策略解析、Cron 时区、Schema 校验。
- Agent 串并行闸门、lease fencing、日志序号。
- OTP 匹配、超时、幂等和消费事务。
- SDK 脱敏和异常分类。

### 17.2 集成测试

- MySQL、Redis 和 COS mock。
- 多 Scheduler 不重复生成任务。
- Agent claim/renew/log/complete。
- SDK 直接调用 OTP，不经过 Agent。

### 17.3 端到端场景

1. 发布流程 -> 创建立即计划 -> 指定 Agent -> 独立 venv 执行 -> 查看日志结果。
2. 最新版本定时计划 -> 发布新版本 -> 新执行固化新版本。
3. 新版参数不兼容 -> 任务进入 `CONFIGURATION_ERROR`。
4. Agent 离线、恢复、取消、lease 过期和断网补报。
5. 串行任务等待时并行任务不插队。
6. Android 上报 -> 两个流程竞争同一通道时，只有先获得 Session 的流程可以消费验证码，第二个流程进入 `CHANNEL_BUSY`。

### 17.4 目标指标

| 指标 | MVP | 生产 |
|---|---:|---:|
| API 可用性 | 99.5% | 99.9% |
| 任务领取延迟 P95 | < 5 秒 | < 2 秒 |
| 日志可见延迟 P95 | < 5 秒 | < 2 秒 |
| OTP 串码 | 0 | 0 |
| 状态写入幂等 | 100% | 100% |

## 18. 实施顺序

```text
1. API 契约、身份和数据库迁移
2. 流程/版本发布和 COS 制品链路
3. 任务计划、调度、lease 和执行记录
4. Tauri Agent：venv、浏览器、串并行和进程监管
5. React Web：流程、计划、任务、日志、Agent 页面
6. Android OTP、服务端 OTP 和 rpa_sdk
7. 断网恢复、监控、灰度、备份和压力测试
```

## 19. 评审需要确认的事项

- Windows 最低版本和 Agent 自动启动方式。
- Chrome/Edge 使用系统版本还是平台托管版本。
- Android 的短信/通知采集渠道。
- 腾讯云 COS 区域、Bucket、STS 和 KMS 方案。
- 单租户还是多租户，日志和 OTP 保留周期。
- 流程是否具备业务幂等键，哪些错误允许自动重试。
- 首期流程数量、Agent 数量和并发任务量。

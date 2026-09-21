# RPA 平台总体架构设计

> 本文是架构总纲。更详细的平台功能、界面、交互、C4、接口、数据库、部署与测试设计已拆分到 [RPA Platform Design Documents](rpa-platform/README.md)。进入开发评审时应以分册中的跨端契约和接口文档为准。

## 1. 建设目标

把当前分散运行的 Python RPA 脚本整合为一个统一平台，平台由以下组件组成：

1. **服务端（RPA Server）**：用户、流程、流程版本、任务计划、任务执行、Agent、日志、验证码队列和制品管理。
2. **Web 管理端（RPA Console）**：使用 React 管理流程及版本、生产任务计划、选择浏览器和 Agent、查看任务执行及实时日志。
3. **Windows 桌面执行端（RPA Agent.exe）**：用户登录、设备注册、拉取任务、准备独立环境、启动浏览器和脚本、采集日志及上报结果。
4. **Android 验证码端（OTP Agent）**：配置服务地址和验证码队列，采集短信验证码并上报，展示上报状态。
5. **Python SDK（rpa_sdk）**：统一参数读取、结构化日志、验证码等待/匹配/消费、进度和制品上传接口；验证码核心流程由 SDK 直接访问服务端，不经过 Windows Agent。

首期建议采用**模块化单体服务端 + 独立 Worker**，不要一开始拆成大量微服务。任务量和团队规模达到瓶颈后，再把调度、日志和制品模块独立部署。

## 2. 总体架构

```mermaid
flowchart TB
    WEB["Web 管理端<br/>React + TypeScript"]
    ANDROID["Android OTP Agent<br/>Kotlin"]
    AGENT["Windows RPA Agent.exe<br/>托盘 UI + 执行 Supervisor"]
    SCRIPT["Python RPA 进程<br/>每个流程版本独立 venv"]

    subgraph SERVER["RPA Server 控制面"]
        API["REST API / WebSocket"]
        AUTH["认证与 RBAC"]
        REG["流程与版本管理"]
        SCHED["任务计划与调度"]
        DEVICE["设备与 Agent 管理"]
        LOG["日志与运行记录"]
        OTP["验证码队列服务"]
        WORKER["异步 Worker"]
    end

    DB[(MySQL 8.0)]
    REDIS[(Redis)]
    OBJ[(腾讯云 COS)]

    WEB <-->|HTTPS / WSS| API
    ANDROID -->|HTTPS 上报验证码| API
    AGENT <-->|HTTPS 长轮询 / WSS 通知| API
    AGENT --> SCRIPT
    SCRIPT -->|本机 IPC| AGENT
    SCRIPT -->|rpa_sdk 直接调用 OTP API| API
    API --> AUTH
    API --> REG
    API --> SCHED
    API --> DEVICE
    API --> LOG
    API --> OTP
    SCHED --> WORKER
    API --> DB
    WORKER --> DB
    API --> REDIS
    WORKER --> REDIS
    REG --> OBJ
    LOG --> OBJ
    AGENT <-->|下载脚本、上传截图和附件| OBJ
```

### 2.1 控制面与执行面

- **控制面**保存期望状态：运行哪个流程版本、输入参数、浏览器、Agent 选择策略、触发方式、超时和重试策略。
- **执行面**保存实际状态：环境安装进度、进程 PID、当前步骤、心跳、日志、截图、退出码和结果。
- 服务端不直接远程启动 Windows 进程。Agent 收到通知后主动调用拉取接口并领取任务，便于穿透 NAT、防火墙和企业网络。
- Agent 只能领取与自身租户、设备标签、操作系统、浏览器能力匹配的任务。
- Windows Agent 的能力与状态只参与任务调度、执行准入和进程监管；Agent 不参与短信验证码的上报、等待、匹配或消费。

## 3. 推荐技术栈

| 部分 | 首期推荐 | 说明 |
|---|---|---|
| 服务端 | FastAPI + SQLAlchemy 2 + Alembic | 与现有 Python 团队和脚本体系一致，OpenAPI 可自动生成客户端 |
| 异步任务 | Celery/Dramatiq + Redis | 处理调度、超时、日志归档、通知；RPA 本身不在服务端 Worker 执行 |
| 主数据库 | MySQL 8.0 | InnoDB 事务、JSON、索引和审计能力适合任务系统；开发库兼容 MariaDB 10.2 |
| 对象存储 | 腾讯云 COS + COS SDK/STS | 保存流程脚本包、lock 文件、截图、运行附件和归档日志 |
| Web | React + TypeScript + Vite + Ant Design | 适合流程、计划、任务表格、动态参数表单和日志界面 |
| 桌面 Agent | Tauri 2 + Rust + React/TypeScript | 构建 Windows EXE/MSI；Rust Supervisor 管理 Python 子进程，Agent 本身不依赖 Python/PyInstaller |
| 环境管理 | uv | 快速安装 Python、创建 venv、按 lock 文件还原依赖 |
| Android | Kotlin + Jetpack Compose + WorkManager | 后台重试、网络约束和本地队列清晰 |
| 可观测性 | OpenTelemetry + Prometheus + Grafana | 平台指标/链路；RPA 业务日志仍进入运行日志模块 |

> Windows Service 运行在 Session 0，不能可靠操作用户桌面。因此需要浏览器和 `pyautogui` 的流程必须由已登录用户会话中的 Agent 执行。首期把 Tauri Agent 发布为签名 EXE/MSI 并随用户登录启动；Tauri 窗口关闭后缩到托盘，Rust 后端继续监管任务。

## 4. 服务端模块设计

建议代码边界如下，首期部署为一个 API 进程和一个异步 Worker：

```text
server/
  modules/
    identity/       # 用户、组织、角色、Token、审计
    processes/      # 流程定义、版本、manifest、参数 Schema、串并行属性、发布审批
    artifacts/      # 制品上传、哈希校验、签名、下载授权
    devices/        # Agent 注册、能力、标签、在线状态、升级策略
    plans/          # 任务计划、立即/定时触发、Agent 选择、参数快照
    executions/     # 领取、租约、状态机、重试、取消、结果
    logs/           # 日志批量接收、检索、实时推送、归档
    otp/            # 验证码队列、上报、等待、消费和过期
    notifications/  # 失败告警、离线告警
  workers/
  api/
```

关键模块职责：

| 模块 | 职责 | 不负责 |
|---|---|---|
| 流程管理 | 流程元数据、版本、参数 Schema、串并行属性、制品校验、启停用 | 在服务端运行桌面脚本 |
| 任务计划 | 立即/定时配置、版本和参数快照、指定/自动 Agent 策略 | 直接启动 Windows 进程 |
| 调度中心 | 从计划生成任务执行、选择在线 Agent、优先级和并发准入 | 保证脚本业务幂等 |
| 执行中心 | 租约、心跳、状态转换、取消和重试 | 保存大体积制品 |
| 日志中心 | 接收有序日志、检索、实时订阅、归档 | 用普通日志字段存密码/验证码 |
| 验证码中心 | TTL、匹配、原子消费、队列访问控制 | 永久保存短信全文 |
| Agent 管理 | 设备注册、能力、在线状态和任务调度候选 | 验证码上报、等待、匹配和消费 |

## 5. 核心领域模型

### 5.1 主要实体

| 实体 | 关键字段 |
|---|---|
| `process` | `id`, `code`, `name`, `description`, `execution_mode`, `parallel_limit`, `enabled`, `owner_team_id` |
| `process_version` | `id`, `process_id`, `version`, `artifact_sha256`, `manifest`, `parameter_schema`, `status` |
| `agent_device` | `id`, `name`, `fingerprint`, `agent_version`, `status`, `labels`, `capabilities`, `last_seen_at` |
| `task_plan` | `id`, `process_id`, `version_policy`, `fixed_version_id`, `trigger_type`, `cron`, `timezone`, `agent_mode`, `agent_id`, `parameters`, `browser_spec`, `enabled` |
| `task_execution` | `id`, `plan_id`, `request_id`, `resolved_version_id`, `resolved_version`, `artifact_sha256`, `parameter_schema_version`, `agent_id`, `status`, `priority`, `attempt`, `lease_token`, `lease_until` |
| `execution_input` | `execution_id`, `parameters_encrypted`, `browser_spec`, `timeout_seconds` |
| `execution_log` | `execution_id`, `seq`, `timestamp`, `level`, `event`, `message`, `step`, `fields` |
| `execution_artifact` | `execution_id`, `type`, `object_key`, `sha256`, `size`, `created_at` |
| `otp_queue` | `id`, `code`, `name`, `tenant_id`, `retention_seconds`, `enabled` |
| `otp_message` | `id`, `queue_id`, `correlation_key`, `sender`, `code_ciphertext`, `received_at`, `expires_at`, `consumed_at` |
| `audit_event` | `actor`, `action`, `resource_type`, `resource_id`, `before`, `after`, `created_at` |

四层关系固定为：

```text
流程 1 --- N 流程版本
流程 1 --- N 任务计划 1 --- N 任务执行
流程版本 1 --- N 任务执行（触发时解析并固化）
```

- **流程**描述业务能力，并配置 `execution_mode=SERIAL|PARALLEL`。有键盘、鼠标、前台窗口焦点操作的流程必须为 `SERIAL`；无桌面交互的后台流程可为 `PARALLEL`。
- **流程版本**是不可变的已发布脚本制品和参数 Schema。生产任务计划时可选择 `FIXED`（指定版本）或 `LATEST_PUBLISHED`（默认最新版本）。
- **任务计划**保存触发方式、参数、浏览器以及 Agent 选择策略。`IMMEDIATE` 保存后立即生成一次任务执行；`CRON` 按表达式和时区持续生成任务执行。
- **任务执行**是一次实际运行记录。无论计划采用哪种版本策略，生成执行时都必须固化实际 `resolved_version_id`、版本号、制品 SHA-256 和参数 Schema 版本。任务列表查询该实体，并关联展示流程、实际版本、来源计划、Agent、执行状态、时间、结果和日志。

### 5.2 任务计划版本策略

| 策略 | 计划保存内容 | 每次触发行为 |
|---|---|---|
| `FIXED` | `process_id + fixed_version_id` | 始终使用指定的已发布版本；版本停用后停止生成执行并提示修改计划 |
| `LATEST_PUBLISHED` | `process_id`，`fixed_version_id` 为空 | 在触发事务中解析该流程当时最新的已发布且启用版本，并固化到任务执行 |

Web 端默认选择“最新版本”，同时允许切换为“指定版本”。“最新”按服务端发布序号 `published_sequence` 判断，不按字符串版本号或上传时间猜测。计划列表同时展示版本策略；任务列表始终展示实际执行版本。

采用 `LATEST_PUBLISHED` 时，新版本可能修改参数 Schema。调度器生成任务执行前必须使用解析出的新版 Schema 重新校验计划参数：

- 校验通过：生成任务执行并保存参数快照。
- 校验失败：生成状态为 `CONFIGURATION_ERROR` 的任务执行，不分配 Agent，并在计划和任务列表显示缺失/不兼容字段。
- 发布端应提供“受影响的最新版本计划”预检，列出新版发布后会校验失败的计划，但预检不能代替触发时校验。

### 5.3 运行状态机

```mermaid
stateDiagram-v2
    [*] --> QUEUED
    [*] --> CONFIGURATION_ERROR: 最新版本参数校验失败
    QUEUED --> LEASED: Agent 领取
    LEASED --> PREPARING: 校验制品/准备环境
    PREPARING --> RUNNING: 启动子进程
    RUNNING --> SUCCEEDED: exit_code = 0
    RUNNING --> FAILED: 异常或非零退出码
    QUEUED --> CANCELLED: 调度前取消
    LEASED --> CANCELLED: Agent 确认取消
    PREPARING --> CANCELLED: 终止准备
    RUNNING --> CANCELLING: 收到取消请求
    CANCELLING --> CANCELLED: 进程树已结束
    LEASED --> QUEUED: 租约过期且允许重试
    PREPARING --> LOST: 心跳超时
    RUNNING --> LOST: 心跳超时
    FAILED --> QUEUED: 符合重试策略
    SUCCEEDED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
    LOST --> [*]
    CONFIGURATION_ERROR --> [*]
```

必须使用**租约 + fencing token**：Agent 领取后获得不可猜测的 `lease_token` 和递增的 `lease_generation`。所有心跳、日志和结束请求都携带二者，服务端拒绝过期持有者，防止网络恢复后两个 Agent 同时提交同一任务结果。

## 6. 流程发布与独立运行环境

### 6.1 流程脚本包结构

每个发布版本是不可变 ZIP 制品：

```text
douyin-prescription-1.3.0.zip
  rpa.yaml
  requirements.lock
  src/
    main.py
  resources/
  tests/
    smoke_test.py
```

`rpa.yaml` 示例：

```yaml
schemaVersion: 1
code: douyin-prescription
version: 1.3.0
runtime:
  python: "3.12.4"
  entrypoint: "src/main.py"
  lockfile: "requirements.lock"
execution:
  timeoutSeconds: 3600
  gracefulShutdownSeconds: 15
  mode: serial
  parallelLimitPerAgent: 1
browsers:
  allowed: [chrome, edge]
  default: chrome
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
    otpQueue:
      type: string
      title: 验证码队列
    password:
      type: string
      format: password
      x-secret: true
outputs:
  resultSchema: "schemas/result.json"
```

### 6.2 发布流程

1. 发布工具运行单元测试和 smoke test。
2. 使用 `uv lock` 生成锁文件，构建 ZIP，计算 SHA-256。
3. 服务端校验 manifest、版本唯一性、压缩包路径和大小限制。
4. 制品上传对象存储并进入 `DRAFT`；审批或自动流水线通过后变为 `PUBLISHED`。
5. 已发布版本不可覆盖，只能发布新版本；停用不会删除历史运行所引用的版本。

### 6.3 Agent 环境目录

```text
%ProgramData%/RpaAgent/
  artifacts/<sha256>/package.zip
  packages/<sha256>/...
  runtimes/python-3.12.4/...
  envs/<sha256>/.venv/...
  work/<execution-id>/input.json
  work/<execution-id>/output.json
  work/<execution-id>/logs.ndjson
  work/<execution-id>/artifacts/...
```

环境以**流程版本制品 SHA-256** 为键。每个流程版本拥有独立 Python venv；不同流程或不同依赖锁文件绝不共用 venv。同一不可变版本的多次任务可复用自己的已校验 venv，避免重复安装。安装采用临时目录，成功后原子重命名；失败环境不进入缓存。

Agent 准备步骤：

1. 校验磁盘、用户会话、浏览器能力和 Agent 版本。
2. 服务端通过腾讯云 STS 下发短期 COS 下载凭证或预签名 URL；Agent 下载 ZIP 并校验 SHA-256 和平台签名。
3. 解压到临时目录并防止 Zip Slip。
4. 安装 manifest 指定的 Python，创建 venv。
5. 执行 `uv pip sync requirements.lock --python <venv-python>`。
6. 运行包内 smoke test，写入 `environment.ready`（包含 lock 哈希和解释器版本）。
7. 创建本次运行工作目录，以受控环境变量启动子进程。

业务脚本不使用 PyInstaller。桌面 Agent 使用 Tauri 构建为独立 EXE/MSI；Rust 后端安装/调用 `uv`，按流程版本创建独立 Python venv，并用该 venv 的 `python.exe` 启动脚本。这同时满足桌面端 EXE 交付和业务脚本快速发布、依赖隔离。

## 7. 浏览器和输入参数

### 7.1 Agent 能力上报

Agent 心跳应上报：

```json
{
  "os": "windows",
  "arch": "x64",
  "interactiveSession": true,
  "browsers": [
    {"type": "chrome", "version": "151.0.8123.20", "path": "C:/.../chrome.exe"},
    {"type": "edge", "version": "151.0.3100.12", "path": "C:/.../msedge.exe"}
  ],
  "labels": {"office": "gz", "group": "prescription"},
  "slots": {"total": 1, "available": 1}
}
```

任务中的浏览器配置包括 `type`、版本约束、用户数据策略、无头模式、窗口大小和下载目录。首期仅开放 Chrome/Edge，服务端只能选择 Agent 已上报的能力。驱动由 Agent 根据浏览器完整版本统一解析和缓存，脚本不再自行下载驱动。

浏览器 profile 策略：

- `ephemeral`：每次全新 profile，隔离最好。
- `named`：绑定 `device + script + profileName`，用于保留登录状态；同一 profile 强制互斥。
- Cookie、密码和 profile 不上传到普通日志或任务参数中。

### 7.2 参数表单

Web 端根据版本中的 JSON Schema 动态生成表单，服务端创建任务时再次校验。`x-secret: true` 字段单独加密保存，只在 Agent 领取任务时下发一次，UI 和日志中始终显示 `******`。

脚本不要依赖交互式 `input()` 或任意 `sys.argv` 拼接，统一读取：

- `RPA_EXECUTION_ID`：运行 ID。
- `RPA_INPUT_FILE`：只读 JSON 参数文件。
- `RPA_OUTPUT_FILE`：脚本原子写入最终结果。
- `RPA_AGENT_ENDPOINT`、`RPA_AGENT_TOKEN`：仅用于日志、进度、运行附件等本机 Agent IPC，不承载验证码能力。
- `RPA_SERVER_URL`、`RPA_EXECUTION_TOKEN`：`rpa_sdk` 直接访问本次任务获准使用的服务端接口，包括验证码等待和原子消费。执行 Token 短期有效并限制到 `execution_id + otp_queue_ids`。
- `RPA_BROWSER_SPEC_FILE`：解析后的浏览器配置。

## 8. 桌面 Agent 设计

```text
desktop-agent/
  src/                         # React/TypeScript：登录、设备、任务、托盘窗口
  src-tauri/src/
    api_client/                # Token 刷新、拉取、心跳、重试
    supervisor/                # 任务状态机、准入闸门、进程树、超时和取消
    environment/               # uv/Python/venv/制品缓存
    browser/                   # 浏览器发现、driver 匹配、profile 锁
    log_relay/                 # stdout/stderr、SDK 事件、本地 spool、批量上报
    ipc/                       # SDK 到 Agent 的日志/进度/附件接口，不含 OTP
    commands/                  # 向 React UI 暴露的最小 Tauri command 接口
  capabilities/               # Tauri 权限白名单
  tauri.conf.json              # 打包、签名和 updater 配置
```

React UI 只调用受限的 Tauri commands 展示状态和发出登录、取消等明确命令，不直接执行 shell 或 Python。Rust Supervisor 是任务状态和子进程生命周期的唯一所有者；UI 刷新、隐藏或重建不会终止任务。Agent 升级使用 Tauri updater，校验发布签名并在空闲时安装。

执行约束：

- Agent 内部维护一个原子调度闸门和等待队列，服务端只分配候选任务，最终能否启动由 Agent 按本机实时状态决定。
- `SERIAL` 任务只有在该 Agent 的运行集合为空时才能启动；运行期间独占该 Agent，其他串行或并行任务都进入等待队列。
- `PARALLEL` 任务在没有串行任务运行或排在其前面等待、且未超过 Agent 总资源槽和流程 `parallelLimitPerAgent` 时可立即启动，即使已有其他并行任务正在执行。
- 队列按“优先级降序、入队时间升序”选择；一旦串行任务成为队首，后到的并行任务不得插队，防止串行任务饥饿。
- 串并行属性由已发布流程版本快照携带，Agent 不相信任务请求中临时覆盖的值；键盘、鼠标、前台窗口操作流程必须发布为 `SERIAL`。
- 用 Windows Job Object 管理整个子进程树，取消和超时时确保浏览器及驱动一起退出。
- 每个运行都有独立工作目录、环境变量、日志序号和资源限制。
- Agent 断网时继续当前任务并本地落盘，恢复后按序补报；租约临近过期时无法续租则根据任务策略暂停或结束，不能静默创建第二次业务操作。
- Agent 不接受服务端下发任意 PowerShell。只执行已发布、哈希匹配且允许该设备运行的脚本版本。
- Agent 启动脚本时只负责注入短期 `RPA_EXECUTION_TOKEN`，不解析、不记录该 Token，也不代理任何 OTP 请求。脚本退出后 Agent 删除承载 Token 的临时环境/文件。

## 9. 任务分发协议

采用“WebSocket 只做唤醒，HTTPS 拉取和确认做事实来源”的方式。WebSocket 断开不影响正确性，Agent 仍按间隔长轮询。

### 9.1 Agent 选择

任务计划生产时必须选择一种 Agent 策略：

- `SPECIFIED`：指定一个 Agent。每次生成的任务只发送到该 Agent；Agent 离线时任务保持 `QUEUED`，不会自动漂移到其他机器，除非操作员修改计划或重派任务。
- `AUTO`：服务端从在线 Agent 中选择。候选 Agent 必须满足操作系统、浏览器版本、标签、交互会话、流程授权和资源能力；优先选择预计等待时间最短者，而不只是当前运行数最少者。

自动选择需要把 Agent 上报的 `runningSerial`、`runningParallel`、`queuedSerial`、CPU、内存和可用 slot 纳入评分。服务端分配后仍需 Agent 原子准入；状态可能在网络往返中改变，Agent 可返回 `WAITING_LOCAL_CAPACITY` 而不是错误地并发启动。

### 9.2 主要接口

主要接口：

```text
POST /api/v1/auth/agent/login
POST /api/v1/agents/register
POST /api/v1/agents/{id}/heartbeat
POST /api/v1/task-plans                    # 立即执行或定时配置
POST /api/v1/task-plans/{id}/trigger       # 手工触发已有计划
POST /api/v1/executions/claim              # 能力匹配 + 原子领取
POST /api/v1/executions/{id}/lease/renew
POST /api/v1/executions/{id}/status
POST /api/v1/executions/{id}/logs:batch
POST /api/v1/executions/{id}/artifacts
POST /api/v1/executions/{id}/complete
POST /api/v1/executions/{id}/cancel-ack
GET  /api/v1/agent/events                  # WebSocket 通知
```

领取请求必须带设备能力、运行/等待队列摘要和空闲 slot，响应包含：

```json
{
  "executionId": "01K...",
  "leaseToken": "opaque-token",
  "leaseGeneration": 3,
  "leaseUntil": "2026-08-13T10:30:00Z",
  "process": {
    "code": "douyin-prescription",
    "version": "1.3.0",
    "executionMode": "SERIAL",
    "parallelLimitPerAgent": 1,
    "artifactUrl": "https://object-store/signed-url",
    "sha256": "..."
  },
  "browser": {"type": "chrome", "version": ">=151,<152", "profile": "shop-a"},
  "parameters": {"serviceUrl": "https://...", "shopName": "A 店", "otpQueue": "shop-a"},
  "timeoutSeconds": 3600
}
```

生产立即执行计划和手工触发使用客户端生成的 `request_id` 做幂等键；定时计划使用 `(plan_id, scheduled_fire_time)` 防止重复生成。日志使用 `(execution_id, attempt, seq)` 唯一键；完成请求也必须幂等，重复提交返回首次确认结果。

## 10. 日志与运行记录模块

### 10.1 日志事件格式

所有 RPA 日志最终标准化为 NDJSON：

```json
{"seq":42,"timestamp":"2026-08-13T10:12:30.123Z","level":"INFO","event":"order.opened","message":"打开待审核订单","step":"review","fields":{"orderId":"masked-123"}}
```

固定字段：`execution_id`、`attempt`、`seq`、`timestamp`、`level`、`event`、`message`、`step`、`fields`。服务端接收时间另存为 `ingested_at`，不能用它替代事件时间。

日志采集有两条路径：

1. 新脚本通过 `rpa_sdk` 输出结构化事件到本机 Agent IPC。
2. 现有脚本的 `print()` 由 Supervisor 捕获 stdout/stderr，包装为 `legacy.stdout` / `legacy.stderr` 事件，因此可以渐进迁移。

可靠性策略：

- Agent 先追加写入本地 `logs.ndjson`，再按条数或 1 秒批量上报。
- 每批携带首尾 `seq`；服务端幂等插入并返回最高连续 `ackedSeq`。
- 仅在收到确认且达到本地保留期后清理 spool。
- 实时查看通过服务端 WebSocket/SSE 推送；断线后 Web 端从最后 `seq` 补拉。
- INFO 以上短期保存在 MySQL；大规模后切换 ClickHouse/OpenSearch。完整 NDJSON 按运行归档到对象存储。
- 截图、HTML、下载文件作为 artifact 存对象存储，日志只记录引用和哈希。

### 10.2 Web 运行详情页

运行详情至少展示：

- 脚本/版本、触发人、设备、浏览器、开始/结束时间、耗时、尝试次数和退出码。
- `QUEUED -> PREPARING -> RUNNING -> ...` 时间线。
- 实时日志流，按级别、步骤、关键字过滤，可暂停自动滚动和下载完整日志。
- 截图和运行附件。
- 输入参数快照（敏感字段脱敏）、输出结果、错误摘要和重试链路。
- 取消、重试、从相同参数新建任务操作及完整审计记录。

### 10.3 SDK 使用方式

```python
from rpa_sdk import context, log, otp

shop_name = context.inputs["shopName"]
log.info("login.started", "开始登录", step="login", shop=shop_name)

code = otp.wait(
    queue=context.inputs["otpQueue"],
    correlation_key=context.inputs.get("phoneSuffix"),
    timeout_seconds=120,
)

context.progress(40, step="login")
context.complete({"processed": 18, "failed": 0})
```

`rpa_sdk` 是验证码流程的唯一客户端模块，其 `otp.wait()` 内部完成：校验执行上下文和队列授权、创建等待条件、带退避的长轮询、超时处理、匹配结果确认、原子消费以及返回后清理中间状态。业务脚本只需要传队列、关联键和超时时间，不自行拼接 OTP HTTP 请求。

SDK 和 Agent 都对 `password`、`token`、`cookie`、`authorization`、手机号等日志字段脱敏；只有 `rpa_sdk` 能在进程内短暂获得验证码明文，Agent 不读取验证码响应。业务代码仍应避免把短信验证码和凭据写入日志。

## 11. Android 短信验证码与队列模块

### 11.1 Android 端配置

- 服务地址：只允许 HTTPS，可通过二维码导入环境配置。
- 设备登录/绑定：OAuth Device Code 或管理员生成的一次性绑定码，换取设备 Token。
- 队列：选择服务端已授权的 `queueCode`，而不是手输任意 Redis key。
- 采集规则：发送方、短信关键字、验证码正则、关联号提取规则、有效期。
- 状态页：最近上报时间、待重试数量、网络状态、队列和错误原因。

采集方式按部署渠道选择：企业内部分发可申请短信读取能力；受应用商店限制时，可采用通知监听或用户确认转发模式。无论来源如何，Android 端先写加密本地 outbox，再由 WorkManager 重试上报。

### 11.2 验证码数据流

```mermaid
sequenceDiagram
    participant R as RPA 脚本
    participant SDK as rpa_sdk
    participant S as RPA Server
    participant M as Android OTP Agent

    R->>SDK: otp.wait(queue, correlationKey, timeout)
    SDK->>S: POST /otp/waits（执行 Token）
    M->>M: 收到短信并按规则提取验证码
    M->>S: POST /otp/messages (idempotencyKey)
    S->>S: 加密保存并设置 TTL
    SDK->>S: GET /otp/waits/{id} 长轮询
    S-->>SDK: 匹配到验证码消息 ID
    SDK->>S: POST /otp/messages/{id}/consume
    S->>S: 事务内原子标记 consumed
    S-->>SDK: 返回一次性验证码
    SDK-->>R: 返回验证码并清理中间状态
    R->>R: 完成登录并清除内存中的验证码
```

Windows Agent 不在该时序中。Agent 的在线状态、浏览器能力和调度标签只用于任务调度；任务启动后，验证码交互由脚本进程内的 `rpa_sdk` 与服务端直接完成。

接口建议：

```text
POST /api/v1/otp/devices/bind
GET  /api/v1/otp/queues
POST /api/v1/otp/messages               # Android 上报，需 idempotencyKey
POST /api/v1/otp/waits                  # rpa_sdk 使用执行 Token 创建等待条件
GET  /api/v1/otp/waits/{id}?timeout=30  # rpa_sdk 长轮询
POST /api/v1/otp/messages/{id}/consume  # rpa_sdk 原子消费
```

匹配键至少包含 `tenant + queue + correlation_key + received_after`。若多个账号共享队列，必须传手机号后四位、业务流水号或登录挑战 ID；仅按“最新验证码”获取会导致并发任务串码。

安全和保留规则：

- 验证码单独字段加密，数据库和日志不存明文；API 响应禁止缓存。
- 默认 5 分钟过期、消费一次即不可再次读取，短信全文尽量不上传。
- Android 设备只能写已绑定队列；`rpa_sdk` 只能使用当前任务执行 Token 读取被授权的队列。权限不绑定 Windows Agent 的 OTP 能力。
- 展示页默认只显示发送方、时间、匹配状态和掩码，不展示验证码。
- 上报、匹配、消费和过期均产生审计事件。

Redis 可用于等待通知，但 MySQL 是验证码状态的事实来源，消费操作必须在数据库事务中完成。活动 Session 由 `otp_active_session.channel_id` 主键最终约束。

### 11.3 `rpa_sdk` 验证码核心模块

```text
rpa_sdk/
  context.py          # 读取 execution_id、服务地址和短期执行凭证
  otp/
    client.py         # 对业务脚本公开的 wait() 接口
    transport.py      # HTTPS、鉴权、长轮询、退避和超时预算
    models.py         # WaitRequest、WaitHandle、ConsumedCode
    errors.py         # Timeout、Unauthorized、QueueNotFound、AlreadyConsumed
    redaction.py      # 异常和诊断信息脱敏
```

对业务脚本保持一个小接口：

```python
code = otp.wait(
    queue="shop-a",
    correlation_key="phone-last4-or-challenge-id",
    timeout_seconds=120,
    received_after=context.started_at,
)
```

`otp.wait()` 的实现必须满足以下不变量：

- 只使用当前 `execution_id` 的短期执行 Token，服务端据此检查允许访问的 OTP 队列；不读取 Agent 能力或 Agent 标签。
- `timeout_seconds` 是整个操作的总预算，网络重试和长轮询不能让实际等待无限超时。
- 创建等待使用 SDK 生成的幂等键；网络重试不会创建多个有效等待条件。
- 消费接口是原子且幂等的；成功响应后只向当前调用返回一次验证码，其他执行不能再次消费。
- SDK 不把验证码写入日志、异常文本、磁盘缓存或 Agent IPC；调用返回后清除内部响应对象和缓冲区引用。
- `rpa_sdk` 对 HTTP 状态和服务端错误码进行稳定分类，业务脚本只处理 SDK 异常，不依赖服务端响应结构。

Windows Agent 仅把任务领取响应中的通用执行上下文安全地传给脚本进程。这属于任务启动职责，不构成验证码流程模块；Agent 不拥有 OTP 客户端、OTP 接口权限或验证码状态。

## 12. Web 管理端信息架构

Web 管理端采用 React + TypeScript。页面围绕“流程定义”和“运行实例”组织，不把任务计划与执行记录混为同一个概念。

```text
概览
├─ 今日运行量、成功率、排队数、在线设备、失败趋势
流程管理
├─ 流程列表
├─ 流程版本与发布
├─ 参数 Schema / 浏览器能力
└─ 执行模式（串行/并行）
任务中心
├─ 生产任务计划
├─ 任务计划（立即/定时、指定/自动 Agent）
├─ 任务列表
└─ 任务详情 / 执行情况 / 实时日志
设备中心
├─ Windows Agent
├─ 浏览器能力
└─ Android OTP 设备
验证码
├─ 队列与授权
└─ 匹配/消费审计（脱敏）
系统管理
├─ 用户、组织、角色
├─ 告警与通知
└─ 审计日志
```

### 12.1 生产任务计划

操作路径：选择流程 -> 选择版本策略（默认最新版本/指定版本）-> 根据当前选定版本的 Schema 填参数 -> 选择浏览器及 profile -> 选择 Agent 策略 -> 配置触发方式、优先级、超时和重试 -> 保存。

- 触发方式选 `立即执行` 时，保存计划并立即生成一条任务执行。
- 触发方式选 `定时执行` 时，配置 Cron、时区、生效时间、失火策略和是否启用。失火策略首期支持 `SKIP` 和 `FIRE_ONCE`。
- 版本策略默认选 `LATEST_PUBLISHED`。选择“指定版本”时保存 `FIXED + fixed_version_id`；选择“默认最新版本”时，每次触发解析当时最新的已发布且启用版本。
- 采用默认最新版本的计划在新版发布后不会修改历史任务；每条新任务保存本次解析出的实际版本和制品哈希。新版参数不兼容时任务显示 `CONFIGURATION_ERROR`，不发送给 Agent。
- Agent 策略选 `指定 Agent` 时，从在线/离线 Agent 列表选择一个并明确展示离线影响；选 `自动选择` 时，可附加 Agent 标签和能力条件。
- 计划详情展示版本策略、指定版本或当前解析的最新版本、下一次触发时间、最近执行、成功率和由该计划生成的任务列表。

### 12.2 任务列表与详情

任务列表每一行展示：任务编号、流程名称、流程版本、来源计划、触发方式、Agent、串并行模式、状态、计划时间、开始/结束时间、耗时和结果摘要。支持按流程、版本、计划、Agent、状态、时间范围筛选。

任务详情包含三个固定区域：

1. **流程信息**：流程、版本、制品哈希、参数 Schema 版本和串并行模式。
2. **执行信息**：来源计划、参数快照（脱敏）、浏览器、Agent、租约、尝试次数、状态时间线、退出码和结果附件。
3. **执行情况与日志**：环境准备、排队原因、当前步骤、进度、实时日志、截图和错误摘要。

## 13. 安全、稳定性和运维

### 13.1 安全基线

- 所有通信使用 TLS；用户使用短期 access token，Agent/Android 使用可吊销的设备凭证。
- 制品进行 SHA-256 校验和发布签名；签名私钥不放在服务端运行目录。
- 服务端 RBAC 至少包含管理员、发布者、调度者、操作员、只读审计员。
- 密钥进入专用 Secret/KMS；敏感参数信封加密，并限制解密审计。
- Agent 使用腾讯云 COS 短期预签名 URL 或 STS 临时凭证；Bucket 保持私有，按制品下载和执行附件上传分别授权最小路径权限。
- 任务、发布、取消、重试、设备绑定、验证码消费全部写审计日志。

### 13.2 可靠性策略

- 平台提供的是**至少一次调度**，脚本应使用业务幂等键避免重复提交订单/回调。
- 心跳建议 10 秒，租约 45 秒；长任务持续续租。
- 重试区分环境错误、网络错误、业务拒绝和脚本缺陷，只有可重试错误进入自动重试。
- 设备离线、磁盘不足、无交互会话、浏览器版本不匹配时，不领取任务并明确上报原因。
- 更新 Agent 时先等待任务结束；升级包签名校验失败则保留旧版本。

### 13.3 核心指标

- `execution_queue_wait_seconds`
- `execution_duration_seconds{script,version,status}`
- `execution_success_rate{script,version}`
- `agent_online`、`agent_slot_usage`、`agent_heartbeat_lag_seconds`
- `environment_prepare_seconds`、`artifact_download_failures_total`
- `log_upload_lag_seconds`、`log_spool_bytes`
- `otp_delivery_seconds`、`otp_match_rate`、`otp_expired_total`

## 14. 从当前仓库迁移

当前仓库已经是 Python 3.12、Selenium、Chrome/Edge driver、PyInstaller 和多个 `src/<rpa>/main.py` 脚本的结构，可按以下方式渐进迁移：

1. **保留现有脚本行为**：Supervisor 捕获现有 `print()` 和退出码，不要求第一批脚本全部重写。
2. **抽取 Agent 级浏览器管理**：把 `src/common/utils/driver.py` 中浏览器发现、版本匹配和 driver 下载逐步移入 Agent，脚本通过 SDK 获取已准备好的浏览器配置。
3. **统一入口**：先为每个脚本增加薄适配器，把当前配置文件/`sys.argv` 转成 `RPA_INPUT_FILE`，再逐步改为 `rpa_sdk`。
4. **拆分依赖锁**：当前根 `pyproject.toml` 是所有脚本的依赖合集；迁移后每个 RPA 包维护自己的 `requirements.lock`，共享代码发布为带版本的内部包 `rpa-common`。
5. **日志渐进结构化**：首期采集 stdout；高价值步骤改为 `log.info(event, message, fields)`，错误处附截图 artifact。
6. **取消业务 PyInstaller**：现有业务 `.spec` 仅作为过渡打包配置保留，不再进入平台发布链路；新 Tauri Agent 的 Rust Supervisor 直接运行各流程版本独立 venv 中的 `python.exe`。

建议先选一个包含浏览器、参数和验证码登录的脚本作为样板，跑通发布到执行的完整链路，再批量迁移其他脚本。

## 15. 分阶段实施计划

### Phase 0：契约和样板（1-2 周）

- 定稿 `rpa.yaml`、参数 Schema、执行状态机、日志事件和 Agent API。
- 选择一个现有脚本做适配，形成脚本 SDK 和包模板。
- 验证 Chrome/Edge、用户 profile、进程树取消和 venv 缓存。

**验收**：在命令行模拟服务端下发 JSON，Agent 可准备独立环境、运行脚本、生成连续 NDJSON 日志和结果文件。

### Phase 1：最小可用平台（4-6 周）

- 服务端：用户、流程/版本、任务计划、立即/定时触发、指定/自动 Agent、租约和任务执行记录。
- React Web：流程发布、生产任务计划、任务列表、设备列表、执行状态和实时日志。
- Agent：登录、注册、拉取、环境安装、执行、日志 spool、取消。
- 部署 MySQL、Redis，接入腾讯云 COS，建立全量备份/binlog 归档和基础监控。

**验收**：发布一个新版本，在 Web 指定设备、Chrome/Edge 和参数运行；断网恢复后日志不丢失、不重复结束任务。

### Phase 2：验证码与生产能力（3-4 周）

- Android 绑定、队列配置、短信规则、本地 outbox 和后台上报。
- 验证码等待、关联匹配、TTL、原子消费和审计。
- 定时调度、优先级、并发控制、重试、告警和 Agent 自动更新。

**验收**：两个账号并发登录时验证码按关联键正确匹配且只能消费一次；设备离线、超时和取消均有明确状态。

### Phase 3：规模化（按实际负载）

- 灰度发布、版本回滚、审批流、更多设备标签和资源配额。
- 日志量达到 MySQL 瓶颈后引入 ClickHouse/OpenSearch。
- 高可用、多租户计费、灾备和更细粒度制品供应链治理。

## 16. 首期必须先定的决策

在进入编码前，团队需要冻结以下契约，否则服务端、Agent 和脚本会反复返工：

1. Windows 最低版本、是否允许用户态托盘 Agent 随登录启动。
2. Chrome/Edge 使用系统安装版还是平台托管的便携版本。
3. 浏览器 profile 是否需要长期保留登录态，以及 profile 的互斥规则。
4. Android 的分发渠道与短信采集权限方案。
5. 单租户还是多租户，以及脚本、设备、验证码队列的隔离层级。
6. RPA 业务是否具备幂等键；没有幂等能力的脚本默认禁止自动重试。
7. 日志、截图、任务参数和验证码元数据各自的保留周期。

## 17. 建议的 MVP 边界

第一版只做：单组织、React Web、Chrome/Edge、立即/定时任务计划、指定/自动 Agent、流程级串并行准入、ZIP 脚本包、每流程版本独立 uv venv、腾讯云 COS、stdout + SDK 日志、截图附件、命名 profile、Android 单队列验证码、基础 RBAC。

第一版暂不做：可视化流程设计器、跨设备工作流编排、任意依赖在线构建、服务端直接控制桌面、复杂多租户计费、大规模日志搜索集群。先确保“发布、领取、准备、执行、观测、取消、验证码、结束”这条主链路可靠闭环。

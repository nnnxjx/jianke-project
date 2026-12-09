# RPA 平台当前 MVP 完整设计



## SDK OTP 占用等待统一封装（2026-12-02）

`rpa-sdk` 新增 `OtpClient.acquire()`：先成功申请 Session，再进入上下文执行发送验证码；仅对 PHONE_BUSY/CHANNEL_BUSY 按间隔重试，提供总等待预算、取消回调及异常清理。原 open_session 保持立即返回占用错误；服务端依旧负责手机号/channel 互斥、Session到期和消费释放，不增加服务端排队。详细接口及HTTP超时边界见 07-rpa-sdk-and-script-contract.md 第6节。本次无Web页面、数据库字段或HTTP契约变更；原有Session接口沿用。
## 1. 当前范围

平台提供流程与版本管理、任务计划配置、执行记录和日志、Agent 机器绑定与管控。每台 Windows 执行机安装 Tauri 2 + Rust 桌面 Agent。桌面进程在已登录用户交互会话运行；Rust 核心负责中心 API、心跳/领取、租约、运行环境、Python 流程子进程、日志/结果和更新，React/TypeScript 界面负责用户交互。Python 仅是业务流程运行时，不承载 Agent 管理服务。

当前闭环：

```text
流程目录或流程包文件夹
  -> rpa-process 校验、创建并发布首版本
  -> Web 创建计划并固定版本、Agent 和参数快照
  -> Scheduler 生成 QUEUED 执行
  -> 指定 Agent 上线后主动 claim 并取得租约
  -> 本机下载/校验流程包与输入文件，准备独立 venv
  -> 启动 Python 流程，实时采集 stdout/stderr
  -> 上报 PLATFORM/PROCESS 日志、终态和可选结果
```

本期不实现：中心服务远程连接机器、无 Agent 的服务端浏览器执行、多 Agent 自动重试带副作用执行、流程审批、SSE/WebSocket、日志归档清理和新增脱敏。桌面 Agent 使用 Rust 主动出站访问中心 API，SVC 入口支持基于 Agent 当前排队/运行任务量的自动分配。

## 2. 产品目标、约束与角色

### 2.1 目标

- 将流程包、流程版本、任务计划和每次执行统一纳入平台管理。
- 让用户能在 Web 中发布流程、为指定执行机创建真实任务、查看执行状态和流程日志。
- 让执行机在本地登录会话内启动流程及可见浏览器，同时由中心平台保存唯一执行事实和审计记录。
- 通过持久日志队列、租约 fencing、幂等请求和租约恢复，降低短暂断网、重复请求和 Agent 崩溃造成的数据丢失或重复副作用。

### 2.2 角色

| 角色 | 主要操作 |
|---|---|
| 平台操作员 | 管理流程、版本、计划和执行；生成 Agent 绑定码；查看日志；取消执行；管理机器接收状态 |
| 流程开发者 | 编写 `rpa.yaml`、入口、依赖 lock 和参数 Schema；本地运行/验证；使用 `rpa-process` 校验、创建和发布 |
| Agent 机器 | 通过绑定码注册；定时心跳、领取指定给本机的任务、执行流程、上报日志与结果 |

### 2.3 核心约束

- 流程创建必须同时产生首个有效版本，不存在无版本空流程。
- 一个计划固定一个 Agent、一个流程版本、一份参数快照和一份浏览器配置。
- 一个 Agent 同时只运行一个流程；MVP 不自动跨机器转派任务。
- 执行状态只描述业务流程执行；Agent 分配、取消请求和租约由独立字段描述。
- MySQL 是流程控制和执行事实源，COS 保存大对象，本机 SQLite 只作待上报日志/完成记录的持久 outbox。
- 浏览器只支持 Chrome 和 Sincerely。平台提供进程启动配置；流程可使用 DrissionPage 或其它兼容框架，不强制浏览器自动化 API。

## 3. 组件与部署边界

```mermaid
flowchart LR
  User[用户/开发者] --> Web[React Web]
  Web --> API[FastAPI API]
  API --> DB[(MySQL/MariaDB)]
  API --> COS[(腾讯云 COS)]
  API -. API Pod 内 leader Scheduler .-> DB
  Agent[Windows 无 UI 本机执行服务] -->|主动 HTTPS 心跳/claim/上报| API
  Agent -->|流程包/输入下载请求| API
  Agent --> Runner[本机 Python 流程子进程]
  Runner --> Browser[Chrome 或 Sincerely]
  Runner -->|stdout/stderr| Agent
```

### 中心平台

- **Web**：React + TypeScript + Ant Design + React Router。RPA 菜单显示 `/processes`、`/task-plans`、`/agents`；执行记录通过任务计划中的执行详情/日志查看，不设独立菜单。
- **API**：FastAPI + SQLAlchemy。管理流程/版本/计划/执行/Agent/日志/审计，并向 COS 写入和读取对象。
- **数据库**：MySQL/MariaDB 是业务事实源。关联由应用层校验，不创建物理外键。
- **Scheduler**：不单独部署。启用 Scheduler 的 API Pod 内运行扫描循环；多 Pod 通过 `scheduler_lock` 数据库租约选出单个 leader，计划触发唯一键防止重复生成。`scheduler.enabled` 可关闭，定时任务只由启用的服务实例执行。
- **对象存储**：开发、测试、预发布、生产统一 COS。流程包和输入/运行附件分别使用配置的对象 key 前缀。

### 每台执行机

- 安装 Tauri 签名 EXE/MSI；Rust Agent 在当前登录 Windows 用户的交互会话常驻，不作为 Session 0 Windows Service。
- 桌面 UI 通过 Tauri commands 读取状态和请求绑定、暂停领取、取消执行、缓存清理、自启及更新；禁止任意 shell/命令执行。
- Rust 核心直接连接中心 API；不再启动 Python 本机管理服务或开放本机 HTTP 管理端口。
- 机器凭证由 Rust 经 Windows DPAPI/Credential Manager 按当前用户保存。登录启动和崩溃恢复由桌面生命周期/Windows 任务计划能力实现并明确验收。
- 每个流程版本建立隔离 Python venv；流程包下载后核对 SHA-256 并安全解压。Agent 管子进程生命周期，流程自行使用其自动化库控制 Chrome/Sincerely。

桌面安装包与流程 ZIP 共用 COS `artifact_prefix` 根目录。首版本与历史流程包使用 `<artifact_prefix>/<processId>/<version>/<sha256>/package.zip`，已有流程的新版本上传另含 `upload_id` 子目录，下载按版本保存的完整 key；Windows 桌面包使用 `<artifact_prefix>/desktop-agent/<version>/<sha256>/<installer>`，最新版发布清单为 `<artifact_prefix>/desktop-agent/latest.json`。Web 通过 API 下载入口获取最新版 EXE/MSI，COS 私有对象 key 不返回浏览器。发布工具为 `apps/desktop-agent/scripts/publish-cos.py`。

### 网络连接方向

- 浏览器只访问中心 Web/API。
- 执行机只需向中心 API 发起出站连接，不要求配置从中心到执行机的入站路由、固定公网 IP 或端口映射。Agent 默认接受 HTTP 和 HTTPS 中心地址；HTTP 会使绑定码、设备令牌及后续 Agent 通信在网络中明文传输，生产部署建议使用 HTTPS。
- 本机 API 默认绑定 `127.0.0.1`，不作为中心任务回调地址，也不接受中心请求。
- 流程包和上传文件的下载当前由 Agent 请求中心 API，API 从配置的 COS 获取对象并返回内容；Agent 校验内容哈希。COS SDK 访问凭证只存在中心配置中，不下发给 Agent。

### 浏览器与流程框架

- Agent 当前检测并上报 Chrome、Sincerely 的版本、可执行文件路径和支持协议。
- 计划的 `browser.type` 只能是 `chrome` 或 `sincerely`；`headless`、profile 和下载目录策略随计划快照传给 Agent。
- `headless=false` 时，流程必须由已登录 Windows 用户会话运行；锁屏、注销或用户切换可能导致业务网站操作失败，属于机器运行条件而不是中心状态。
- Agent 可以通过受控 CDP 启动浏览器并设置 `RPA_BROWSER_SPEC_FILE`；流程也可以使用 DrissionPage，根据其自身代码读取浏览器或启动配置。平台不要求流程改写为 Selenium/WebDriver，也不把 DrissionPage API 纳入中心 API。
- 同一 Agent 同时只运行一个流程，默认使用隔离 profile/任务目录。流程需要复用命名 profile 时必须在计划配置中显式指定，且仍受 Agent 单任务限制。
- 浏览器进程、driver/CDP 子进程和 Python 流程属于同一个执行进程树；取消或租约风险时 Agent 负责结束整个进程树。

### 部署拓扑

```mermaid
flowchart TB
  subgraph K8S[平台 Kubernetes]
    LB[HTTPS Ingress / Load Balancer] --> API1[API Pod A]
    LB --> API2[API Pod B]
    API1 --> Leader1[Scheduler loop]
    API2 --> Leader2[Scheduler loop]
  end
  API1 --> DB[(MySQL Primary)]
  API2 --> DB
  Leader1 --> DB
  Leader2 --> DB
  API1 --> COS[(Tencent COS)]
  API2 --> COS
  WEB[运营浏览器] --> LB
  WIN[Windows 执行机] -->|Outbound HTTPS| LB
```

同一时间只有一个 API Pod 持有 Scheduler 租约并执行扫描，其余 API Pod 正常提供 HTTP 请求。Scheduler leader 租约用于减少重复工作，数据库唯一键是防重复的最终条件。生产环境至少应保证数据库连接、COS 访问和 Nacos 配置可用；API Pod 可横向扩展，执行机数量不决定 API Pod 数量。

## 4. 流程包与版本

### 创建与发布

1. Web 上传 ZIP 并先解析检查；CLI 可提交 ZIP 或流程目录，目录由 CLI 打包为兼容上传格式。
2. `rpa.yaml` 是新流程首建时 `code/version/name/description/owner` 的事实来源。Web 先上传并解析，表单不重复填写冲突的包内值。
3. 服务端校验 manifest、入口文件、lock 文件、参数 Schema；只有启用结果采集时才要求结果 Schema。
4. 校验成功后上传 COS 并创建流程及首个 `PUBLISHED` 版本；失败时不留下空流程。
5. `rpa-process` 支持 `validate`、`create`、`publish`。未安装时可从 `python apps/process-cli/rpa-process.py` 运行；`--package` 支持目录或 ZIP。

流程包最小结构：

```text
my-process/
  rpa.yaml
  requirements.lock
  src/main.py
  schemas/result.json       # 仅开启业务结果采集时需要
```

Manifest 示例：

```yaml
schemaVersion: 1
code: pdd-non-drug-sale
version: 1.2.0
name: 拼多多非药类目上架
description: 从 Excel 读取商品并在业务网站创建商品
owner: rpa-team
runtime:
  python: 3.12.4
  entrypoint: src/main.py
  lockfile: requirements.lock
execution:
  mode: SERIAL
  timeoutSeconds: 14400
  gracefulShutdownSeconds: 15
browsers:
  allowed: [chrome, sincerely]
parameters:
  type: object
  required: [excelPath]
  properties:
    excelPath:
      type: string
      format: excel
      title: 商品 Excel
      description: 上传工作簿；开发场景也可填写执行机本地路径
      minLength: 1
outputs:
  enabled: false
```

关键 manifest 字段：

| 字段 | 约束和用途 |
|---|---|
| `schemaVersion` | manifest 格式版本 |
| `code` | 流程稳定编码；创建后作为流程标识，不是用户每次任务输入 |
| `version` | 同一流程内唯一的发布版本字符串 |
| `runtime.python` | Agent 创建/复用隔离环境所需 Python 版本 |
| `runtime.entrypoint` | 相对流程包根目录的入口文件 |
| `runtime.lockfile` | 固定依赖版本的 lock 文件；环境按其内容安装 |
| `execution.mode` | `SERIAL`/`PARALLEL` 执行能力元数据；当前 Agent 的并发上限为 1 |
| `parameters` | 供 CLI、Web 和 API 校验的 JSON Schema |
| `outputs.enabled` | 默认 false；为 true 时启用流程结果 JSON 和 Schema 校验 |

包上传后以 SHA-256 标识不可变制品，流程版本保留 manifest/参数 Schema/结果 Schema 快照。重复上传相同版本号由服务端拒绝；需要修改代码或参数契约时发布新版本。

### 生命周期和 Web 行为

- 版本只有 `PUBLISHED` 和 `RETIRED`。上传成功立即 `PUBLISHED`，没有草稿状态；有问题时停用或删除。
- 流程状态由版本派生：有至少一个 `PUBLISHED` 版本即“启动”，否则“禁用”。
- 流程列表操作为编辑、详情、删除；不设流程级启停。详情展示版本列表，可启用/停用和删除版本。删除最后一个版本时流程记录一并删除。
- 删除版本时删除对应流程包 COS 对象；历史执行、日志和快照保留。
- `schemas/result.json` 只有在 `outputs.enabled: true` 时才必需。否则按子进程退出码和执行控制条件记录结果，`outputSnapshot` 为空。

版本操作语义：

| 操作 | 前置条件 | 持久化结果 |
|---|---|---|
| 创建首版本 | 流程编码未占用，ZIP 校验成功 | 创建流程和 `PUBLISHED` 版本 |
| 发布新版本 | 流程存在，版本号未使用，包校验成功 | 新版本 `PUBLISHED`，更新流程更新时间 |
| 停用版本 | 当前版本 `PUBLISHED` | 版本变为 `RETIRED`；固定该版本的计划不自动换版 |
| 启用版本 | 当前版本 `RETIRED` | 版本变为 `PUBLISHED` |
| 删除版本 | 版本存在且业务校验通过 | 删除版本及其 COS 包；保留历史执行快照 |
| 删除最后版本 | 流程只剩待删版本 | 同一业务操作删除版本及流程目录 |

流程列表的 `latestVersion`、版本列表字符串和“启动/禁用”状态属于展示投影。状态由是否存在 `PUBLISHED` 版本决定，Web 不发送流程级 enable/disable 命令。

## 5. 计划、版本绑定与入参

### 计划类型

| `triggerType` | 语义 | 必需字段 |
|---|---|---|
| `IMMEDIATE` | 保存后立即创建一次执行 | 无触发时间字段 |
| `SCHEDULED` | 指定时间只执行一次 | `scheduledAt`，必须是未来且带时区的时间 |
| `CRON` | 周期执行 | `cronExpression` |

- 时间计算和页面显示固定 `Asia/Shanghai`；数据库只保存 UTC `DATETIME(6)`，不增加 timezone 字段。
- 新计划必须指定 Agent，可指定当前离线机器。未上线时执行留在队列，机器上线后由它主动领取。
- 创建计划时服务端从流程选择最新 `PUBLISHED` 版本，同时校验 Web 提交的 `expectedVersionId`；若预览后版本变化，返回 `TASK_PLAN_VERSION_CHANGED`。创建后计划永久固定该版本；新版本不会更改既有计划。
- 流程停用或固定版本不可用时不动态切换版本；Scheduler/创建端返回明确错误，错误码不是执行状态。
- 同计划执行重叠策略固定 `SKIP`：已有 `QUEUED` 或 `RUNNING` 执行时跳过该触发点。
- Scheduler misfire 固定 `FIRE_ONCE`：服务停机错过多个 Cron 点时恢复后最多补一次，然后从当前时间推进。
- `IMMEDIATE`、`SCHEDULED` 只生成一次执行；`CRON` 每个有效触发点最多生成一条。执行幂等键及 `(plan_id, scheduled_fire_time)` 唯一约束防重复。

触发校验和暂停语义：

| 类型 | 允许值 | 到期后的处理 | 暂停/恢复 |
|---|---|---|---|
| `IMMEDIATE` | 不得带 `cronExpression` 或 `scheduledAt` | 创建计划时同步创建一条执行 | 不提供周期暂停/恢复 |
| `SCHEDULED` | 必须带有偏移量的未来 `scheduledAt`；不得带 Cron | 到时原子创建一条执行并标记已触发 | 暂停阻止触发；触发后不允许恢复为未触发 |
| `CRON` | 必须带合法 `cronExpression`；不得带 `scheduledAt` | 每次到点最多创建一条，更新 `lastFireAt/nextFireAt` | 暂停不创建后续执行；恢复继续按下一次 Cron 时间运行 |

CRON 的下一触发时间按 `Asia/Shanghai` 计算，转换为 UTC 写入 `next_fire_at`。一次性指定时间从 Web 本地表单解析为带 `+08:00` 的时间提交，API 转换为 UTC。Cron 间隔内若前一次执行仍为 `QUEUED`/`RUNNING`，本次按 `SKIP` 不生成第二条。错过多个触发点时按 `FIRE_ONCE` 合并为一次，而不是补跑每一个过去时刻。

创建计划请求示例（Excel 已上传并取得引用）：

```json
{
  "expectedVersionId": "01JVERSION...",
  "processId": "01JPROCESS...",
  "agentId": "01JAGENT...",
  "name": "每日商品上架",
  "triggerType": "CRON",
  "cronExpression": "0 9 * * 1-5",
  "parameters": {"excelPath": "rpa-file://01JINPUTFILE..."},
  "browser": {
    "type": "chrome",
    "headless": false,
    "profileMode": "ephemeral",
    "downloadPolicy": "task_directory"
  }
}
```

一次性立即任务将 `triggerType` 设为 `IMMEDIATE` 并省略 Cron/时间字段；指定时间任务将其设为 `SCHEDULED` 并提供 `scheduledAt`，例如 `2026-11-06T09:00:00+08:00`。服务端按最终固定版本再次验证参数；创建成功响应含计划 ID、版本 ID、执行 ID（立即任务）或下次触发信息。

### 任务表单

- 从计划所绑定版本的 `parameterSchema` 生成表单，显示字段类型、标题、描述、必填、默认值和约束。
- 仅显示 Schema 的 `required` 字段和标注 `x-task-visible: true` 的可选字段。未展示的可选字段由流程默认值处理。
- `mode=validate/prepare` 等开发模式不属于平台任务入参。平台执行时 Agent 设置 `RPA_EXECUTION_SOURCE=platform`；流程可据此固定正式业务行为。
- 浏览器类型和 headless 属于计划的运行配置，不是流程参数；MVP 支持 Chrome/Sincerely，流程内部决定具体自动化框架。
- API 再次按绑定版本校验全部参数；失败返回 `PARAMETERS_INVALID`，不创建计划/执行。

字段渲染和传输规则：

- `string` 使用文本框；带 `format: excel` 的字符串使用上传控件并保留本地路径输入方式。
- `integer`、`number` 使用数字输入；`boolean` 使用开关；`enum` 使用选项控件。
- `object`、`array` 由 Schema 控件或 JSON 编辑控件表达，服务端按 Schema 递归校验。
- 参数名按 JSON Schema 的 `properties` 键；可使用 `title`、`description`、`default`、`enum`、数值/长度限制和 `required`。
- API 创建计划前校验流程存在、版本处于 `PUBLISHED`、Agent ID 存在、参数有效和浏览器配置格式有效。一次性请求重复提交由 `X-Request-Id`/执行请求哈希幂等。

### Excel

- Schema 使用 `type: string` + `format: excel`，不定义非标准 `type: excel`。
- Web 上传 `.xlsx/.xls` 后服务端校验扩展名、文件内容和大小（最大 20 MiB），写 COS 和 `task_input_file` 元数据，返回 `rpa-file://<id>`。
- 执行参数快照保存引用。Agent claim 得到实际引用文件的元数据，使用有效租约下载并校验字节数/SHA-256；仅传给子进程的 `input.json` 将引用替换成本地绝对路径。
- 也兼容填写 Agent 本机路径。平台不验证该路径存在性。
- 被计划引用的上传文件不可删除；取消/替换尚未绑定计划的上传文件可以清理。

上传接口为 `POST /api/v1/task-input-files` multipart，包含 `processId`、`expectedVersionId`、`parameterName` 和 `file`。文件引用必须属于当前计划选定的版本与参数；Agent 下载接口需要 `agentId`、`leaseToken`、`leaseGeneration`，服务端核对租约及 execution 输入快照引用关系。任意外部 URL 或 COS key 不作为用户输入接受。

`POST /svc/processes/{processId}/tasks` 只接受 JSON。调用网关的业务系统需要上传调用方本地 Excel 时，网关须提供/转发独立 multipart 上传路由至 `/api/v1/task-input-files`；任务请求中的 `parameters.excelPath` 再传上传响应的 `reference`（`rpa-file://...`）。上传和创建的可信 `username` 必须相同。不得把文件本体作为 `/tasks` 的 multipart 字段，也不得把调用方机器路径当成 Agent 路径。

## 6. 执行分配、状态和取消

### 分配

1. Scheduler 创建 `QUEUED` 执行，快照计划版本、输入、浏览器和触发时间。
2. Agent 周期性向中心心跳并请求 claim。API 只向计划指定 Agent 返回任务；Agent 暂停接收、离线或忙碌时不会领取。
3. Claim 事务原子生成租约并将执行状态设为 `RUNNING`，写入 `started_at`、`agent_id`、递增后的 `lease_generation` 和 `lease_until`；数据库只存 token 的 SHA-256 哈希。
4. Claim 后下载流程包/输入、创建 venv 等准备阶段属于 `RUNNING`。任一准备失败均提交 `FAILED` 和稳定错误码，并写 `PLATFORM` 日志。
5. Python 业务进程启动后 Agent 再报告一次 `RUNNING`（幂等确认，不创建新状态）。进程退出后按退出码及控制/结果错误完成。

### 唯一执行状态集合

```text
QUEUED -> RUNNING -> SUCCEEDED
                   -> FAILED
                   -> CANCELLED
QUEUED -> CANCELLED
QUEUED -> FAILED
```

| 状态 | 含义 |
|---|---|
| `QUEUED` | 等待 Agent claim，尚无当前执行租约 |
| `RUNNING` | Agent 已 claim；包含本机包下载、venv 准备、浏览器/业务进程启动及流程运行 |
| `SUCCEEDED` | 流程按约定成功退出，通常退出码为 0 |
| `FAILED` | 非零退出、准备失败、结果契约失败或运行中 Agent 租约失效 |
| `CANCELLED` | 用户取消，Agent 结束进程后确认；未领取执行可直接取消 |

领取状态由 `agent_id`、`lease_token_hash`、`lease_generation`、`lease_until` 表达；取消请求由 `cancel_requested_at` 表达。它们是执行字段，不是额外状态。

- Agent 启动子进程前检查取消；运行中轮询取消请求并终止子进程，最终提交 `CANCELLED`。
- 已领取执行租约或 Agent 心跳过期，统一转 `FAILED/AGENT_LEASE_EXPIRED`，清除租约，不回 `QUEUED`、不自动重领，避免重复外部副作用。
- `attempt` 当前固定为 1，不自动重试；人工重试创建新的计划/执行，不改写旧记录。
- 所有执行写接口校验 Agent、token hash、generation 和租约有效期；旧租约不能续租、写日志或提交结果。
- Migration 011 将数据库 `status` 列约束为上述五种状态。

### 执行完成判定

Agent 启动子进程后发送一次 `RUNNING`；随后读取 stdout/stderr，并按以下优先级决定完成请求：

1. 用户取消或本地取消文件存在：`CANCELLED`。
2. Claim 后的制品/输入下载、venv 准备、日志持久化或流程启动失败：`FAILED`，使用稳定错误码。
3. 子进程退出码非零：`FAILED/PROCESS_EXIT_NONZERO`。
4. 开启结果采集但输出文件缺失、JSON 非法或不符合 Schema：`FAILED/OUTPUT_FILE_MISSING` 或 `RESULT_SCHEMA_INVALID`。
5. 退出码为零且无上述错误：`SUCCEEDED`。

Agent 通过 `POST /executions/{id}/complete` 提交 `exitCode`、最终状态、错误码/消息和可选 `output`。服务端按执行绑定版本再次判断是否保存 output，并以租约 fencing 防止旧 Agent 写入。重复 complete 若内容完全一致返回同一终态；内容冲突返回冲突错误。

### 租约参数

| 字段 | 作用 |
|---|---|
| `lease_token_hash` | 服务端保存 token 哈希，不保存明文；证明请求来自当前领取者 |
| `lease_generation` | 每次重新领取递增；即使 token 泄露，旧 generation 也不能写入 |
| `lease_until` | 服务端接受续租、日志、状态和完成请求的截止时间 |
| `agent_id` | 当前领取者和固定计划 Agent；用于路由、审计和故障追踪 |

默认租约 60 秒，Agent 约每 20 秒续租。Agent 心跳默认每 5 秒，中心以 30 秒无心跳判定离线。Scheduler/claim 会回收过期租约：已领取执行转 `FAILED/AGENT_LEASE_EXPIRED` 并清除 lease，不重新排队。平台不凭本地 journal 自动重启不确定是否仍在运行的业务进程。

## 7. Agent 在线与本机运行循环

- Web 的 Agent 页面支持生成一次性绑定码、查看在线状态、暂停/恢复接收和撤销机器。
- 机器绑定后保存 Agent ID、中心 URL 和 DPAPI 保护的 token。绑定码明文仅用于一次兑换，服务端保存其哈希。
- 常驻服务约每 5 秒心跳、补传未确认日志/完成记录、然后 claim；正常空闲时退避轮询。
- “在线”按最近心跳计算（超出 30 秒即离线），不能仅凭数据库上次状态显示在线。
- 机器离线时，指定给它的任务仍可创建并保持 `QUEUED`；不转派其他机器。它恢复上线后自动 claim 并执行。
- Agent 每个时刻最多执行一个流程。执行的 stdout/stderr 持续流式收集；本地服务负责维护进程、租约续订、取消和 outbox 补报。
- 本机 API 只是诊断/状态接口；任务分配、中心事实状态及数据展示仍由中心平台 API 管理。

本机服务运行循环：

```text
启动进程
  -> 读取 DPAPI 凭证
  -> 获取机器能力/浏览器信息
  -> heartbeat
  -> 补传本地日志和完成 outbox
  -> 若未暂停、未忙且有交互会话，则 claim
  -> 下载制品/输入并准备 venv
  -> 启动子进程并 report RUNNING
  -> 续租、采集日志、轮询取消
  -> complete；确认日志/结果后清理可删除的 outbox
  -> 继续下一轮
```

中心下发任务的唯一入口是 `POST /api/v1/executions/claim`。本机 `GET /status` 返回绑定状态、中心在线状态、本机执行状态、当前 Agent ID、是否允许接收和最后错误；它不返回 token，不允许通过 HTTP 指定任意脚本路径。

Windows 安装与启动：

```powershell
python -m pip install .\apps\desktop-agent
rpa-agent bind --url "https://rpa.example.com" --code "一次性绑定码" --name "执行机器01"
rpa-agent run
```

绑定凭证由当前用户的 Windows DPAPI 加密保存。运维查看和登录自启命令：

```powershell
rpa-agent status
rpa-agent install-autostart
rpa-agent remove-autostart
```

`rpa-agent run` 是常驻进程，不能作为一次性命令执行后立即退出；需让它持续运行，或使用当前用户登录自启。关闭终端窗口会结束前台进程；部署时应使用可控的用户会话启动方式。Windows 用户未登录时不会启动该登录自启项，也不会有可见浏览器会话。

## 8. 日志、结果与附件

### 日志来源

| `logSource` | 来源 | 例子 |
|---|---|---|
| `PLATFORM` | API、Scheduler、本机执行服务的生命周期和基础设施事件 | 创建、claim、租约回收、输入下载失败、完成 |
| `PROCESS` | 流程 stdout/stderr 和 `rpa_sdk` 输出 | 业务步骤、流程运行日志 |

`event` 是结构化事件名，不表示系统/业务来源。SDK 不再区分 SYSTEM/BUSINESS，来源统一 PROCESS。原 SDK 脱敏行为保持；本平台阶段不新增日志脱敏。

### 可靠上报

- Agent 将日志先持久化到本机 SQLite 队列，再批量 POST 中心 API；只有收到 `acknowledgedEventIds` 才删除已确认记录。
- `eventId` 是稳定幂等键；相同 ID/相同内容可重复提交，相同 ID/不同内容返回冲突错误。服务端分配执行内 `seq` 供 Web 排序/分页。
- 批量最多 100 条或 512 KiB；message 最长 16,000 字符，fields JSON 最大 32 KiB。
- Web 执行详情按 `PLATFORM/PROCESS`、级别、关键词等筛选，使用 HTTP 游标轮询和加载更多；不依赖 WebSocket/SSE。
- 执行结果默认可选。无 `outputs.enabled: true` 时不需要 result Schema/文件，状态来自退出码和执行控制；显式启用时 Agent 校验结果 Schema，中心按执行绑定版本保存有效 `outputSnapshot`。
- 截图/HTML/下载等运行附件写 COS，数据库 `execution_artifact` 保存对象 key、哈希、大小和类型。

日志平台事件由 API/Repository 在执行创建、claim、进入 RUNNING、取消请求、完成、输入失败和租约回收时写入；普通心跳、租约续租、每条流程日志不写 `audit_event`。关键管理动作（流程/版本/计划/Agent 绑定与撤销/执行取消）写 `audit_event`，操作者保存用户名快照；运行日志写 `execution_log`，来源通过 `log_source` 区分 `PLATFORM` 或 `PROCESS`。

## 9. 数据模型与持久化规范

```mermaid
erDiagram
  PROCESS ||--o{ PROCESS_VERSION : versions
  PROCESS ||--o{ TASK_PLAN : plans
  PROCESS_VERSION ||--o{ TASK_PLAN : pinned_version
  PROCESS_VERSION ||--o{ TASK_INPUT_FILE : inputs
  AGENT_DEVICE ||--o{ TASK_PLAN : assigned_agent
  TASK_PLAN ||--o{ TASK_EXECUTION : executions
  AGENT_DEVICE ||--o{ TASK_EXECUTION : runs
  TASK_EXECUTION ||--o{ EXECUTION_LOG : logs
  TASK_EXECUTION ||--o{ EXECUTION_ARTIFACT : artifacts
```

MVP 表：

| 表 | 职责 |
|---|---|
| `process` | 流程目录、名称、负责人及派生启用标志 |
| `process_version` | 不可变版本、发布状态、COS 包和 schema 快照 |
| `task_plan` | 固定 Agent/版本/参数的 IMMEDIATE、SCHEDULED 或 CRON 配置 |
| `task_execution` | 每次执行、状态、快照、幂等、租约和结果 |
| `task_input_file` | 计划参数引用的上传文件元数据 |
| `agent_device` | 绑定机器、凭证哈希、心跳、接收开关和能力 |
| `agent_bind_code` | 一次性绑定码哈希及过期/使用状态 |
| `execution_log` | `PLATFORM/PROCESS` 执行日志、幂等 eventId 和序号 |
| `execution_artifact` | 运行附件的 COS 元数据 |
| `scheduler_lock` | API Pod 间 Scheduler leader 租约 |
| `audit_event` | 用户和系统关键控制操作审计 |

### 关键字段说明

#### `process`

| 字段 | 说明 |
|---|---|
| `id` | 26 位 ULID，平台内部主键 |
| `code` | 流程稳定编码，唯一；来源于首个包的 `rpa.yaml` |
| `name/description/owner` | 包内初始展示元数据，后续可由流程编辑修改展示字段 |
| `enabled` | 状态缓存；由是否存在 `PUBLISHED` 版本维护，页面展示为启动/禁用 |

#### `process_version`

| 字段 | 说明 |
|---|---|
| `published_sequence` | 发布顺序，用于创建计划时选择最新已发布版本 |
| `artifact_key/artifact_sha256/artifact_size` | COS 制品定位、完整性校验和下载大小 |
| `manifest_json` | 包内 `rpa.yaml` 的不可变快照 |
| `parameter_schema_json` | 创建计划和 API 二次校验使用的入参 Schema |
| `result_schema_json` | 可选结果采集 Schema；关闭采集时为空 |

#### `task_plan`

| 字段 | 说明 |
|---|---|
| `process_version_id` | 创建计划时固定的版本，不随新发布版本变化 |
| `agent_id` | 必填的目标机器，即使机器当前离线也允许创建 |
| `parameters_json` | 创建时经过版本 Schema 校验的参数快照 |
| `browser_json` | Chrome/Sincerely、headless、profile/download 策略快照 |
| `next_fire_at/last_fire_at` | Cron/指定时间调度推进字段 |

#### `task_execution`

| 字段 | 说明 |
|---|---|
| `request_id/request_id_hash` | 请求幂等原文和 SHA-256 唯一索引字段；长原文不直接建索引 |
| `process_version_id/artifact_sha256` | 执行创建时的版本和制品快照，保证后续版本发布不影响历史执行 |
| `input_snapshot_json/output_snapshot_json` | 实际输入和可选业务输出快照；输出由版本开关决定 |
| `attempt` | 当前固定为 1，保留字段供后续显式重试扩展 |
| `exit_code/error_code/error_message` | 子进程退出结果和平台稳定错误摘要 |
| `started_at/finished_at` | Agent claim 成功进入 RUNNING 的时间和执行终态时间 |
| `cancel_requested_at` | 用户取消请求时间，不代表流程已经结束 |

#### `execution_log` / `execution_artifact`

- `execution_log` 以 `(execution_id, seq)` 排序；`event_id` 和 `payload_hash` 用于 Agent 重传幂等与冲突检测。
- `execution_artifact` 保存 COS 对象元数据，不把大文件内容写入 MySQL；通过执行 ID、对象路径哈希和内容 SHA-256 防重复/验完整性。

#### `task_input_file` / `agent_device` / `agent_bind_code`

- `task_input_file` 的 `id`、`process_version_id`、`parameter_name` 将上传对象绑定到流程版本中的单个参数；`object_key` 指向 COS；`sha256`、`size_bytes`、`content_type` 用于下载校验；`created_by`、`created_at` 记录上传者和时间。
- `agent_device` 的 `fingerprint_hash` 唯一标识机器且避免对长指纹建立索引；`token_hash` 不存明文 token；`receive_enabled` 控制是否领取新任务；`last_seen_at` 用于计算在线状态；能力、浏览器和交互会话信息用于展示/准入。
- `agent_bind_code` 只保存一次性码哈希、创建者和过期/使用信息；使用后绑定至 `used_agent_id`，明文不会持久化。
- `scheduler_lock` 使用 `lock_name` 固定对应一类调度任务，`owner_id/lease_until` 记录 leader 和租约；`audit_event` 保存关键管理操作的操作者、资源及变更快照。

数据库规范：MySQL/MariaDB、`utf8mb4`、`utf8mb4_unicode_ci`、UTC `DATETIME(6)`；应用生成 26 位 ULID；无物理外键；`created_by` 保存用户名快照；长度大于 64 的字符串不直接索引，使用 SHA-256 哈希列做唯一/快速查询。每个新增字段须有中文 COMMENT。

完整建表字段和描述见 [mvp_platform_schema.sql](mvp_platform_schema.sql)，增量迁移为 `apps/api/migrations/007_rpa_mvp_schema.sql` 至 `011_minimal_execution_status.sql`。迁移必须通过部署脚本应用至 Nacos 指向的 MySQL；单元测试不得连共享数据库。

## 10. API 契约

中心 API 前缀 `/api/v1`，资源名复数，JSON camelCase，DB snake_case。需要记录操作者的写操作从 URL query 参数读取 `username` 并写审计；需要幂等的请求使用 `X-Request-Id` 或唯一键。用户名不放 Header，外部网关认证由网关负责。

核心端点：

| 领域 | 端点 |
|---|---|
| 流程 | `GET/POST /processes`、`POST /processes/package/inspect`、`POST /processes/with-version`、`GET/PATCH/DELETE /processes/{id}` |
| 版本 | `GET /processes/{id}/versions`、`POST /processes/{id}/versions/upload`、`PATCH /process-versions/{id}/status`、`DELETE /process-versions/{id}`、`GET /process-versions/{id}/artifact` |
| 输入文件 | `POST /task-input-files`、`DELETE /task-input-files/{id}`、Agent `POST /executions/{executionId}/input-files/{fileId}/download` |
| 计划 | `GET/POST /task-plans`、`GET /task-plans/{id}`、`POST /task-plans/{id}/pause`、`POST /task-plans/{id}/resume` |
| 执行 | `GET /executions`、`GET /executions/{id}`、`POST /executions/claim`、`POST /executions/{id}/lease/renew`、`POST /executions/{id}/status`、`POST /executions/{id}/complete`、`POST /executions/{id}/cancel` |
| 日志/附件 | `POST /executions/{id}/logs:batch`、`GET /executions/{id}/logs`、`POST /executions/{id}/artifacts`、`GET /executions/{id}/artifacts` |
| Agent | `POST /agents/bind-codes`、`POST /agents/bind/complete`、`GET /agents`、`POST /agents/{id}/heartbeat`、`POST /agents/{id}/pause-receive`、`POST /agents/{id}/resume-receive`、`POST /agents/{id}/revoke` |
| 外部网关 SVC | 顶层 `GET /svc/processes`、`POST /svc/processes/{processId}/tasks` |

API 全量字段、状态码和稳定错误码以 [API 契约分册](08-api-contracts.md) 为细节来源。旧 `POST /processes` 不创建空流程，返回 `PACKAGE_REQUIRED`；创建新流程使用 `POST /processes/with-version`。

外部网关通过 SVC 流程查询接口获取可用流程和参数 Schema，通过任务接口 JSON body 传入流程参数及可选 username/requestId，创建固定最新已发布版本的立即执行任务。未指定 Agent 时计划暂不绑定，执行初始为 `PENDING_ASSIGNMENT`。Scheduler 仅从 ONLINE、30 秒心跳有效、允许领取且当前无 `RUNNING` 执行的已绑定 Agent 中选择，按 `QUEUED + RUNNING` 任务量升序、Agent ID 稳定排序；分配后计划和执行绑定 Agent，执行转为 `QUEUED`。无候选时保持待分配，不拒绝创建。username 省略/空白时记录为 system。缺省浏览器为 Sincerely，profile 为命名配置 default。任务名默认使用“流程名-北京时间-六位标识”。

任务计划列表将最近一次执行状态与计划并列展示；`QUEUED` 使用中文“待运行”，不将立即任务静态显示为“已提交”。计划行操作提供最近执行的详情、日志和活动执行取消入口。计划列展示绑定版本号与统一执行时间，不单列 Cron、原定时间、下次触发或最近执行摘要。计划及执行状态在页面可见期间定时刷新。执行日志详情按 `afterSeq/nextCursor/hasMore` 进行服务端游标分页。

### 10.1 流程创建

```http
POST /api/v1/processes/with-version
?username=%E9%99%B6%E6%A3%AE
Content-Type: multipart/form-data
```

操作者用户名以 URL query 参数 `username` 传输，API 解码后将 Unicode 原文保存为操作者快照。

请求包含 `package` ZIP。服务端解压到临时目录、读取 `rpa.yaml`、核对入口和 lock 文件、校验参数/可选结果 Schema，上传 COS 后在一个业务流程中写入流程和首版本。响应返回流程、版本、制品哈希和参数 Schema。任何校验、COS 或数据库失败都不留下可见空流程。

### 10.2 Claim

```json
{
  "execution": {
    "id": "01JEXEC...",
    "planId": "01JPLAN...",
    "processVersionId": "01JVERSION...",
    "status": "QUEUED",
    "cancelRequested": false,
    "inputSnapshot": {"excelPath": "rpa-file://01JINPUT..."}
  },
  "lease": {"token": "opaque-agent-token", "generation": 3, "until": "2026-11-05T01:00:00Z"},
  "artifact": {"downloadUrl": "/api/v1/process-versions/01JVERSION.../artifact", "sha256": "..."},
  "manifest": {"code": "demo", "version": "1.0.0", "runtime": {"entrypoint": "src/main.py"}},
  "parameters": {"excelPath": "rpa-file://01JINPUT..."},
  "inputFiles": [],
  "resultEnabled": false,
  "resultSchema": null,
  "browser": {"type": "chrome", "headless": false}
}
```

Claim 响应的 `status` 为 `RUNNING`；Agent 在 `Popen` 成功后调用 status 接口上报 `RUNNING`，该请求为幂等确认。claim 已在服务端原子标记执行开始，不返回未绑定流程版本的动态解析结果。

### 10.3 日志和完成

日志批量请求：

```json
{
  "agentId": "01JAGENT...",
  "leaseToken": "opaque-agent-token",
  "leaseGeneration": 3,
  "entries": [{
    "eventId": "01JLOG...",
    "eventTime": "2026-11-05T01:00:12.345Z",
    "logSource": "PROCESS",
    "level": "INFO",
    "event": "product.submitted",
    "message": "商品已提交",
    "fields": {"row": 12}
  }]
}
```

完成请求：

```json
{
  "agentId": "01JAGENT...",
  "leaseToken": "opaque-agent-token",
  "leaseGeneration": 3,
  "status": "SUCCEEDED",
  "exitCode": 0,
  "output": null,
  "errorCode": null,
  "errorMessage": null
}
```

日志 API 返回 `accepted` 和 `acknowledgedEventIds`；Agent 仅删除确认的本地记录。完成 API 返回执行 ID 和最终状态。无效租约、非法状态、日志冲突和参数错误都返回稳定 `code`，Web 使用统一中文错误映射。

常用错误码：

| 错误码 | 触发条件 | 处理 |
|---|---|---|
| `PACKAGE_REQUIRED` | 旧流程创建接口未提交包 | 使用 `processes/with-version` 或 CLI `create` |
| `PACKAGE_INVALID` | ZIP 路径、manifest、入口或 lock 不合法 | 修改流程包后重新校验 |
| `VERSION_UNAVAILABLE` | 计划固定版本已停用或不存在 | 启用版本、编辑计划或新建计划 |
| `TASK_PLAN_VERSION_CHANGED` | 预览版本与创建时最新版本不同 | 刷新版本和参数后重新提交 |
| `PARAMETERS_INVALID` | 入参不符合固定版本 Schema | 按 details 中的字段路径修正 |
| `LEASE_INVALID` / `LEASE_FENCED` | token、generation 或租约已过期 | 停止写入，查询执行状态；不重启未知状态的业务流程 |
| `PROCESS_EXIT_NONZERO` | 子进程返回非零退出码 | 查看 PROCESS/PLATFORM 日志和退出上下文 |
| `INPUT_FILE_*` | Excel 引用下载、内容、大小或哈希失败 | 执行为 FAILED，修正文件或重新上传 |
| `RESULT_SCHEMA_INVALID` | 显式结果采集时输出不符合 Schema | 修正流程结果文件；状态保持 FAILED |
| `AGENT_LEASE_EXPIRED` | 运行中的 Agent 心跳/租约失效 | 结果未知，不自动重跑，人工确认后再建执行 |

## 11. Web 页面

- 外壳固定 Sider + Header + Content；标题、说明、主要新增动作在 Header 右侧，内容区承载统计、筛选和表格。
- 三个 RPA 菜单入口：流程 `/processes`、任务计划 `/task-plans`、Agent 机器 `/agents`。执行记录通过任务计划里的详情和日志操作访问。
- 流程列表按版本派生启用状态；编辑/详情/删除。流程详情呈现版本信息与版本管理，并从当前流程创建任务。
- 从流程详情发起创建任务时流程固定为当前流程，不能再选择其他流程。
- 计划创建显示触发类型分段控件、指定 Agent、Chrome/Sincerely 与 headless 运行设置、版本信息和动态参数表单；一次性与 Cron 字段按类型显隐。
- 任务计划执行详情展示五种状态、Agent、创建/开始/结束时间、错误信息和日志；对非终态执行提供取消。日志列表使用服务端游标分页。
- Agent 页可生成绑定码，展示在线/心跳/能力并暂停接收、恢复接收或撤销。
- Modal 按钮显式中文；错误通过稳定错误码中文映射并用统一 message toast 展示。

## 12. 配置与运行环境

- API 运行时数据库、COS、Scheduler 和连接池配置从 Nacos YAML 读取；Kubernetes 注入 Nacos 地址、namespace、group、data ID 和认证 Secret。
- 开发、测试、预发布、生产统一 COS；真实密钥不提交代码。`artifact_prefix`、`execution_prefix` 是 COS object key 前缀，当前 `artifacts/`、`executions/` 保持不变。
- 单元测试显式设 `RPA_CONFIG_SOURCE=env` 并使用隔离 SQLite；真实 MySQL/COS 测试须显式启用 Nacos/live 标记。
- 所有平台/API 时间存 UTC，Web 固定按 `Asia/Shanghai` 展示和解释用户输入。

### Nacos YAML 配置

```yaml
database:
  host: mysql.example.internal
  port: 3306
  name: rpa_platform
  username: rpa_platform
  password: ${secret-ref}
  pool_size: 10
  max_overflow: 20
  pool_recycle_seconds: 1800
storage:
  provider: cos
  region: ap-guangzhou
  bucket: rpa-platform-prod
  endpoint: https://cos.ap-guangzhou.myqcloud.com
  artifact_prefix: artifacts/
  execution_prefix: executions/
  signed_url_expire_seconds: 900
  secret_id: ${secret-ref}
  secret_key: ${secret-ref}
scheduler:
  enabled: true
  poll_seconds: 10
  lease_seconds: 30
```

`artifact_prefix` 和 `execution_prefix` 只是 COS object key 前缀，不是本地目录或 Bucket 名称。保持 `artifacts/`、`executions/` 即可；只有同一 Bucket 需要多系统隔离时才增加项目/环境前缀。API、Agent 和 CLI 不读取提交到仓库的真实密钥。

### 环境约束

| 环境 | 数据库 | 对象存储 | 配置来源 | 允许的本地替代 |
|---|---|---|---|---|
| 单元测试 | 隔离 SQLite | 测试替身 | `RPA_CONFIG_SOURCE=env` | 仅测试 fixture |
| 开发/联调 | 配置的 MySQL/MariaDB | 腾讯云 COS | Nacos | 不回退 LocalStorage |
| 生产 | 配置的 MySQL/MariaDB | 腾讯云 COS | Nacos | 不允许本地存储 |

Kubernetes 只注入 Nacos server address、namespace、group、data ID 和认证 Secret。数据库迁移由 API 发布/运维脚本显式执行到 Nacos 指向的数据库；应用启动不通过 `create_all` 替代正式迁移。

## 13. 测试与验收边界

- **API**：包校验/发布、固定版本、参数 Schema、三类触发、幂等、claim/租约 fencing、五状态迁移、取消、过期租约、Excel 上传下载、日志和审计。
- **本机 Agent**：绑定和 DPAPI、单实例生命周期、loopback API、心跳/claim、环境隔离、真实 Python 子进程 stdout/stderr、日志/完成缓存恢复、取消、结果和附件。
- **Web**：四路由、流程详情创建固定流程任务、Schema 动态表单、Excel 上传、触发类型切换、在线 Agent 管控、日志筛选和错误展示。
- **构建**：运行 API、Agent、Web 测试和 Web TypeScript/Vite 构建。真实 COS/MySQL 是 opt-in 集成验证，不能由 SQLite 单测替代。
- **端到端**：上传流程版本 → 生成绑定码并绑定本机 → 创建立即任务 → Agent 心跳在线并领取 → 子进程执行 → 页面看到状态、日志和可选结果。
- 浏览器自动化实际业务验收、生产 ingress 部署和崩溃 watchdog 属部署/运行验收，不能仅凭本地子进程端到端测试宣称完成。

### 最小验收顺序

1. 在 Nacos 配置 MySQL/COS/Scheduler，运行迁移 `007` 至 `011`，确认重复运行不报错。
2. 用 CLI `validate` 校验一个流程目录；用 `create --package <目录>` 创建并发布首版本。
3. Web Agent 页面生成绑定码；在目标机器执行 `rpa-agent bind`，随后 `rpa-agent run`，确认 Web 显示 ONLINE。
4. 从流程详情创建一个 `IMMEDIATE` 任务，填写流程 Schema 要求的最少入参；确认计划固定版本和指定 Agent。
5. 查看 Agent claim 后执行立即为 `RUNNING`；本机下载制品、准备 venv、启动子进程期间均保持 `RUNNING`。
6. 在 Web 执行详情查看 `PLATFORM` 和 `PROCESS` 日志，确认 stdout/stderr 持续进入服务端并可按来源筛选。
7. 检查退出码为零的执行为 `SUCCEEDED`；非零、准备失败、租约失效和取消分别产生 `FAILED`/`CANCELLED` 及稳定错误码。
8. 断开网络后恢复 Agent，确认 SQLite outbox 补传日志/完成记录，不重复插入 eventId 或覆盖旧终态。
9. 创建 `SCHEDULED` 与 `CRON` 计划，验证北京时间转换、`FIRE_ONCE` 和 `SKIP`。
10. 运行 API、Agent、Web 测试和 Web 构建；真实 COS/MySQL 集成测试单独用 live 标记执行。



## 店铺固定路由与共享Profile实施（2026-12-03）

新增能力按[实施契约](26-shop-profile-implementation.md)及[开发测试任务](../plans/2026-12-03-shop-profile-development-test-tasks.md)逐项交付。originType来自上游店铺目录；Web配置策略，同店跨流程/同机独立RPA共用受管理Profile。GET /api/v1/shops及SHOP_DIRECTORY_NOT_CONFIGURED、SHOP_DIRECTORY_UNAVAILABLE见实施契约。绑定/Profile/账号配置、迁移和浏览器接入仍按测试状态实施，旧流程/计划不自动改写。


### 桌面设备配置恢复（2026-12-03）
桌面设置提供修改配置/重新绑定入口，支持更换中心地址和 Agent 名称并输入新绑定码，成功后显示中心新签发的 ID。Web 撤销设备后桌面显示已撤销并引导重新绑定。绑定限空闲期，失败保留原身份；单循环心跳切换凭据并忽略旧响应，新指纹避开旧设备唯一约束。


## 店铺账号管理入口补充（2026-12-07）

Web新增独立菜单“店铺账号管理”（`/shops`），集中维护店铺登录配置、固定Agent绑定和共享Profile；机器人页面只管理机器。店铺目录仍由上游接口提供，不新增本地店铺主数据。目录加载失败必须展示中文错误及重试入口，未配置与合法空列表分开展示；Nacos `shop_directory` 未配置时不会产生店铺选项。流程详情仍保留任务分配策略，其他API、数据库及执行身份契约不变。

2026-12-08 店铺登录密码统一通过店铺账号管理页面录入并存为数据库Fernet密文；Nacos只提供服务端加解密密钥，不放店铺密码values。credentialRef API字段及数据库列由迁移016移除；普通管理读取仍只返回hasPassword，租约校验后才向执行Agent提供密码。

016执行前需核验旧credential_ref非空数为0；迁移器会保护性拒绝有引用数据的数据库，旧015脚本不修改。


## 店铺登录配置交互优化（2026-12-07）

店铺账号管理以全部权威店铺列表为入口，展示登录配置摘要，按方式填写并从已有短信通道中选择；未绑定店铺可配置，已配置不表示已登录。新增只读GET /api/v1/shop-login-configs，保存沿用既有接口；机器绑定、任务及数据库结构不变。


## 登录方式精简与展示手机号（2026-12-07）

店铺Web只支持人工登录及账号密码；账号密码的选填手机号仅用于管理查看，不参与自动短信登录或修改第三方绑定。旧SMS记录保留，用户编辑时明确选择新方式。

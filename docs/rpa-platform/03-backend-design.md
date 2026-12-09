# 03. 服务端详细设计

当前结果策略（2026-11-03）：outputs.enabled 缺省 false，包校验只在 true 时读取 Schema。inspect/version/claim 使用 resultEnabled 表示开关，关闭时结果 Schema 为 null。完成入库只在版本显式 true 时保留 output，非零退出不能报告 SUCCEEDED；取消/失联/结果契约失败等维持对应原因。日志采集不受开关影响。

## 1. 模块结构

```text
server/
  app/api/                 # HTTP、WebSocket、SSE adapters
  app/modules/
    identity/              # 用户、角色、租户、Token
    process_catalog/       # 流程、版本、发布
    task_planning/         # 计划、Cron、版本策略
    scheduling/            # 生成执行、Agent 路由
    execution/             # 租约、状态、取消、结果
    agent_registry/        # 注册、心跳、能力、更新
    observability/         # 日志、事件、附件
    otp/                   # 队列、消息、等待、消费
    artifact_store/        # COS adapter
    audit/                 # 审计
    notification/          # 告警
  app/workers/
  migrations/
```

每个模块提供一个小而稳定的应用接口，数据库、Redis、COS 作为内部 adapter。模块之间通过明确命令和领域事件交互，不直接跨模块修改表。

## 2. 流程管理模块

### MVP 当前规则

- 正式流程创建使用"流程元数据 + 首个版本 ZIP"一体化接口；服务端在流程可见前完成包校验、COS 上传和版本入库。
- 流程状态根据是否存在 `PUBLISHED` 版本派生。版本只有 `PUBLISHED`、`RETIRED`，版本状态编辑会同步更新流程状态。
- 删除最后一个版本时删除流程；流程和版本操作写审计。
- 旧 JSON `POST /processes` 仅作为兼容的底层测试/迁移入口，Web 不调用。

### 功能

- 创建、编辑和删除流程；流程状态由可用版本派生。
- 上传版本、解析 manifest、校验 ZIP、Schema、lock 文件。
- 运行 smoke test 结果登记、审核、发布、停用。
- 生成 `published_sequence`。
- 发布前检查 `LATEST_PUBLISHED` 计划参数兼容性。

### 发布流程

下图是完整平台目标态流程；MVP 不创建草稿/审核状态，实际流程为"元数据+首个 ZIP -> 校验 -> COS -> `PUBLISHED`"。

```mermaid
flowchart TD
    A[提交流程元数据和首个 ZIP] --> B[申请 COS 上传授权]
    B --> C[客户端直传 COS]
    C --> D[提交 object key + SHA256]
    D --> E{服务端校验}
    E -->|失败| F[回滚流程和 COS 对象]
    E -->|成功| G[运行 smoke test]
    G -->|失败| F
    G -->|成功| H[REVIEWING]
    H --> I{审批}
    I -->|通过| J[事务分配 published_sequence]
    J --> K[PUBLISHED]
    K --> L[预检最新版本计划]
```

ZIP 校验：大小限制、路径穿越、符号链接、重复文件、manifest 唯一、入口存在、lock 存在、禁止可执行二进制白名单外文件。

发布已有流程的新版本时，每个上传请求写独立 COS key，并继续由数据库唯一约束拒绝重复版本号。已知事务失败时只清理该请求的对象，已发布版本按记录中的 key 下载。

## 3. 任务计划模块

完整平台支持 `FIXED/LATEST_PUBLISHED` 两种策略；当前 MVP 创建计划时统一解析并固定当时最新的 `PUBLISHED` 版本，后续发布新版本不改变已有计划绑定。

### 触发类型

- `IMMEDIATE`：创建计划后同步创建一次执行。
- `CRON`：按 Cron 和 IANA 时区触发。
- 后续可扩展 `API`、`EVENT`，首期不实现。

### 生成任务执行

```mermaid
flowchart TD
    A[计划触发] --> B{计划启用且在有效期?}
    B -->|否| Z[结束]
    B -->|是| C{版本策略}
    C -->|FIXED| D[读取 fixed version]
    C -->|LATEST| E[锁定读取最新 published_sequence]
    D --> F{版本可用?}
    E --> F
    F -->|否| G[返回 VERSION_UNAVAILABLE 错误码]
    F -->|是| H[按解析 Schema 校验参数]
    H -->|失败| I[返回 PARAMETERS_INVALID 错误码]
    H -->|成功| J[固化版本/参数/浏览器/计划快照]
    J --> K[创建 QUEUED execution]
    K --> L[发布 Agent 唤醒事件]
```

定时幂等键为 `plan_id + scheduled_fire_time`。Scheduler 多实例争抢时依赖数据库唯一约束，不依赖单机锁。

## 4. Agent 路由

### 客户端安装包分发

Android OTP APK 与桌面机器人 EXE/MSI 作为不可变对象写入 COS 的共享 `artifact_prefix`，分别使用 `android-otp/` 和 `desktop-agent/` 目录。发布流程先上传按版本和 SHA-256 命名的包，再写 `latest.json`；API 从清单返回文件元数据和下载路由，不泄露 COS key。下载时重新校验字节数和 SHA-256。APK 发布入口为 `apps/android-otp/scripts/publish-cos.py`。

### 指定 Agent

只路由给 `agent_id`。离线、浏览器能力不满足、Agent 禁止领取时保留排队并记录 `queue_reason`。管理员可重派单次执行，但不修改计划。

### 自动选择

硬过滤：租户、授权、在线、心跳新鲜、用户会话、OS/架构、Agent 最低版本、浏览器、标签、磁盘和禁用状态。

评分示例：

```text
score = predicted_wait_seconds * 10
      + cpu_percent * 0.2
      + memory_percent * 0.1
      + environment_cache_miss_penalty
      + version_upgrade_penalty
```

分数最低者优先。路由只是候选，Agent 领取后仍执行本地串并行闸门。

## 5. 执行与租约

### 状态机

```mermaid
stateDiagram-v2
    [*] --> QUEUED
    QUEUED --> RUNNING: Agent claim 成功
    RUNNING --> SUCCEEDED
    RUNNING --> FAILED
    QUEUED --> CANCELLED
    RUNNING --> FAILED: 租约过期
    RUNNING --> CANCELLED: 收到取消并终止
```

领取事务使用数据库行锁和条件更新原子取得任务、递增 lease_generation、保存租约，并将执行状态在同一事务中更新为 RUNNING。续租、日志、状态和完成都校验 Agent、token hash、generation 与租约截止时间。

Agent claim 成功即将状态改为 `RUNNING`，租约标识当前执行所有权；本机下载、venv 准备和流程子进程运行都保持 `RUNNING`。准备/启动失败转为 `FAILED` 并记录错误与 `PLATFORM` 日志。已领取租约过期转为 `FAILED/AGENT_LEASE_EXPIRED`，不回队列、不自动重放。取消由 `cancel_requested_at` 标记，Agent 终止执行后确认 `CANCELLED`。

## 6. 日志与附件

MVP 执行日志以 `apps/api/migrations/007_rpa_mvp_schema.sql` + `008_execution_log_reliability.sql` 为准：Agent 用 HTTP 批量上报 eventId，服务端幂等写入，Web 按 seq 游标轮询。SSE 和按 attempt 分区为后续目标态设计，不属于当前 MVP。

- MVP 批量日志最大 100 条或 512KB。
- `(execution_id, seq)` 为展示序号；`(execution_id, event_id)` 为重传幂等键。
- 服务端响应 `acknowledgedEventIds`，只有确认的本地缓存日志可删除。
- MVP Web 使用 HTTP `afterSeq/nextCursor` 轮询分页；SSE 是后续目标态。
- MVP 热日志写 MySQL；COS 日志归档和保留清理为后续任务。
- 截图、HTML 和下载文件直传 COS，服务端只保存 metadata。

## 7. OTP 模块

Windows Agent 不调用 OTP 模块。调用者只有 Android OTP Agent、Web 管理端的脱敏查询、脚本进程中的 `rpa_sdk`。

```mermaid
flowchart LR
    Android[Android Agent] -->|写消息| Ingest[OTP Ingest]
    SDK[rpa_sdk] -->|创建等待| Wait[OTP Wait]
    Ingest --> Match[Matcher]
    Wait --> Match
    Match --> Repo[(MySQL)]
    Match --> Notify[(Redis Notify)]
    SDK -->|长轮询| Wait
    SDK -->|原子消费| Consume[OTP Consume]
    Consume --> Repo
```

匹配条件为租户、队列、关联键、`received_after`、未消费和未过期。消费事务锁定消息并核对 wait owner。验证码明文解密只发生在消费响应构建期间。

### OTP 单手机号多队列改造（本期已实施，MySQL live 已验证、真机待验证）

本期 D01–D09 全部采纳评审稿推荐方案。后端承担互斥核心，App 只负责多规则管理与短信路由。

**手机号级 Session 互斥**

- 服务端从 channel 读取手机号并规范化，锁键不由客户端提供。创建 Session 时在同一数据库事务中占用手机号活动锁、写入 Session 并维护现有 channel 约束；使用数据库唯一约束解决并发抢占，不做"先查空再无约束插入"。
- 同一规范化手机号在当前平台范围内最多一个活动 Session；不同手机号并行，不同 queue、不同 device 不绕过互斥。同手机号竞争返回 `409 / PHONE_BUSY`，同 channel 的 `CHANNEL_BUSY` 保留兼容；事务失败不留半完成 Session 或孤立锁。
- 创建 Session 支持可选 `requestId` 幂等键：同 channel 且同 `requestId` 的活动 Session 直接复用，避免网络响应丢失后重复申请占用；未提供 `requestId` 时按普通申请处理（同 channel 仍返回 `CHANNEL_BUSY`）。

**Session 关闭、消费与超时**

- `timeoutSeconds` 传入 Repository，校验范围并存储服务端 `expires_at`；消费前校验 Session 未关闭且未到期，不只依赖 SDK 计时。
- 成功消费、关闭、到期回收在事务内更新 Session 并释放锁；释放必须匹配持有者 `session_id`，重复关闭幂等，旧 Session 的延迟关闭不得删除新 Session 的手机号锁或 channel 锁。
- 服务端到期清理与新申请竞争时原子处理已过期占用；客户端崩溃由服务端到期恢复，不依赖 `finally` 执行。

**Channel 生命周期与消息校验**

- 提供设备所属 channel 的列表和详情，支持 App 配置恢复；提供更新／停用／退役能力，有消息或历史 Session 的 channel 优先逻辑退役并保留历史关联。每次操作校验设备归属与 channel 退役状态（`otp_queue.enabled` 目前恒为启用，暂未参与校验）。
- 活动 Session 存在时禁止改变手机号或队列归属：`PATCH` 不接受手机号/`queueId`，规则字段省略时保持原值；queueId 归属不原地随意切换。
- 创建设备 channel 时校验队列存在，不再静默自动建队列（旧管理端兼容接口 `POST /otp/channels` 保留自动建队列，仅用于测试／迁移）；上报与规则更新接口拒绝已退役 channel，上报接口拒绝跨设备写入。
- 同一幂等键重试核对 channel 和请求内容；不同请求复用同一键报冲突，不返回另一个 channel 的成功结果。明确短信接收时间、服务端入队时间与 Session 时间窗口的关系。

**本期边界**

设备—队列授权体系、加密 outbox + WorkManager、Redis 手机号短锁、同一短信投递多个队列、codeRegex 参与路由均不属于本期实现事实。

## 8. 认证与授权

- Web 用户：OIDC 或账号密码，access token 15 分钟，refresh token 轮换。
- Windows Agent：一次性绑定码换设备证书/Token，可撤销。
- Android：设备绑定 Token，只允许写授权队列。
- `rpa_sdk`：执行 Token，scope 包含执行 ID、日志、进度、附件和授权 OTP 队列；有效期不超过任务最大时长并可随任务取消撤销。

RBAC 在路由层和应用模块双重校验。对象访问始终带 `tenant_id`，数据库查询不得省略租户条件。

## 9. 后台 Worker

| Worker | 周期/触发 | 作用 |
|---|---|---|
| Cron scanner | 10 秒 | 找出到期计划并生成执行 |
| Lease reaper | 10 秒 | 已领取任务租约过期后标记 `FAILED`；排队且未领取任务不受影响 |
| Offline detector | 15 秒 | 根据心跳更新 Agent 在线状态 |
| Log archiver | 每小时 | 合并 NDJSON 上传 COS |
| OTP expirer | 30 秒 | 标记过期消息和 wait |
| Retention cleaner | 每日 | 按策略清理数据库和 COS |
| Notification worker | 事件触发 | 失败、离线和配置错误通知 |

## 10. 后端验收

- 多 Scheduler/API 实例不会重复生成或领取任务。
- 过期 lease 的旧 Agent 无法提交日志和结果。
- `LATEST_PUBLISHED` 在触发时固化版本并重校验参数。
- 自动 Agent 只选择满足硬条件的在线设备。
- OTP 并发消费只有一个执行成功。
- 所有敏感操作产生审计事件和 `trace_id`。


## 中文用户名传输修复（2026-11-03）

RPA 写接口统一读取 X-Username-UTF8 并严格执行 UTF-8 百分号解码一次；优先于旧 X-Username。非法百分号/UTF-8 返回 422 / USERNAME_ENCODING_INVALID；空白用户名为 422 / USERNAME_REQUIRED。legacy X-Username 不解码。


## 从流程创建任务与入参校验（2026-11-03）

流程列表和流程详情提供"创建任务"，禁用流程禁止创建。复用任务计划页面的创建弹窗，并预选流程；主菜单仍保持四个。
创建时读取最新 PUBLISHED 版本的 parameterSchema，展示版本号、必填标记、中文说明、默认值。基础类型使用表单控件；对象/数组使用 JSON 编辑。服务端按最终绑定版本再次校验 JSON Schema（required/type/enum/范围/嵌套等），失败时不写入计划或执行，返回 422 PARAMETERS_INVALID 和 details（path/message）。Schema 无效返回 PARAMETER_SCHEMA_INVALID。
客户端提交 expectedVersionId，服务端在创建事务中选择最新 PUBLISHED；若预览版本已变化，返回 409 TASK_PLAN_VERSION_CHANGED，要求重载并核对参数。创建成功固定绑定版本，后续发布不改变该计划。
立即一次性任务使用 IMMEDIATE，创建后只生成一次执行；周期定时任务使用 CRON，Cron 必填并校验，固定北京时间，展示下次触发时间。一次性任务不展示暂停/恢复周期调度操作。参数文件路径指向执行 Agent 机器，平台不验证本机文件存在。
用户已确认：一次性任务可立即执行（IMMEDIATE）或指定时间执行一次（SCHEDULED）；周期任务使用 CRON。SCHEDULED 使用 scheduledAt（必须带时区且晚于当前时间），前端按北京时间解释所选时间，后端转 UTC 存储 scheduled_at DATETIME(6)。非 SCHEDULED 禁止 scheduledAt；非 CRON 禁止 cronExpression。Scheduler 到期只生成一次执行，并原子完成已触发状态/next_fire_at 清空，暂停与恢复保留原定时间，已触发后禁止恢复。任务列表展示中文类型、原定时间、下次触发时间；创建后版本固定。数据库迁移 009 扩展类型枚举、增加 scheduled_at 中文描述并更新 CHECK，保留无外键及索引规范。


## 带类型参数与 Excel 输入（2026-11-03）

参数使用 JSON Schema 标准类型 string/integer/number/boolean/object/array，properties 的命名字段须声明 type（或 $ref/组合 Schema）。Excel 字段定义为 type:string + format:excel，不使用非标准 type:excel；Web 显示类型并提供上传控件，仍兼容手填 Agent 本地路径。旧已发布版本的 string excelPath 视为 Excel 字段，保留原版本快照不改写。
上传链路：Web multipart POST /api/v1/task-input-files（processId、expectedVersionId、parameterName、file）；校验真实 XLSX/XLS 工作簿、扩展名、20 MiB 限制后上传 COS，保存 task_input_file 元数据，返回 reference=rpa-file://ID。计划/执行参数快照保存引用字符串，服务端核对文件所属版本、参数名和上传用户名，不接收任意 COS key/URL；定时任务重复使用相同不可变文件。
Agent claim 返回 inputFiles 元数据；下载使用 POST /api/v1/executions/{executionId}/input-files/{fileId}/download，携带 agentId/leaseToken/leaseGeneration。服务器校验当前租约及执行快照实际引用该文件。Agent 下载并核对 SHA-256/字节数，保存到本次执行 input-files 目录；仅运行 input.json 将引用替换为绝对本地路径，数据库快照仍保留引用。失败记录 FAILED、错误码及 PLATFORM 日志，业务脚本不启动。
COS 使用原 execution_prefix 下的 inputs/{id}/file.xlsx 或 file.xls；新增 task_input_file 表，26 位应用 ID、UTC DATETIME(6)、中文 COMMENT、无物理外键，长度超过 64 的列不建立索引。上传/删除写审计；已绑定计划的输入文件保留，禁止删除；未使用文件可由同一上传用户删除，Web 取消/替换草稿时清理。
原流程仍以 excelPath 本地路径读取 Excel，无需理解 COS 或文件引用。新增/上传版本先验证参数类型；原已发布版本不批量重写。所有日期和展示时区按北京时间。

`input_files.py` 校验 JSON Schema 参数定义及 Excel 工作簿；Web 上传写 COS 和 `task_input_file`，对象键在 `execution_prefix/inputs/`。输入下载接口在每次请求中校验 execution 租约、文件引用与 SHA-256；不得让 Web 或 Agent 指定任意对象键。取消/替换只能清理未被计划/执行引用的上传文件。


## 任务参数表单与平台执行模式（2026-11-04）

任务执行来源通过 Agent 设置 `RPA_EXECUTION_SOURCE=platform` 传给子进程。PDD 在平台来源下固定使用正式 publish 动作，忽略客户端业务 mode；本地 CLI 在无此标记时允许 validate/prepare/publish 开发参数，缺省 validate。发布模式不是任务可编辑参数。


## 流程创建任务表单精简（2026-11-04）

Agent 启动平台领取的流程时设置 `RPA_EXECUTION_SOURCE=platform`。PDD entrypoint 按该来源固定 mode=publish，客户端参数中的 mode 不得覆盖。没有平台来源标记的本地开发运行保留 mode=validate 默认及显式 validate/prepare/publish。



## Agent 在线状态与租约恢复（2026-11-04）

Agent 默认每 5 秒在 run_cycle 起始处向中心发送心跳。`agent_device.status` 是最后一次上报状态，不代表实时在线；有效在线以 `last_seen_at` 距服务端 UTC 当前时间不超过 30 秒计算。Agent 列表 API 返回过期 ONLINE 为 OFFLINE，领取接口也必须拒绝过期心跳，避免孤儿 Agent 接新任务。Web Agent 页面每 5 秒刷新机器列表。

Tauri Agent 运行于当前登录 Windows 用户交互会话，以支持可见浏览器自动化；不是 Session 0 服务。自动启动复选框写入当前用户 Run 项，启动 watchdog 监护桌面进程；异常退出后自动重启，正常退出则停止。用户登出或关机后停止心跳。

Agent claim 时即将执行转为 RUNNING。Scheduler/claim 检查过期租约时，将该执行转为 FAILED/AGENT_LEASE_EXPIRED 并释放租约，不自动重放；平台日志记录领取者和回收原因。

桌面 Agent 自动启动使用当前用户 Run 项；开启后启动 watchdog 监护桌面进程，异常退出后自动重启，正常退出则停止。服务端租约负责识别失联执行，Agent 重启后不重放已 claim 任务。


## 执行状态最小集合（2026-11-04）

当前状态为 `PENDING_ASSIGNMENT`、`QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELLED`。无指定 Agent 的 SVC 新执行为 `PENDING_ASSIGNMENT`；Scheduler 从在线、有效心跳、允许接收且空闲的 Agent 中选负载最低者，绑定计划与执行后转 `QUEUED`。暂无可用 Agent 时保持待分配。claim 成功时置 `RUNNING` 并写 `started_at`。下载、venv 和流程启动失败均置 `FAILED`。领取后租约过期置 `FAILED/AGENT_LEASE_EXPIRED`，不重新排队。取消请求由 `cancel_requested_at` 表达，确认停止后置 `CANCELLED`。
已领取执行租约/心跳过期转为 FAILED/AGENT_LEASE_EXPIRED 并清除租约，不回队列；版本不可用通过错误响应表示，不是执行状态。
当前数据库/API/Agent/Web 执行状态为 `PENDING_ASSIGNMENT`、`QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELLED`。Migration 012 增加待分配状态并将 `task_plan.agent_id` 改为可空。

Agent 操作日志 V1 读写均由网关验证 Basic。FastAPI 查询覆盖全部来源，写入使用固定来源 `mcp` 并执行事件及关联证据校验。详见 [Agent 操作日志 V1](25-agent-operation-log-v1.md)。


## SDK OTP 占用等待统一封装（2026-12-02）

`rpa-sdk` 新增 `OtpClient.acquire()`：先成功申请 Session，再进入上下文执行发送验证码；仅对 PHONE_BUSY/CHANNEL_BUSY 按间隔重试，提供总等待预算、取消回调及异常清理。原 open_session 保持立即返回占用错误；服务端依旧负责手机号/channel 互斥、Session到期和消费释放，不增加服务端排队。详细接口及HTTP超时边界见 07-rpa-sdk-and-script-contract.md 第6节。本次无Web页面、数据库字段或HTTP契约变更；原有Session接口沿用。


## 店铺固定路由与共享Profile实施（2026-12-03）

新增能力按[实施契约](26-shop-profile-implementation.md)及[开发测试任务](../plans/2026-12-03-shop-profile-development-test-tasks.md)逐项交付。originType来自上游店铺目录；Web配置策略，同店跨流程/同机独立RPA共用受管理Profile。GET /api/v1/shops及SHOP_DIRECTORY_NOT_CONFIGURED、SHOP_DIRECTORY_UNAVAILABLE见实施契约。绑定/Profile/账号配置、迁移和浏览器接入仍按测试状态实施，旧流程/计划不自动改写。


## Scheduler 抢锁修正（2026-12-07）

每个调度循环在启动时生成稳定的进程实例身份（主机名、PID、随机 UUID，长度不超过现有 owner_id 的 128 字符）。条件更新 scheduler_lock 后仅 rowcount=1 视为获得资格；首次建锁仅将 MySQL 重复键错误 1062 作为本轮未获得资格处理；异常先退出外层事务完成回滚，再返回 False。无需 savepoint 或冲突后的查询，SQLite 重复键及其他错误继续抛出。

2026-12-07 的修正仅覆盖实例身份与抢锁判断，沿用 30 秒租期和轮询间隔。长轮次续租与失锁停止的后续进展见下一节。

## Scheduler 独立续租设计（2026-12-08，已确认、待实现）

本节保留完整设计讨论结论：任务 01 已实现独立续租与显式失锁后的协作停止；任务 02 的本地有效期保护仍待实现。标题保留作为既有引用锚点，不能据此将完整方案视为已交付。

实施拆分：任务 01 采用 run_once 封装抢锁、独立续租、tick 及续租收尾；同步执行 tick，独立线程使用独立数据库连接续租。finally 设置结束事件并等待在途续租退出后，本轮才返回；正常运行中的下一轮不会与旧续租交叠。本次不扩展应用关闭策略。

### 问题与目标

领导租约过期不会使旧实例正在运行的 tick 自动结束。当一轮正常调度超过 30 秒时，其他实例可以取得领导权，导致并发调度。本期通过独立续租覆盖正常长耗时轮次，并在续租失败时协作停止后续调度。

### 已确认方案

- 租期保持 30 秒，每隔 10 秒续租一次，本次先采用内部固定值。
- 续租使用独立线程和数据库连接，不依赖同步 tick 所在的执行线程或被其阻塞的事件循环。
- 续租使用条件更新：锁仍属于当前 owner，且原租约尚未过期；仅实际更新一行视为成功。已过期的锁必须重新竞争，不能用续租恢复领导资格。
- 一次续租失败（返回未成功或数据库请求异常）即设置本轮共享停止标记，本轮不重试续租。数据库短暂抖动也可能中断本轮，接受因此产生的调度延迟。
- tick 在阶段切换、处理下一计划、创建执行及推进下次触发时间前检查标记，发现失锁就返回；不会强制终止线程。
- 后续任务 02（待实现）：数据库请求迟迟未返回时，使用从获取或续租请求开始计时的保守本地有效期，并以单调时钟判断是否耗尽；耗尽后在检查点停止后续调度，不能依赖续租请求返回后才停止。当前任务 01 尚不能覆盖续租一直阻塞的情形。
- 已开始的数据库事务允许完成。停止响应速度取决于到达下一个检查点所需的时间；已阻塞的操作需要等其返回或超时。
- 本轮结束后，下一轮才重新竞争领导权，同一实例内不重叠运行新旧轮次。

### 范围边界

本期不保证进程长时间暂停后恢复时的严格互斥，不加入事务内领导权 fencing，不改造 CRON 创建执行与推进下次时间的事务结构；保留现有执行唯一约束。失锁时已经开始的事务仍可能在新领导接管后提交，这是已接受的边界。

实例关闭或重启时的退出策略暂不讨论，本节未确认等待线程退出、等待时限或强制结束策略。正常运行中收到续租失败后的停止机制，与应用关闭策略分开记录。

本次没有 Web 页面、HTTP API、数据库字段或外部配置契约变更。任务 01 已补充长轮次持续续租、竞争实例不能接管、错误持有者或过期租约不能续租、续租失败停止后续计划、在途事务允许完成和续租收尾的测试；本地有效期耗尽测试由任务 02 交付。
## 店铺登录配置交互优化（2026-12-07）

新增GET /api/v1/shop-login-configs，以单次查询返回已持久化配置的originType/loginMethod/revision/hasPassword摘要；不读取上游、不返回密码、账号、手机号、通道ID或密文。Web关联权威目录，无摘要表示未配置；摘要读取失败显示“状态未知”，不冒充未配置。密码统一由Web录入后Fernet加密保存数据库，运行时仅由有效执行租约解密交给对应Agent；Nacos只保存加密密钥，不配置密码values。保存沿用既有用户名、业务状态、revision CAS与审计。

2026-12-08凭据路径收敛：PUT密码以外的credentialRef字段由额外字段校验拒绝；旧数据库引用列由016有条件移除，非空时迁移停止。


## 登录方式精简与展示手机号（2026-12-07）

继续沿用现有loginPhone字段保存展示手机号，管理GET回显。PASSWORD执行上下文loginPhone返回空字符串、otpChannelId返回null，账号密码继续传递。SMS历史兼容保留；无新API、错误码、迁移或第三方绑定调用。

# 00. 统一术语与跨端契约

执行状态与业务结果独立（2026-11-03）：TaskExecution 始终记录退出码、执行状态和日志；outputSnapshot 可选。版本 manifest 的 outputs.enabled 缺省 false，关闭时不要求 Schema/结果文件，显式 true 时才采集并校验。取消/失联等控制状态优先于普通退出码。

## 1. 领域对象

> **MVP 状态覆盖规则**：本节中的目标态状态机不覆盖当前 MVP 实现。当前流程没有独立启停状态，状态由版本派生；流程版本只有 `PUBLISHED`、`RETIRED`。

| 对象 | 定义 | 生命周期 |
|---|---|---|
| 流程 Process | 一个可发布、可执行的业务自动化能力，例如“抖音处方审核” | 存在 `PUBLISHED` 版本为启动，否则为禁用 |
| 流程版本 Process Version | 流程的不可变脚本制品、依赖锁文件、入口、参数 Schema 和执行属性 | `PUBLISHED <-> RETIRED` |
| 任务计划 Task Plan | 由用户生产的执行计划，包含版本策略、参数、浏览器、Agent 策略和触发方式 | `DRAFT -> ENABLED -> PAUSED -> DISABLED` |
| 任务执行 Task Execution | 一次实际执行，包含触发计划、解析后的版本、Agent、状态、日志和结果 | `QUEUED -> ... -> SUCCEEDED/FAILED/...` |
| Windows Agent | 已绑定的一台可执行桌面流程的设备实例 | `PENDING -> ONLINE -> OFFLINE -> REVOKED` |
| 机器人管理 | Web 中 Windows Agent 管理页的产品名称；接口和数据模型仍使用 Agent | 路由保持 `/agents` |
| 客户端安装包 | Web 中查看和下载 Android OTP APK、桌面机器人 EXE/MSI 的页面 | `/downloads`；版本清单由 API 从 COS 提供 |
| OTP 队列 | Android 上报验证码、流程 SDK 读取验证码的逻辑队列 | `ACTIVE -> DISABLED` |
| OTP 消息 | 一条加密保存、可关联、可过期、只能消费一次的验证码消息 | `AVAILABLE -> RESERVED -> CONSUMED/EXPIRED` |
| OTP 通道 Channel | 一个手机号在一个 queue 上的一套短信匹配规则，归属一台 Android 设备；一个手机号可有多个 channel | 启用 -> 停用/退役 |
| 手机号活动占用 | 规范化手机号在同一时刻最多一个有效活动 Session 的占用记录 | 占用 -> 释放/到期回收 |

## 2. 对象关系

```mermaid
erDiagram
    PROCESS ||--o{ PROCESS_VERSION : has
    PROCESS ||--o{ TASK_PLAN : schedules
    PROCESS_VERSION ||--o{ TASK_PLAN : selected_by
    TASK_PLAN ||--o{ TASK_EXECUTION : produces
    PROCESS_VERSION ||--o{ TASK_EXECUTION : resolved_to
    AGENT_DEVICE ||--o{ TASK_EXECUTION : runs
    TASK_EXECUTION ||--o{ EXECUTION_LOG : emits
    TASK_EXECUTION ||--o{ EXECUTION_ARTIFACT : owns
    OTP_QUEUE ||--o{ OTP_MESSAGE : contains
    OTP_QUEUE ||--o{ OTP_CHANNEL : groups
    OTP_CHANNEL ||--o{ OTP_MESSAGE : receives
    OTP_CHANNEL ||--o| OTP_SESSION : holds
    OTP_SESSION ||--o| ACTIVE_PHONE_SESSION : occupies
```

## 3. 版本策略

> **MVP 解释**：虽然保留 `LATEST_PUBLISHED` 名称用于兼容完整平台契约，但当前 MVP 在创建计划时解析一次最新 `PUBLISHED` 版本并写入 `task_plan.process_version_id`；之后不动态跟随新版本。

### `FIXED`

计划保存固定的 `process_version_id`。版本发布或后续新版本不会影响计划。若固定版本已停用，不自动改用其他版本；触发端返回 `VERSION_UNAVAILABLE` 错误码，不创建新的执行状态。

### `LATEST_PUBLISHED`

计划只保存 `process_id`。每次生成执行时，在同一数据库事务中选择 `published_sequence` 最大且状态为 `PUBLISHED` 的版本，然后保存 `resolved_version_id`、版本号、制品 SHA-256 和 Schema 版本。历史执行永远不重解析。

## 4. 执行模式

| 模式 | 适用 | Agent 规则 |
|---|---|---|
| `SERIAL` | 键盘、鼠标、前台窗口、共享浏览器 profile、无法并发的业务 | Agent 空闲时独占；运行期间阻塞同 Agent 其他任务 |
| `PARALLEL` | 无桌面交互或具有独立 profile 的后台流程 | 受 Agent 资源槽和版本 `parallel_limit_per_agent` 限制，可与其他并行任务同时运行 |

Agent 队列采用“优先级降序、入队时间升序”。串行任务成为队首后，后到并行任务不能插队。

## 5. 状态约束

- 服务端只接受合法状态迁移；客户端不能直接把 `QUEUED` 改为 `SUCCEEDED`。
- 每次状态变化保存 `from_status`、`to_status`、原因、操作者和时间。
- `lease_generation` 和 `lease_token` 是执行写操作的 fencing 条件。
- 所有客户端请求必须包含 `request_id` 或等价幂等键。
- 历史执行不依赖当前流程、版本、计划的可用状态；详情页必须能展示当时快照。

## 6. 时间与 ID

- **Scheduler 领导租约**：一个调度实例在有限有效期内发起平台调度的资格，与 Agent 执行租约不同。独立续租方案的实施状态及已接受边界见 [后端设计](03-backend-design.md#scheduler-独立续租设计2026-12-08已确认待实现)。

- 数据库存储 UTC `DATETIME(6)`，连接初始化固定 `time_zone='+00:00'`，Web 根据用户时区展示。
- MVP 业务时区固定为 `Asia/Shanghai`，数据库不保存 timezone 字段。
- 主键使用 ULID，兼顾全局唯一和时间排序。
- 日志序号从每个 `execution_id + attempt` 的 1 开始递增。

## 7. 敏感数据

密码、Cookie、Token、验证码和手机号属于敏感字段。默认策略：服务端信封加密，Web 脱敏展示，日志过滤，COS 独立前缀和最小权限，OTP 明文只存在 `rpa_sdk` 调用期间的进程内存。


## OTP 单手机号多队列改造（本期目标，2026-11-23）

本期已评审通过、本期已实施（MySQL live 已验证、真机待验证）。核心语义变更如下，D01–D09 全部采纳评审稿推荐方案。

- 手机号与 channel：一个手机号可配置多个 channel，每个 channel 只对应一个 queue 和一套匹配规则，不引入 `queue_ids` 数组；同一手机号同一队列首版只保留一个有效 channel。
- 串行范围：同一规范化手机号在当前平台范围内最多一个有效活动 Session，不附加 `queueId`、`channelId` 或 `deviceId`；不同手机号并行，不同队列不绕过同手机号互斥。锁键由服务端从 channel 读取手机号并规范化，客户端不提供。
- 竞争与释放：流程先创建 Session 成功后再触发发送验证码；手机号竞争立即返回 `409 / PHONE_BUSY`，不长时间排队。成功消费短信、显式关闭或服务端 Session 到期时释放；同 channel／同手机号的过期占用会在新申请事务内原子回收；释放必须匹配持有者 `session_id`，重复关闭与重复退役幂等，旧 Session 不得误删新 Session 的锁。创建 Session 可用可选 `requestId` 做请求级幂等复用。
- 短信路由：同一短信按实际接收卡槽筛选全部启用规则，零命中忽略、单命中上报、多条命中记录冲突且不上报；首版不支持短信扇出。服务端为 channel 配置事实来源，App 保存卡槽映射与配置缓存。
- 规则事实来源与授权：服务端保存 channel 配置并提供列表、详情、更新、停用／退役；设备—队列授权体系与多队列能力分开评审，不列为前置条件。
- 目标态边界：手机号锁不阻止人工或外部系统发送短信，也不能识别上一轮迟到的验证码；“消费后释放”不等于“业务登录成功后释放”。加密 outbox + WorkManager、Redis 手机号短锁、同一短信投递多个队列、codeRegex 参与路由均为后续扩展或待确认项，不属于本期已实现事实。


## 拼多多非药商品流程（2026-09-18）

新增独立流程包 `processes/pdd-non-drug-sale`，使用 DrissionPage 接入 Agent 的 CDP 浏览器。输入为 Excel 路径及明确的售价规则；一行商品对应一个单规格商品。按商品名搜索分类、选择弹窗首项、等待分类加载、选择精确品牌，再填写图片、标题、库存、价格、规格编码并提交。完整契约见 [13-pdd-non-drug-sale.md](13-pdd-non-drug-sale.md)。本次不变更平台 Web、后端 API、数据库或表结构。SDK 本地运行能力现包含 OTP、控制台日志与浏览器直启；日志 JSON/text 均只写 stdout，Agent 的结构化上报和附件上报属于后续扩展。


## SDK 本地运行更新（2026-09-20）

以 [14-sdk-local-runtime.md](14-sdk-local-runtime.md) 为本地运行、控制台日志与浏览器启动的现行契约。PDD 1.1.0 使用 SDK 本地直启，无需 RPA_BROWSER_SPEC_FILE。控制台日志包含系统/业务分类与商品上下文；结果改为 logOutput=console 和 executionId。旧文中的日志文件及强制 CDP 配置仅描述 1.0.0。平台托管、日志补报为后续扩展；本次 Web、HTTP API 与数据库表结构不变。


## 中文用户名传输修复（2026-11-03）

操作者用户名是 Unicode 原文快照；HTTP 传输采用 X-Username-UTF8 的 UTF-8 百分号编码，解码一次；数据库/JSON/Web 均使用原文。旧 X-Username 保持原值兼容，不自动百分号解码。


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
原流程仍以 excelPath 本地路径读取 Excel，无需理解 COS 或文件引用。新增/上传版本先验证参数类型；原已发布版本不批量重写。所有日期和展示时区按北京时间。



## Agent 在线状态与租约恢复（2026-11-04）

Agent 默认每 5 秒在 run_cycle 起始处向中心发送心跳。`agent_device.status` 是最后一次上报状态，不代表实时在线；有效在线以 `last_seen_at` 距服务端 UTC 当前时间不超过 30 秒计算。Agent 列表 API 返回过期 ONLINE 为 OFFLINE，领取接口也必须拒绝过期心跳，避免孤儿 Agent 接新任务。Web Agent 页面每 5 秒刷新机器列表。

Tauri Agent 运行于当前登录 Windows 用户交互会话，以支持可见浏览器自动化；不是 Session 0 服务。自动启动复选框写入当前用户 Run 项，启动 watchdog 监护桌面进程；异常退出后自动重启，正常退出则停止。用户登出或关机后停止心跳。

Agent claim 成功即进入 `RUNNING`；已领取租约过期转 `FAILED/AGENT_LEASE_EXPIRED`，不重新排队、不自动重领。只有未领取的 `QUEUED` 执行可以再次 claim。claim 和回收写 `PLATFORM` 日志。

桌面 Agent 自动启动使用当前用户 Run 项；开启后启动 watchdog 监护桌面进程，异常退出后自动重启，正常退出则停止。服务端租约负责识别失联执行，Agent 重启后不重放已 claim 任务。


## 执行状态最小集合（2026-11-04）

TaskExecution.status 使用 `PENDING_ASSIGNMENT`、`QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELLED`。无指定 Agent 的 SVC 执行初始为 `PENDING_ASSIGNMENT`；Scheduler 选定在线、心跳有效、允许接收且空闲的 Agent 后绑定任务并转为 `QUEUED`。无可用 Agent 时保持待分配。Agent claim 成功即转 `RUNNING`，本机输入、制品及 venv 准备阶段也属于运行阶段。claim 后准备/启动失败转为 `FAILED` 并写 `PLATFORM` 日志。已领取租约过期转 `FAILED/AGENT_LEASE_EXPIRED`，不回队列、不自动重放。取消通过 `cancel_requested_at` 表达，Agent 停止执行后确认为 `CANCELLED`。
已领取执行租约/心跳过期转为 FAILED/AGENT_LEASE_EXPIRED 并清除租约，不回队列；版本不可用通过错误响应表示，不是执行状态。
当前数据库/API/Agent/Web 执行状态统一为 `PENDING_ASSIGNMENT`、`QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELLED`。Migration 012 增加待分配状态并允许计划暂不绑定 Agent；Migration 011 归并历史状态。

Agent 操作日志 V1 的 GET 和 POST 统一使用网关 Basic。GET 可读取所有来源，POST 使用固定写入来源 `mcp`。上线前须验收防直连。详见 [Agent 操作日志 V1](25-agent-operation-log-v1.md)。


## SDK OTP 占用等待统一封装（2026-12-02）

`rpa-sdk` 新增 `OtpClient.acquire()`：先成功申请 Session，再进入上下文执行发送验证码；仅对 PHONE_BUSY/CHANNEL_BUSY 按间隔重试，提供总等待预算、取消回调及异常清理。原 open_session 保持立即返回占用错误；服务端依旧负责手机号/channel 互斥、Session到期和消费释放，不增加服务端排队。详细接口及HTTP超时边界见 07-rpa-sdk-and-script-contract.md 第6节。本次无Web页面、数据库字段或HTTP契约变更；原有Session接口沿用。


## 店铺固定路由与共享Profile实施（2026-12-03）

新增能力按[实施契约](26-shop-profile-implementation.md)及[开发测试任务](../plans/2026-12-03-shop-profile-development-test-tasks.md)逐项交付。originType来自上游店铺目录；Web配置策略，同店跨流程/同机独立RPA共用受管理Profile。GET /api/v1/shops及SHOP_DIRECTORY_NOT_CONFIGURED、SHOP_DIRECTORY_UNAVAILABLE见实施契约。绑定/Profile/账号配置、迁移和浏览器接入仍按测试状态实施，旧流程/计划不自动改写。


### 桌面重新绑定（2026-12-03）
设备 ID 是中心签发的绑定身份。桌面修改中心地址、名称后通过新绑定码创建新的 ID；新身份使用新指纹，旧机器人记录和历史执行保持原身份。REVOKED 表示当前设备凭据失效，桌面保留配置并提供重新绑定。


## 店铺账号管理入口补充（2026-12-07）

Web新增独立菜单“店铺账号管理”（`/shops`），集中维护店铺登录配置、固定Agent绑定和共享Profile；机器人页面只管理机器。店铺目录仍由上游接口提供，不新增本地店铺主数据。目录加载失败必须展示中文错误及重试入口，未配置与合法空列表分开展示；Nacos `shop_directory` 未配置时不会产生店铺选项。流程详情仍保留任务分配策略，其他API、数据库及执行身份契约不变。

2026-12-08 凭据写入契约收敛：店铺密码仅由页面录入并Fernet加密存入数据库；Nacos只保存`shop_credentials.encryption_key`，不提供`values`密码字典；登录配置API移除`credentialRef`。历史015不可修改，016在无旧引用数据时删除credential_ref列。


## 店铺登录配置交互优化（2026-12-07）

店铺登录“已配置”仅表示已保存配置（revision > 0），不是已登录或登录有效；未保存配置为“未配置”。人工登录、账号密码、短信验证码是配置方式，与机器绑定及Profile身份独立。


## 登录方式精简与展示手机号（2026-12-07）

店铺Web登录方式仅人工登录、账号密码。账号密码的手机号是选填展示资料，不创建/修改第三方绑定，不作为短信登录或通道配置。

## 机器人解绑、重绑和删除

解绑保留机器人 ID 并作废凭证，内部状态 REVOKED 显示为“已解绑”。专用重绑码恢复指定 ID，普通绑定码创建新 ID。删除后管理列表移除该记录，历史执行仍引用原 ID。

## 店铺任务领取异常隔离

店铺执行在领取前可因店铺校验失败从 QUEUED 直接转 FAILED，未取得租约。

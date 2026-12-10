# 01. 总体架构、C4 与部署设计

> **当前口径（2026-11-11）**：当前 MVP 的运行边界和流程闭环以 [当前 MVP 完整设计](当前rpa平台mvp设计.md) 为准。Windows Agent 使用 Tauri 2 + Rust 桌面客户端和 Rust 管理/执行核心；Python 仅运行流程业务代码。

结果采集补充（2026-11-03）：所有执行都采集 stdout/stderr 并记录退出码/终态；业务结果按不可变版本 manifest.outputs.enabled 选配，默认关闭。Schema 和 outputSnapshot 沿用可空列，只有显式开启才要求 Schema 和实际输出。中心 API claim 返回 resultEnabled，Agent 按开关采集，中心完成接口再次按绑定版本过滤结果；无需新建数据库列。

## 1. 架构目标

当前 MVP 以“流程必须有首个可发布版本”为流程目录边界。流程启动状态由 `process_version.status` 派生，不设置独立人工启停链路；版本状态变化和最后版本删除由服务端事务同步维护流程状态。

系统要解决五个核心问题：可发布、可调度、可隔离、可观测、可恢复。控制面管理期望状态，执行面负责真实桌面动作。服务端不远程注入 Windows 进程，Agent 主动领取任务，适配内网和 NAT。

## 2. C4 Context

```mermaid
flowchart LR
    User["运营/管理员"] --> Web["RPA Web Console"]
    Dev["流程开发者"] --> Web
    AndroidUser["Android 设备管理员"] --> Android["Android OTP Agent"]
    Web --> Server["RPA Platform Server"]
    Android --> Server
    Agent["Windows Tauri Agent"] --> Server
    Server --> COS["腾讯云 COS"]
    Server --> DB["MySQL 8.0"]
    Server --> Redis["Redis"]
    Agent --> Script["流程 Python 进程"]
    Script --> Server
```

外部系统包括浏览器、业务网站、短信系统和腾讯云 COS。平台不把业务网站账号密码下发到 Web 浏览器；凭据只在创建任务时加密保存并按授权发给指定执行。

## 3. C4 Container

```mermaid
flowchart TB
    subgraph Platform["RPA Platform"]
        WebUI["React Web\n流程、计划、任务、日志"]
        API["API Server\nFastAPI + SQLAlchemy"]
        Scheduler["Scheduler\n计划触发、版本解析、Agent选择"]
        Worker["Worker\n归档、通知、超时、清理"]
        Realtime["Realtime Gateway\nWebSocket/SSE"]
        SDK["rpa_sdk contract\n运行时客户端"]
    end
    Agent["Tauri Agent\nRust Supervisor"]
    Android["Android OTP Agent"]
    DB[(MySQL 8.0)]
    Redis[(Redis)]
    COS[(Tencent COS)]
    WebUI --> API
    WebUI --> Realtime
    API --> DB
    API --> Redis
    API --> COS
    Scheduler --> DB
    Scheduler --> Redis
    Worker --> DB
    Worker --> COS
    Agent --> API
    Agent --> COS
    SDK --> API
    Android --> API
    Realtime --> Redis
```

## 4. C4 Component：调度中心

```mermaid
flowchart LR
    Plan["Plan Trigger"] --> Resolver["Version Resolver"]
    Resolver --> Validator["Parameter Validator"]
    Validator --> Router["Agent Router"]
    Router --> Lease["Lease/Claim Repository"]
    Lease --> Notify["Wakeup Publisher"]
    Router --> Gate["Concurrency Policy"]
    Gate --> Lease
```

- `Version Resolver` 实现 `FIXED/LATEST_PUBLISHED`。
- `Parameter Validator` 使用解析版本的 Schema 校验快照。
- `Agent Router` 处理指定 Agent 或自动 Agent。
- `Concurrency Policy` 只产生候选分配；最终准入由 Agent 本地闸门再次确认。

## 5. 部署拓扑

```mermaid
flowchart TB
    LB["HTTPS Load Balancer"] --> API1["API 1"]
    LB --> API2["API 2"]
    API1 --> DBPrimary[(MySQL Primary)]
    API2 --> DBPrimary
    DBPrimary --> DBReplica[(Read Replica)]
    API1 --> RedisCluster[(Redis)]
    API2 --> RedisCluster
    API1 --> COS[(Tencent COS)]
    API2 --> COS
    Worker1["Worker 1"] --> RedisCluster
    Worker2["Worker 2"] --> RedisCluster
    AgentA["Windows Agent"] --> LB
    AndroidA["Android OTP"] --> LB
```

首期可以单机部署 API、Worker、MySQL、Redis；生产环境建议 API 至少两个实例，Worker 至少两个实例，MySQL 开启全量备份和 binlog，COS 开启版本和生命周期策略。

## 6. 关键时序：从计划到执行

```mermaid
sequenceDiagram
    actor U as 用户
    participant W as React Web
    participant API as API Server
    participant S as Scheduler
    participant A as Tauri Agent
    participant C as COS
    participant P as Python Process
    U->>W: 保存任务计划
    W->>API: POST /task-plans
    API->>S: 立即触发或注册 Cron
    S->>S: 解析版本策略并校验参数
    S->>API: 创建 QUEUED execution
    A->>API: claim 能力匹配任务
    API-->>A: lease + 制品下载授权
    A->>C: 下载并校验流程包
    A->>A: 创建/复用独立 venv
    A->>P: 启动入口脚本
    P->>A: rpa_sdk 日志/进度/附件（本机通道）
    P->>API: rpa_sdk OTP 等待/消费（直接 HTTPS）
    P-->>A: 退出码和结果文件
    A->>API: complete execution
    API-->>W: SSE 推送状态和日志
```

## 7. 非功能指标

| 指标 | MVP 目标 | 生产目标 |
|---|---:|---:|
| API 可用性 | 99.5% | 99.9% |
| 任务领取延迟 | P95 < 5 秒 | P95 < 2 秒 |
| 日志可见延迟 | P95 < 5 秒 | P95 < 2 秒 |
| 状态写入幂等 | 100% | 100% |
| OTP 匹配错误 | 0 次串码 | 0 次串码 |
| 任务历史可追溯 | 90 天 | 按租户策略长期归档 |

## 8. 架构决策

1. 模块化单体优先，只有日志吞吐或组织边界需要时才拆模块。
2. MySQL 是任务、执行、OTP 状态事实源；Redis 只做队列和通知。当前 OTP 活动 Session 使用独立锁表的 `channel_id` 主键约束；本期改造后增加规范化手机号占用表，作为手机号级互斥的最终事实源（见文末改造章节，本期已实施，MySQL live 已验证、真机待验证）。
3. COS 保存大对象，不在数据库保存脚本 ZIP、截图和完整归档日志。
4. WebSocket/SSE 只是实时体验通道，任务正确性依靠 HTTPS 查询和幂等写入。
5. Agent 和 SDK 分工明确：Agent 管进程，SDK 管脚本运行时协议。


## 拼多多非药商品流程（2026-09-18）

新增独立流程包 `processes/pdd-non-drug-sale`，使用 DrissionPage 接入 Agent 的 CDP 浏览器。输入为 Excel 路径及明确的售价规则；一行商品对应一个单规格商品。按商品名搜索分类、选择弹窗首项、等待分类加载、选择精确品牌，再填写图片、标题、库存、价格、规格编码并提交。完整契约见 [13-pdd-non-drug-sale.md](13-pdd-non-drug-sale.md)。本次不变更平台 Web、后端 API、数据库或表结构。SDK 本地运行能力现包含 OTP、控制台日志与浏览器直启；日志 JSON/text 均只写 stdout，Agent 的结构化上报和附件上报属于后续扩展。


## SDK 本地运行更新（2026-09-20）

以 [14-sdk-local-runtime.md](14-sdk-local-runtime.md) 为本地运行、控制台日志与浏览器启动的现行契约。PDD 1.1.0 使用 SDK 本地直启，无需 RPA_BROWSER_SPEC_FILE。控制台日志包含系统/业务分类与商品上下文；结果改为 logOutput=console 和 executionId。旧文中的日志文件及强制 CDP 配置仅描述 1.0.0。平台托管、日志补报为后续扩展；本次 Web、HTTP API 与数据库表结构不变。


## 中文用户名传输修复（2026-11-03）

CLI/Web 在请求边界编码 Unicode 用户名，API 使用统一依赖解码后交给业务层；Repository 保存用户名原文。编码处理不下沉到数据库或 Agent。


## 从流程创建任务与入参校验（2026-11-03）

流程列表和流程详情提供“创建任务”，禁用流程禁止创建。复用任务计划页面的创建弹窗，并预选流程；主菜单仍保持四个。

客户端安装包独立存放在共享 `artifact_prefix` 下：Android OTP 使用 `android-otp/<version>/<sha256>/<filename>`，桌面机器人使用 `desktop-agent/<version>/<sha256>/<filename>`；各自的 `latest.json` 发布清单仅在包上传成功后更新。Web `/downloads` 展示说明、版本、校验和及下载入口。Web `/agents` 的菜单和页面名称为“机器人管理”，后端资源仍称 Agent。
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

Agent claim 成功即进入 RUNNING；Scheduler 检查已领取执行的过期租约后转为 FAILED/AGENT_LEASE_EXPIRED，不回队列、不自动重放，并记录 PLATFORM 日志。

桌面 Agent 自动启动使用当前用户 Run 项；开启后启动 watchdog 监护桌面进程，异常退出后自动重启，正常退出则停止。服务端租约负责识别失联执行，Agent 重启后不重放已 claim 任务。


## 执行状态最小集合（2026-11-04）

执行状态包括 `PENDING_ASSIGNMENT`、`QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELLED`。SVC 未指定 Agent 时执行创建为 `PENDING_ASSIGNMENT`，Scheduler 为在线空闲 Agent 分配后转 `QUEUED`；Agent claim 成功后立即进入 `RUNNING`，本机准备与流程运行均属于运行阶段。已领取任务在准备失败或租约过期时转为 `FAILED`，不回队列。取消请求用 `cancel_requested_at` 表示，Agent 停止后置为 `CANCELLED`。
已领取执行租约/心跳过期转为 FAILED/AGENT_LEASE_EXPIRED 并清除租约，不回队列；版本不可用通过错误响应表示，不是执行状态。
当前数据库/API/Agent/Web 执行状态统一为 `PENDING_ASSIGNMENT`、`QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELLED`。Migration 012 增加待分配状态；Migration 011 归并历史状态。


## OTP 单手机号多队列改造（本期目标，2026-11-23）

> 已评审通过、本期已实施（MySQL live 已验证、真机待验证）。D01–D09 全部采纳评审稿推荐方案，详细契约见 [06-android-otp-design.md](06-android-otp-design.md) 第 11 节、[03-backend-design.md](03-backend-design.md) 与 [08-api-contracts.md](08-api-contracts.md)。

**架构变化**

- OTP 并发事实源由“channel 锁”扩展为“规范化手机号锁”：新增手机号活动占用表，数据库唯一约束负责最终互斥，Redis 短锁只减少冲突、不作为正确性保证。
- 一个手机号可配置多个 channel，每个 channel 仍单 queue、单套规则；串行约束升级为同一手机号在当前平台范围内最多一个活动 Session，不同手机号并行。
- 服务端从 channel 读取并规范化手机号生成锁键，客户端不提供；竞争返回 `409 / PHONE_BUSY`，不排队。
- Session 增加服务端到期时间，成功消费、显式关闭、到期回收在事务内更新 Session 并释放锁；释放匹配持有者 `session_id`，防止旧 Session 误删新锁。
- 数据流向不变：Android 上报短信 → Server 队列 → `rpa_sdk` 等待消费；短信路由与 Session 互斥是两个独立问题。

**非功能影响**

- OTP 匹配“0 次串码”目标在本期通过手机号级互斥进一步收敛，但锁只覆盖平台 Session 协议流程，不覆盖人工发送与迟到短信，验收描述不得扩大为“加锁即完全消除串码”。
- 本期不引入设备—队列授权体系、不实现短信扇出、不实现加密 outbox + WorkManager，均按后续扩展处理。

Agent 操作日志 V1 读写统一复用 RPA 网关 Basic 和路径转发。FastAPI 提供全来源查询、固定写入来源和流程关联校验。详见 [Agent 操作日志 V1](25-agent-operation-log-v1.md)。


## SDK OTP 占用等待统一封装（2026-12-02）

`rpa-sdk` 新增 `OtpClient.acquire()`：先成功申请 Session，再进入上下文执行发送验证码；仅对 PHONE_BUSY/CHANNEL_BUSY 按间隔重试，提供总等待预算、取消回调及异常清理。原 open_session 保持立即返回占用错误；服务端依旧负责手机号/channel 互斥、Session到期和消费释放，不增加服务端排队。详细接口及HTTP超时边界见 07-rpa-sdk-and-script-contract.md 第6节。本次无Web页面、数据库字段或HTTP契约变更；原有Session接口沿用。


## 店铺固定路由与共享Profile实施（2026-12-03）

新增能力按[实施契约](26-shop-profile-implementation.md)及[开发测试任务](../plans/2026-12-03-shop-profile-development-test-tasks.md)逐项交付。originType来自上游店铺目录；Web配置策略，同店跨流程/同机独立RPA共用受管理Profile。GET /api/v1/shops及SHOP_DIRECTORY_NOT_CONFIGURED、SHOP_DIRECTORY_UNAVAILABLE见实施契约。绑定/Profile/账号配置、迁移和浏览器接入仍按测试状态实施，旧流程/计划不自动改写。


### 桌面设备身份恢复（2026-12-03）
Tauri 设置支持空闲时修改配置并重新绑定。单个轮询循环读取当前凭据，过滤旧身份响应；绑定期间阻止领取，成功后持久化并切换新身份，失败保留原配置。Web 撤销后的 AGENT_TOKEN_INVALID 引导重新绑定，沿用既有中心绑定与心跳接口。


## 调度实例互斥边界（2026-12-07）

2026-12-08 任务 01 已实现：独立线程每 10 秒续租 30 秒领导租约，覆盖正常长耗时轮次；续租失败后在检查点停止后续调度，已开始事务允许完成。正常轮次结束时等待在途续租退出后才能进入下一轮。本地有效期保护为待实现的任务 02，事务内 fencing 和长时间暂停恢复的严格互斥仍为后续扩展。完整方案与范围边界见 [后端设计](03-backend-design.md#scheduler-独立续租设计2026-12-08已确认待实现)。

Scheduler 使用每个运行实例独立且稳定的 owner_id，依据数据库条件更新的实际影响行数判定抢锁成功；首次建锁仅在 MySQL 重复键错误 1062 时于事务回滚后跳过本轮，其他错误继续抛出。续租必须匹配 owner 且原租约未过期；续租请求一直阻塞时的有效期保护尚未实现。
## 店铺管理入口补充（2026-12-07）

Web新增独立菜单“店铺管理”（`/shops`），集中维护店铺登录配置、固定Agent绑定和共享Profile；机器人页面只管理机器。店铺目录仍由上游接口提供，不新增本地店铺主数据。目录加载失败必须展示中文错误及重试入口，未配置与合法空列表分开展示；Nacos `shop_directory` 未配置时不会产生店铺选项。流程详情仍保留任务分配策略，其他API、数据库及执行身份契约不变。

2026-12-08 店铺登录密码统一由授权页面录入，API使用Nacos Fernet密钥加密并写入MySQL；执行时仅按有效Agent租约解密下发。Nacos不再维护店铺密码values，也不通过credentialRef引用外部密码。


## 店铺登录配置交互优化（2026-12-07）

Web以权威店铺目录为主表，批量读取登录配置摘要并关联机器绑定，未绑定店铺同样可配置。新增只读摘要接口避免逐店请求；配置保存继续使用既有PUT及CAS，不改变任务创建、路由、Profile和租约。


## 登录方式精简与展示手机号（2026-12-07）

店铺Web移除SMS选择和OTP通道读取；账号密码保存loginPhone供管理查看。执行上下文PASSWORD不下发loginPhone/otpChannelId，防止展示手机号被SDK映射为自动登录参数。历史SMS记录保留，不自动改写。


## SDK OTP 占用等待统一封装（2026-12-02）

`rpa-sdk` 新增 `OtpClient.acquire()`：先成功申请 Session，再进入上下文执行发送验证码；仅对 PHONE_BUSY/CHANNEL_BUSY 按间隔重试，提供总等待预算、取消回调及异常清理。原 open_session 保持立即返回占用错误；服务端依旧负责手机号/channel 互斥、Session到期和消费释放，不增加服务端排队。详细接口及HTTP超时边界见 07-rpa-sdk-and-script-contract.md 第6节。本次无Web页面、数据库字段或HTTP契约变更；原有Session接口沿用。


## 店铺固定路由与共享Profile实施（2026-12-03）

新增能力按[实施契约](26-shop-profile-implementation.md)及[开发测试任务](../plans/2026-12-03-shop-profile-development-test-tasks.md)逐项交付。originType来自上游店铺目录；Web配置策略，同店跨流程/同机独立RPA共用受管理Profile。GET /api/v1/shops及SHOP_DIRECTORY_NOT_CONFIGURED、SHOP_DIRECTORY_UNAVAILABLE见实施契约。绑定/Profile/账号配置、迁移和浏览器接入仍按测试状态实施，旧流程/计划不自动改写。


### 桌面设备身份恢复（2026-12-03）
Tauri 设置支持空闲时修改配置并重新绑定。单个轮询循环读取当前凭据，过滤旧身份响应；绑定期间阻止领取，成功后持久化并切换新身份，失败保留原配置。Web 撤销后的 AGENT_TOKEN_INVALID 引导重新绑定，沿用既有中心绑定与心跳接口。


## 店铺账号管理入口补充（2026-12-07）

Web新增独立菜单“店铺账号管理”（`/shops`），集中维护店铺登录配置、固定Agent绑定和共享Profile；机器人页面只管理机器。店铺目录仍由上游接口提供，不新增本地店铺主数据。目录加载失败必须展示中文错误及重试入口，未配置与合法空列表分开展示；Nacos `shop_directory` 未配置时不会产生店铺选项。流程详情仍保留任务分配策略，其他API、数据库及执行身份契约不变。

2026-12-08 店铺登录密码统一由授权页面录入，API使用Nacos Fernet密钥加密并写入MySQL；执行时仅按有效Agent租约解密下发。Nacos不再维护店铺密码values，也不通过credentialRef引用外部密码。


## 店铺登录配置交互优化（2026-12-07）

Web以权威店铺目录为主表，批量读取登录配置摘要并关联机器绑定，未绑定店铺同样可配置。新增只读摘要接口避免逐店请求；配置保存继续使用既有PUT及CAS，不改变任务创建、路由、Profile和租约。


## 登录方式精简与展示手机号（2026-12-07）

店铺Web移除SMS选择和OTP通道读取；账号密码保存loginPhone供管理查看。执行上下文PASSWORD不下发loginPhone/otpChannelId，防止展示手机号被SDK映射为自动登录参数。历史SMS记录保留，不自动改写。

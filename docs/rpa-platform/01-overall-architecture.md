# 01. 总体架构、C4 与部署设计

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
2. MySQL 是任务、执行、OTP 状态事实源；Redis 只做队列和通知。OTP 活动 Session 使用独立锁表的 `channel_id` 主键约束。
3. COS 保存大对象，不在数据库保存脚本 ZIP、截图和完整归档日志。
4. WebSocket/SSE 只是实时体验通道，任务正确性依靠 HTTPS 查询和幂等写入。
5. Agent 和 SDK 分工明确：Agent 管进程，SDK 管脚本运行时协议。


## 拼多多非药商品流程（2026-09-18）

新增独立流程包 `processes/pdd-non-drug-sale`，使用 DrissionPage 接入 Agent 的 CDP 浏览器。输入为 Excel 路径及明确的售价规则；一行商品对应一个单规格商品。按商品名搜索分类、选择弹窗首项、等待分类加载、选择精确品牌，再填写图片、标题、库存、价格、规格编码并提交。完整契约见 [13-pdd-non-drug-sale.md](13-pdd-non-drug-sale.md)。本次不变更平台 Web、后端 API、数据库或表结构。SDK 本地运行能力现包含 OTP、控制台日志与浏览器直启；日志 JSON/text 均只写 stdout，Agent 的结构化上报和附件上报属于后续扩展。


## SDK 本地运行更新（2026-09-20）

以 [14-sdk-local-runtime.md](14-sdk-local-runtime.md) 为本地运行、控制台日志与浏览器启动的现行契约。PDD 1.1.0 使用 SDK 本地直启，无需 RPA_BROWSER_SPEC_FILE。控制台日志包含系统/业务分类与商品上下文；结果改为 logOutput=console 和 executionId。旧文中的日志文件及强制 CDP 配置仅描述 1.0.0。平台托管、日志补报为后续扩展；本次 Web、HTTP API 与数据库表结构不变。

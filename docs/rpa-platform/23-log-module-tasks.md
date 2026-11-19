# 日志模块任务与测试记录（2026-10-30）

用户已确认测试边界：SDK 输出、真实子进程输出、缓存恢复、HTTP 日志接口、Web 交互。按任务逐个 RED → GREEN，通过后进入下一项。本期不新增脱敏，SDK 已有脱敏保持。

| 任务 | 内容 | 测试/门禁 | 状态 |
|---|---|---|---|
| T0 | 修复执行器测试基线 | 原有运行器和环境管理测试 | 已完成：12 passed |
| T1 | SDK 去掉 SYSTEM/BUSINESS | JSON/text 输出与旧参数兼容 | 已完成：SDK 26 passed |
| T2 | 输出规范化 | JSON/普通文本、来源强制 PROCESS、长行 | 已完成：2 passed |
| T3 | 持久日志队列 | 重开恢复、确认、容量、损坏记录 | 已完成：4 passed |
| T4 | API 幂等、校验、终态补报、分页 | HTTP 重试/冲突/租约/筛选/分页 | 已完成：API 72 passed, 1 skipped |
| T5 | 执行中采集、批量上报、恢复 | 真实进程运行中可见、断网重传 | 已完成：Agent 全套 18 passed |
| T6 | Web 日志组件 | 轮询、筛选、分页、错误状态 | 已完成：3 passed |
| T7 | 全套回归、证据和文档对齐 | API/Agent/SDK/Web/构建 | 已完成：API 72/1 skip，Agent 18，SDK 26，Web 11，build 成功；Nacos MySQL 迁移已执行并复核 |
| S0 | 常驻服务骨架和安装目录/单实例锁 | 新进程可单实例启动；退出/异常锁释放 | 已完成：Agent 21 passed；跨进程锁实测通过 |
| S1 | 本机 API 服务 | `GET /health`、机器状态/任务状态；默认绑定 `127.0.0.1`；不提供任意命令执行 | 已完成并由 run_service 组合：loopback host test passed |
| S2 | 首次绑定与凭证保存 | CLI/本机 API 接受中心 Web 生成的绑定码，兑换机器 token；DPAPI 保存；重复绑定/撤销测试 | 已完成：Agent tests 绑定/存储 3 passed；Windows DPAPI 往返通过 |
| S3 | 后台调度循环 | 独立于 HTTP 请求循环；心跳、状态更新、claim；在线/暂停/忙碌状态转换测试 | 已完成：heartbeat/claim supervisor 4 tests；Agent 全套 36 passed |
| S4 | Claim 到 RunSpec 转换 | 从中心 claim 响应解析流程/版本/Python/哈希/输入/浏览器并运行 | 已完成：真实 ZIP/子进程/日志/结果闭环测试；API claim 回传 resultSchema；API 73 passed, 1 skipped |
| S5 | 同一持久队列补传 | 服务启动时扫描未确认日志；原 eventId/lease 补报；结果完成重试与日志队列互不覆盖 | 已完成：API 73 passed, 1 skipped；Agent 36 passed |
| S6 | 命令行服务入口和登录自启 | `bind/run/status/install-autostart/remove-autostart`；Windows 用户交互会话启动 | 已完成基础服务：可安装 `rpa-agent`、绑定和DPAPI存储、服务+loopback API宿主、用户 Run 注册/移除；Agent 全套 46 passed |
| S7 | 本机服务联调验收 | 绑定→ONLINE→Web 建计划→领取→运行→日志→结果 | SQLite 闭环已通过；2026-11-02 Nacos 真实 MySQL/COS + DPAPI + uv venv + 本机 HTTP 执行服务闭环 1 passed；部署入口和业务浏览器验收独立进行 |
| S8 | 服务崩溃恢复和升级回滚 | 登录会话恢复、停止/崩溃、升级失败回滚 | 待执行 |
| S9 | COS 归档、保留清理 | 后续独立任务；归档校验、清理审计和故障恢复 | 待执行 |

## 本期契约

流程 stdout/stderr 的连续换行内容在 Agent 批次刷新时保留为多行 message；Web 消息单元按预格式显示换行，避免堆栈行被视觉拆散。

### 真实环境验证（2026-11-02）

S7 增加可重复执行的 opt-in live 用例：同时设置 `RPA_CONFIG_SOURCE=nacos`、`RPA_RUN_MYSQL_LIVE=1`、`RPA_RUN_AGENT_COS_LIVE=1` 才执行。通过真实 MySQL/COS、独立 DPAPI 凭据、uv venv、真实 HTTP 中心和本机执行服务验证上传包→绑定→立即计划→运行→增量日志→结果→幂等→运行附件→清理。用例的本机 API 实例禁用调度器，避免接管已有定时计划；不改变 Nacos 的 Scheduler 配置。不运行业务浏览器操作。本用例仅删除本次生成的精确资源 ID 与 COS key，不扫描或清理已有资源。

- API 使用 camelCase；兼容旧 log_source/event_time 字段。SDK category 兼容参数不再产生分类字段。
- 流程 stdout/stderr 一律 PROCESS；平台及执行服务监管事件 PLATFORM。SDK SYSTEM 不映射 PLATFORM。
- eventId（最长 64）是执行内稳定去重标识；seq 是服务端展示序号，eventTime 是 UTC 发生时间。重复 ID 相同内容确认，内容冲突返回 LOG_EVENT_CONFLICT。旧请求无 ID 可接收，但不保证重试去重。
- Rust Agent 的流程 stdout/stderr 必须通过真实子进程和中心 HTTP 日志接口验证为 `PROCESS`；每批 entries 不超过 100 条/512 KiB，只有收到本批 `acknowledgedEventIds` 后才能删除本地 outbox 记录。HTTP 失败时保留 outbox，并把稳定服务端错误码带入 Agent 诊断。
- 单条 message 最长 16000 字符，fields JSON 最多 32KiB，批次最多 100 条/512KiB；无本期新增脱敏。
- 写入前锁定执行行；所有平台事件经统一序号分配。SQLite 使用写事务串行化。
- 正常上报校验有效租约；完成后 24 小时内仅允许原 Agent+原 token hash+generation 补报日志，拒绝撤销设备/旧租约；不允许此通道修改状态或结果。
- 查询 limit 默认 100，最多 500，afterSeq 游标，来源/级别/关键词/时间筛选；返回 nextCursor/hasMore，兼容 snake_case 响应别名。
- 本地 SQLite 队列先提交再上报；明确确认 eventId 后再删除；满额停止接纳并抛出错误，不静默丢弃。
- 2026-11-11 架构决策：桌面 Agent 全面迁移到 Tauri 2 + Rust；Rust 负责 UI commands、生命周期、中心 API、调度/租约、执行监管、环境、浏览器发现和 spool。Python 仅保留为流程运行时。现有 Python Agent 是迁移对照，不再作为目标交付服务；Rust/Tauri 各模块需通过 Agent/API/Web 契约测试后再移除旧宿主。本机不再开放管理 HTTP API。
- 本机服务运行于专用 Windows 用户登录会话，供 RPA 控制可见 Chrome/Sincerely；不把桌面浏览器控制放在 Session 0 Windows Service。
- 上述 S0-S7 未实现前，现有 `LocalAgentRunner.run_once()` 只能由已有宿主调用单次执行，不能宣称机器可常驻绑定、在线或自动领任务。
- 本期不新增日志脱敏；SDK 现有脱敏逻辑维持。

## 数据变更（无物理外键）

execution_log 新增 event_id VARCHAR(64) NULL（旧记录为空），payload_hash CHAR(64) NULL（相同事件内容冲突检查）；唯一键 (execution_id,event_id)。现有日志来源列不变。迁移需覆盖已存在数据库，不只修改 CREATE TABLE。

```mermaid
erDiagram
  TASK_EXECUTION ||--o{ EXECUTION_LOG : contains
  EXECUTION_LOG {
    string execution_id PK
    bigint seq PK
    string event_id UK
    string payload_hash
    string log_source
    datetime event_time
    string level
    string message
    json fields_json
  }
```

## 无 UI 常驻执行服务的测试顺序

服务任务按下列顺序逐个执行：每个 Sx 先建立其公开边界测试并确认失败，再实现直至通过，记录结果后才开始 S(x+1)。

1. 单实例服务生命周期和退出清理。
2. 本机健康 API 的绑定地址、状态响应和拒绝危险管理操作。
3. 绑定码兑换、DPAPI 凭据读写、无效/过期/撤销凭证。
4. 真实调度循环的 heartbeat/claim/pause、睡眠退避与异常恢复。
5. claim 响应到实际 RunSpec 的端到端映射。
6. 重启后的日志/结果补传和幂等。
7. Windows 登录会话自启、安装/升级/回滚。
8. 模拟中心 API 的服务闭环，再接 Nacos API/MySQL/COS 环境验证。

当前 Rust/Tauri Agent 不开放本机管理 HTTP API；Rust 通过受限 Tauri commands 向 UI 提供状态和控制。本机服务 API 与中心平台 API 是两种不同 API：中心 API 管用户、流程、计划、调度和数据；Agent 主动 outbound HTTPS 注册/心跳/领取/上报，不由中心平台直接访问执行机。

## Rust/Tauri 全面迁移验收（2026-11-11）

下列任务替换旧 S0-S8 Python 服务交付。旧 Python 实现作为行为对照保留到每一项 Rust 验收通过；Python 流程解释器及 `rpa_sdk` 不迁移。

| 任务 | 内容 | 验收边界 | 状态 |
|---|---|---|---|
| R0 | Tauri 2 应用、React UI、Rust 状态与 commands | Windows 开发构建；禁止任意 shell command | 已完成首片：Tauri dev 窗口运行、Vite build、cargo check、cargo test 2 passed |
| R1 | 单实例、托盘、隐藏/退出策略、当前用户登录启动 | Windows 真实交互会话；运行任务时关闭窗口不杀任务 | 进行中：托盘/关闭隐藏/空闲退出和当前用户 Run + watchdog 登录/崩溃恢复已实现；单实例及带任务退出确认待补 |
| R2 | Rust HTTP client、绑定、Credential Manager/DPAPI、心跳/能力 | 复用现有 bind API 契约；无凭据不 claim | 进行中：绑定与心跳骨架 |
| R3 | claim、RunSpec 校验、lease renew、取消与终态处理 | 五种执行状态、lease fencing、取消整个进程树 | 进行中：Rust claim/续租/取消轮询/完成已接入；Windows Job Object 已接入并增加真实进程终止测试 |
| R4 | 制品/输入下载、SHA-256、安全 ZIP、Python runtime/uv/venv | 错误不启动流程；输入引用只在运行副本替换为本地路径 | 进行中：包/Excel 校验下载、安全解压、uv venv 与 lock 同步已接入 |
| R5 | Windows Job Object、stdout/stderr、日志 SQLite outbox、离线补报 | eventId 幂等、结果可选契约、崩溃恢复不重跑 | 进行中：Rust 真实子进程日志上报、超限日志字节分批、中心错误码透传、失败后无新输出重试测试通过；仍需真实断网/崩溃端到端验收 |
| R6 | 能力检测、状态/任务 UI、暂停领取、取消、诊断目录/缓存 | React 只能调用受限 Tauri commands；任务状态不伪造进度 | 进行中：状态/绑定界面、右上角设置页面、自启复选框和空闲缓存清理已实现；真实任务状态已接入，能力发现及完整 UI 取消确认待补 |
| R7 | 签名更新、空闲安装、失败回滚、NSIS/MSI 安装卸载 | Windows 签名构建与升级/回滚集成测试 | 待执行 |
| R8 | 端到端替换与旧宿主退出交付 | 绑定→ONLINE→claim→执行→日志/结果；Rust 通过后从安装文档移除 Python Agent | 待执行 |

迁移测试门禁：Rust 单元与 API mock 集成测试、Windows Tauri build、Agent API 闭环、Python 业务流程子进程实测、Web API/Agent/Web 全套回归。R8 完成前不得称 Rust Agent 全量替换完成，也不得从仓库删除 Python 参考实现。

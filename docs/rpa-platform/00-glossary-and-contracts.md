# 00. 统一术语与跨端契约

## 1. 领域对象

> **MVP 状态覆盖规则**：本节中的目标态状态机不覆盖当前 MVP 实现。当前流程没有独立启停状态，状态由版本派生；流程版本只有 `PUBLISHED`、`RETIRED`。

| 对象 | 定义 | 生命周期 |
|---|---|---|
| 流程 Process | 一个可发布、可执行的业务自动化能力，例如“抖音处方审核” | 存在 `PUBLISHED` 版本为启动，否则为禁用 |
| 流程版本 Process Version | 流程的不可变脚本制品、依赖锁文件、入口、参数 Schema 和执行属性 | `PUBLISHED <-> RETIRED` |
| 任务计划 Task Plan | 由用户生产的执行计划，包含版本策略、参数、浏览器、Agent 策略和触发方式 | `DRAFT -> ENABLED -> PAUSED -> DISABLED` |
| 任务执行 Task Execution | 一次实际执行，包含触发计划、解析后的版本、Agent、状态、日志和结果 | `QUEUED -> ... -> SUCCEEDED/FAILED/...` |
| Windows Agent | 已绑定的一台可执行桌面流程的设备实例 | `PENDING -> ONLINE -> OFFLINE -> REVOKED` |
| OTP 队列 | Android 上报验证码、流程 SDK 读取验证码的逻辑队列 | `ACTIVE -> DISABLED` |
| OTP 消息 | 一条加密保存、可关联、可过期、只能消费一次的验证码消息 | `AVAILABLE -> RESERVED -> CONSUMED/EXPIRED` |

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
```

## 3. 版本策略

> **MVP 解释**：虽然保留 `LATEST_PUBLISHED` 名称用于兼容完整平台契约，但当前 MVP 在创建计划时解析一次最新 `PUBLISHED` 版本并写入 `task_plan.process_version_id`；之后不动态跟随新版本。

### `FIXED`

计划保存 `fixed_version_id`。版本发布、停用或后续新版本不会影响计划。若指定版本被停用，下一次触发进入 `VERSION_UNAVAILABLE`，不自动改用其他版本。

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

- 数据库存储 UTC `DATETIME(6)`，连接初始化固定 `time_zone='+00:00'`，Web 根据用户时区展示。
- MVP 业务时区固定为 `Asia/Shanghai`，数据库不保存 timezone 字段。
- 主键使用 ULID，兼顾全局唯一和时间排序。
- 日志序号从每个 `execution_id + attempt` 的 1 开始递增。

## 7. 敏感数据

密码、Cookie、Token、验证码和手机号属于敏感字段。默认策略：服务端信封加密，Web 脱敏展示，日志过滤，COS 独立前缀和最小权限，OTP 明文只存在 `rpa_sdk` 调用期间的进程内存。


## 拼多多非药商品流程（2026-09-18）

新增独立流程包 `processes/pdd-non-drug-sale`，使用 DrissionPage 接入 Agent 的 CDP 浏览器。输入为 Excel 路径及明确的售价规则；一行商品对应一个单规格商品。按商品名搜索分类、选择弹窗首项、等待分类加载、选择精确品牌，再填写图片、标题、库存、价格、规格编码并提交。完整契约见 [13-pdd-non-drug-sale.md](13-pdd-non-drug-sale.md)。本次不变更平台 Web、后端 API、数据库或表结构。SDK 本地运行能力现包含 OTP、控制台日志与浏览器直启；日志 JSON/text 均只写 stdout，Agent 的结构化上报和附件上报属于后续扩展。


## SDK 本地运行更新（2026-09-20）

以 [14-sdk-local-runtime.md](14-sdk-local-runtime.md) 为本地运行、控制台日志与浏览器启动的现行契约。PDD 1.1.0 使用 SDK 本地直启，无需 RPA_BROWSER_SPEC_FILE。控制台日志包含系统/业务分类与商品上下文；结果改为 logOutput=console 和 executionId。旧文中的日志文件及强制 CDP 配置仅描述 1.0.0。平台托管、日志补报为后续扩展；本次 Web、HTTP API 与数据库表结构不变。

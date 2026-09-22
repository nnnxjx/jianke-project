# 03. 服务端详细设计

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

- 正式流程创建使用“流程元数据 + 首个版本 ZIP”一体化接口；服务端在流程可见前完成包校验、COS 上传和版本入库。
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

下图是完整平台目标态流程；MVP 不创建草稿/审核状态，实际流程为“元数据+首个 ZIP -> 校验 -> COS -> `PUBLISHED`”。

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
    F -->|否| G[VERSION_UNAVAILABLE]
    F -->|是| H[按解析 Schema 校验参数]
    H -->|失败| I[CONFIGURATION_ERROR]
    H -->|成功| J[固化版本/参数/浏览器/计划快照]
    J --> K[创建 QUEUED execution]
    K --> L[发布 Agent 唤醒事件]
```

定时幂等键为 `plan_id + scheduled_fire_time`。Scheduler 多实例争抢时依赖数据库唯一约束，不依赖单机锁。

## 4. Agent 路由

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
    QUEUED --> LEASED
    LEASED --> WAITING_LOCAL_CAPACITY
    LEASED --> PREPARING
    WAITING_LOCAL_CAPACITY --> PREPARING
    PREPARING --> RUNNING
    RUNNING --> SUCCEEDED
    RUNNING --> FAILED
    RUNNING --> CANCELLING
    CANCELLING --> CANCELLED
    QUEUED --> CANCELLED
    LEASED --> QUEUED: 租约过期可重试
    PREPARING --> LOST: 心跳超时
    RUNNING --> LOST: 心跳超时
    [*] --> CONFIGURATION_ERROR
    [*] --> VERSION_UNAVAILABLE
```

领取事务使用 `SELECT ... FOR UPDATE SKIP LOCKED` 或原子更新。返回 `lease_token`、递增 `lease_generation` 和 `lease_until`。续租、日志、状态、完成都校验三者。

取消策略：服务端写 `cancel_requested_at` 并推送；Agent 收到后先优雅终止，超时后 Job Object 强制结束；最后确认 `CANCELLED`。Agent 失联则保持 `CANCELLING`，由超时 Worker 转 `LOST`。

## 6. 日志与附件

- 批量日志最大 500 条或 512KB。
- 唯一键 `(execution_id, attempt, seq)`。
- 服务端返回最高连续 `acked_seq`。
- Web 日志 SSE 支持 `Last-Event-ID=seq`。
- 小规模日志存 MySQL 按月分表；完整 NDJSON 定期归档 COS。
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
| Lease reaper | 10 秒 | 回收过期租约，重排或标记 LOST |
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

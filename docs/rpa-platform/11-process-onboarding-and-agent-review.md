# 11. 流程接入与桌面 Agent 控制设计评审

## 1. 评审结论

现有设计已经具备平台化的主干：

- 控制面保存流程、版本、计划和执行期望状态，Agent 负责本机执行。
- 流程版本使用不可变制品、manifest、依赖锁和 SHA-256，Agent 为每个版本建立隔离 venv。
- 任务使用 `lease_token + lease_generation` fencing，日志和结果支持断网 spool 与幂等补报。
- 桌面交互流程使用 `SERIAL`，浏览器 profile 互斥由 Agent 闸门控制。
- OTP 由流程内 `rpa_sdk` 直连服务端，Windows Agent 不读取验证码。

本文补充两部分：

1. 从现有 Python 脚本到平台流程版本的完整接入路径。
2. Agent 的“期望状态、执行控制、恢复和运维”契约，以及现有设计需要补齐的事项。

## 2. 流程接入主链路

```mermaid
flowchart LR
    A[流程盘点] --> B[创建流程]
    B --> C[适配 SDK 与 manifest]
    C --> D[本地校验/Smoke]
    D --> E[构建 lock 与 ZIP]
    E --> F[上传并校验]
    F --> G[评审/发布]
    G --> H[灰度计划]
    H --> I[Agent 领取]
    I --> J[准备 venv/浏览器]
    J --> K[运行/日志/附件]
    K --> L[结果验收]
    L --> M[扩大范围或回滚]
```

### 2.1 接入步骤

> MVP 发布不使用 `DRAFT -> REVIEWING -> PUBLISHED` 审批状态。正式接入必须提交首个版本 ZIP，校验通过后直接进入 `PUBLISHED`；`RETIRED` 仅表示版本停用，流程状态由是否存在 `PUBLISHED` 版本派生。

| 阶段 | 责任方 | 输入 | 必须产物/门禁 |
|---|---|---|---|
| 盘点 | 流程负责人 | 现有脚本、配置、浏览器操作 | 外部系统、账号、文件目录、人工介入点、幂等风险清单 |
| 建档 | RPA/平台 | 流程 code、负责人、租户 | `process`、执行模式、默认超时、数据保留和告警归属 |
| 适配 | RPA/SDK | 旧入口和配置 | `rpa.yaml`、`src/main.py`、`requirements.lock`、结果 Schema |
| 本地验证 | RPA/QA | 测试账号和沙箱 | 单元测试、smoke test、浏览器版本矩阵、脱敏日志样例 |
| 发布 | 平台/流程负责人 | ZIP、哈希、测试报告 | `PUBLISHED`，发布序号和制品 |
| 计划 | 业务/运维 | 版本、参数、浏览器、Agent 策略 | 参数快照、Cron 时区、并发/重试/失火策略、审批记录 |
| 灰度 | 业务/QA | 指定 Agent、少量输入 | 成功率、耗时、资源、业务结果抽检；不通过则停用版本或计划 |
| 生产 | 调度/Agent | 已发布执行 | lease、环境状态、结构化日志、结果和附件完整回传 |

### 2.2 旧流程迁移规则

1. 保留旧 Selenium/TagUI 业务逻辑，先增加适配层读取 `RPA_INPUT_FILE`，不在第一版重写业务。
2. 把硬编码 URL、账号、店铺和文件路径迁移为 manifest 参数；密码、Cookie、Token 标记 `x-secret: true`。
3. 把 `print()` 作为 `legacy.stdout/stderr` 兼容输入，关键节点再迁移到 `rpa_sdk.log` 和 `progress`。
4. 脚本不得下载或选择 driver；由 Agent 根据浏览器能力注入 `RPA_BROWSER_SPEC_FILE`。
5. 默认用退出码表示成功/失败、stdout/stderr 输出日志；仅 manifest.outputs.enabled:true 时按版本 Schema 原子写入 RPA_OUTPUT_FILE。SDK context.complete/fail 属于历史目标态，不是现有 SDK 接口要求。
6. 明确“可安全重试”的业务边界。提交订单、审核、发货等副作用步骤必须使用业务幂等键或配置为不自动重试。
7. 每个流程独立维护 lock 和 smoke test；禁止依赖仓库根环境或复制 Agent/API 内部代码。

### 2.3 发布与回滚

- 发布前生成“受影响计划”报告，检查 `LATEST_PUBLISHED` 的参数 Schema、浏览器约束和权限变化。
- 灰度计划使用 `FIXED` 绑定候选版本和指定 Agent；通过后再切换生产计划。
- 生产回滚优先停用问题版本、恢复计划到上一已发布版本并重派未开始执行；已开始的副作用任务必须人工确认，不自动重放。
- 版本停用不删除制品、运行引用或日志；保留期结束后再按租户和合规策略清理。

## 3. 桌面 Agent 控制设计补充

### 3.1 两类状态

Agent 同时维护服务端期望状态和本机观测状态，UI 只展示二者的差异：

| 状态 | 示例 | 写入方 |
|---|---|---|
| 期望状态 | `receive_enabled`、`desired_agent_version`、`cancel_requested` | Web/API 操作，带 command ID |
| 观测状态 | `ONLINE/OFFLINE`、当前任务、进程 PID、浏览器、资源、环境阶段 | Agent 心跳和执行事件 |

服务端控制命令采用 `command_id` 幂等。Agent 持久化已接收命令，重复投递只返回原结果；命令必须带目标 `execution_id`、期望版本和过期时间，不能用“当前任务”这种隐式目标。

### 3.2 控制命令

| 命令 | 服务端动作 | Agent 行为 | 最终状态 |
|---|---|---|---|
| `PAUSE_RECEIVE` / `RESUME_RECEIVE` | 更新 Agent 领取开关 | 停止/恢复 claim，不影响运行中任务 | 心跳确认期望与观测一致 |
| `CANCEL_EXECUTION` | 写 `cancel_requested_at` | 优雅停止，超时后结束 Job Object | `CANCELLED` 或 `FAILED/AGENT_LEASE_EXPIRED` |
| `RETRY_EXECUTION` | 复制参数快照生成新 execution | 只领取新 execution | 原执行不变，新执行带 `retry_of` |
| `RESTART_AGENT` | 记录维护命令 | 先暂停领取，等待可取消任务处理，再重启 | 新 Agent session 上线 |
| `UPGRADE_AGENT` | 指定签名版本和发布通道 | 下载校验，空闲安装，失败回滚 | `UP_TO_DATE` 或 `UPDATE_FAILED` |
| `COLLECT_DIAGNOSTICS` | 生成一次性诊断授权 | 打包白名单日志/指标，不包含密钥和 OTP | 诊断包 artifact |

首期只实现暂停领取、取消任务、检查/安装更新；重试、重启和诊断命令保留契约，避免后续改变权限模型。

### 3.3 Agent 本地控制循环

```text
启动
  -> 单实例锁/读取 DPAPI 凭据
  -> 恢复本地 execution journal
  -> 查询服务端 session 与 lease
  -> 能恢复则续租，否则停止本地进程并等待服务端裁决
  -> 心跳上报能力、资源、命令游标
  -> WebSocket 唤醒 + HTTPS claim
  -> 本地闸门准入
  -> 环境准备 -> 启动 Job Object -> 运行
  -> 日志/进度/附件 spool -> lease renew
  -> 结果 Schema 校验 -> complete
  -> 清理临时 Token、profile 锁和工作目录
```

关键规则：

- Rust Supervisor 是任务生命周期唯一写入者；React 窗口关闭、刷新或崩溃不改变任务。
- 每个 execution 写入本地 journal（状态、attempt、lease generation、最后 ack seq、PID、工作目录），状态变更先落盘再上报。
- Agent 重启后禁止仅凭本地记录重启业务；必须查询 lease 和服务端状态，并使用 Job Object/进程探测确认旧任务是否仍存活。
- 本机只有一个 Agent 实例领取任务；多用户/RDP 场景明确“每台设备一个可执行用户会话”，锁屏、睡眠、用户切换进入不可领取状态。
- `LEASE_AT_RISK` 时停止新的副作用步骤；流程可声明安全点，超过宽限期则结束 Job 并上报原因。

### 3.4 SDK IPC 边界

Named Pipe 或 loopback 通道只允许日志、进度、附件准备和取消查询。每条消息包含 `execution_id`、nonce、版本和长度上限；Agent 校验调用进程 SID/用户会话，拒绝其他用户和任意本机进程。OTP、Token 查询、shell 执行和浏览器 profile 原始数据不属于 IPC 能力。

## 4. 现有设计遗漏与优先级

| 优先级 | 遗漏/风险 | 影响 | 建议补齐 |
|---|---|---|---|
| P0 | 架构图仍出现 `PG`，正文和数据库设计使用 MySQL | 实现和部署会产生错误依赖 | 统一为 MySQL，并在 contracts 固化数据库事实源 |
| P0 | 计划重叠/失火策略未落到字段和状态 | Cron 可能重复执行或跨 DST 多跑/漏跑 | 增加 `misfire_policy`、`overlap_policy`、`max_running`、`valid_from/to`，定义 `SKIP/FIRE_ONCE/QUEUE` 和时区测试 |
| P0 | 自动重试未区分副作用 | 重复审核、下单或提交 | manifest/计划增加 `retry_safe`、业务幂等键和人工确认门槛 |
| P0 | Agent 命令没有统一 command ID、游标和审计模型 | 重复取消、升级或重启不可追踪 | 增加 `agent_command`、幂等结果、过期时间、操作者和审计事件 |
| P0 | Agent 安装权限/会话边界未定 | ProgramData、UAC、RDP、锁屏时运行失败 | 明确 per-user/per-machine 安装、服务与 UI 分工、交互会话准入和安装升级矩阵 |
| P0 | 制品签名密钥轮换和撤销未定义 | 被盗密钥或旧 Agent 仍可运行制品 | 增加 key ID、信任根轮换、撤销列表、签名失败阻断和回滚演练 |
| P1 | 流程接入缺少“盘点 -> 沙箱 -> 灰度 -> 放量”门禁 | 旧脚本可运行但不可运营 | 增加迁移模板、测试数据、业务结果抽检和放量审批 |
| P1 | 参数/密钥来源只有通用 `x-secret`，没有外部密钥引用 | 密钥轮换需要重新发布计划 | 支持 Secret reference、版本化密钥、Agent 侧短时注入和过期回收 |
| P1 | 资源配额只有 slot，未定义 CPU/内存/磁盘/网络 | 并行任务互相拖垮或磁盘写满 | manifest 声明资源上限，Agent 采样、准入和超限终止规则 |
| P1 | 浏览器 profile 备份、迁移、损坏恢复未定义 | named profile 损坏导致长期停摆 | profile 健康检查、锁超时、备份策略和人工解绑流程 |
| P1 | 结果 Schema 失败、部分成功和人工介入未建模 | 任务显示成功但业务未完成 | 增加 `PARTIAL_SUCCESS`、`NEEDS_ATTENTION`、输出校验错误和人工接管入口 |
| P1 | 运行/制品/日志保留按天描述，未按租户和合规配置 | 存储成本和审计要求不可控 | 每类对象的 retention、legal hold、删除审计和恢复演练 |
| P2 | 断网期间的时钟漂移、代理配置、证书过期未覆盖 | lease 和 Cron 判断不可靠 | NTP/时钟偏差上报、HTTP proxy、证书 pinning/轮换和离线阈值 |
| P2 | 支持诊断只提到日志，没有标准 support bundle | 现场问题难以复现 | 一次性授权、白名单文件、脱敏校验、大小上限和自动过期 |
| P2 | 指标没有 cardinality/采样约束 | execution ID 等高基数字段导致监控成本失控 | 指标标签白名单，ID 放日志/trace，不放 Prometheus label |

## 5. 建议新增的数据字段

```text
task_plan:
  misfire_policy, overlap_policy, max_running, valid_from, valid_to,
  retry_safe, retry_backoff, retry_jitter
task_execution:
  retry_of, queue_reason, safety_point, side_effect_started_at,
  result_schema_version, intervention_required
agent_device:
  install_scope, user_sid, session_id, command_cursor,
  clock_skew_seconds, proxy_profile, trusted_signing_key_ids
agent_command:
  id, agent_id, type, target_execution_id, payload_hash,
  status, expires_at, issued_by, issued_at, applied_at, result_code
```

字段进入 API 前先写入 `contracts`，同时补充迁移、权限、审计、契约测试和回滚脚本。

## 6. 上线前验收最小集

- 一条旧流程完成适配、发布、灰度、生产计划和回滚演练。
- `FIXED + IMMEDIATE + SPECIFIED + SERIAL` 主链路通过；`LATEST + CRON + AUTO + PARALLEL` 通过时区、重叠和失火测试。
- Agent 断网、重启、锁屏、用户切换、lease 过期时不会重复启动副作用任务。
- 重复 claim、取消、重试、日志和 complete 请求均幂等，旧 lease 被 fencing。
- 签名密钥轮换、Agent 更新失败回滚、制品损坏和磁盘不足均有可观测错误。
- 运行详情能区分成功、失败、取消、丢失、部分成功和待人工处理，并能关联完整审计。
- 诊断包、日志、截图、参数和 OTP 均通过脱敏/权限测试；恢复演练达到既定 RPO/RTO。

## 7. 待冻结决策

1. Agent 采用 per-user 还是 per-machine 安装；是否允许同机多用户会话。
2. 计划重叠和失火默认策略，以及副作用流程的重试审批方式。
3. 外部 Secret Manager 是否纳入首期，还是先使用服务端信封加密。
4. 制品/更新签名的信任根、密钥保管方和轮换周期。
5. `PARTIAL_SUCCESS`、`NEEDS_ATTENTION` 是否进入首期状态机。

# 10. 项目拆分、工作包与实施顺序

## 1. 推荐仓库结构

首期可以使用 monorepo，统一契约和 CI，平台稳定后按发布节奏拆仓：

```text
rpa-platform/
  apps/
    server/                  # FastAPI API、Scheduler、Worker
    web/                     # React 管理端
    desktop-agent/           # Tauri 2 + Rust + React
    android-otp/             # Kotlin + Compose
  packages/
    rpa_sdk/                 # Python rpa_sdk
    rpa-modules/             # 跨流程复用 Python wheel
    contracts/               # OpenAPI、JSON Schema、错误码
    process-template/        # 流程包模板和发布 CLI（当前实现：apps/process-cli）
  processes/                 # 各业务流程源码，按流程独立目录维护
  deploy/
    docker/
    migrations/
    monitoring/
  docs/
```

当前 `py-rpa` 仓库可先作为 `processes/` 来源。例如 `src/tmall_prescription/` 迁移为 `processes/tmall-prescription/`。平台项目不要直接依赖当前根虚拟环境；每个迁移流程各自生成 lock 文件、ZIP 和版本专属 venv。

## 2. 项目接口与所有权

| 项目 | 对外接口 | 所有权 |
|---|---|---|
| contracts | OpenAPI、Schema、事件、错误码 | 后端负责版本，全端评审 |
| server | HTTPS、WebSocket、SSE、COS 授权 | 后端团队 |
| web | 浏览器 UI | Web 团队 |
| desktop-agent | Tauri EXE/MSI、本机 SDK IPC | 桌面/Rust 团队 |
| android-otp | Android APK、OTP 写入协议 | Android 团队 |
| rpa_sdk | Python 包、脚本运行时接口 | RPA/SDK 团队 |
| process-template / process-cli | manifest、lock、构建/校验和首版本发布 CLI | RPA/SDK 团队 |

契约变更流程：contracts PR -> 全端评审 -> 生成 clients -> contract tests -> 服务端兼容实现 -> 客户端灰度启用。

## 3. 工作包

### WP-01 基础契约与身份

- OpenAPI 骨架、错误格式、分页、幂等、trace ID。
- 用户、角色、租户、Agent/Android 绑定。
- MySQL migration、应用层租户隔离和审计框架。

完成条件：Web 登录、Agent 绑定、Android 绑定均能通过测试环境鉴权。

### WP-02 流程与版本

- 流程 CRUD、执行模式。
- 版本上传授权、COS 直传、ZIP/manifest/Schema 校验。
- 审核发布、发布序号、版本停用和影响预检。
- React 流程列表、详情、版本上传和发布界面。
- `rpa-process validate` 和 `rpa-process create/publish`；首建命令必须携带 ZIP，元数据从 manifest 读取。

### WP-03 计划与执行

- `FIXED/LATEST_PUBLISHED`。
- `IMMEDIATE/CRON`。
- `SPECIFIED/AUTO` Agent。
- 执行状态机、租约、取消、重试。
- React 计划向导、计划详情、任务列表和详情。

### WP-04 Tauri Agent

- Tauri 2 单实例、窗口/托盘生命周期、登录绑定/能力检测、受限 UI commands。
- Rust API client、DPAPI 凭证、心跳、claim、lease renew/fencing 和取消。
- Rust 制品/输入下载校验、Python runtime/uv/venv 管理、浏览器发现、Job Object 执行监管。
- Rust SQLite 日志/完成 outbox、结果 Schema 校验、离线补报和更新回滚。
- Python 只作为流程 manifest 指定的子进程运行时，不再作为 Agent 服务依赖。
- Tauri updater 与签名 EXE/MSI。
- 迁移期以 Python 实现和既有 API/S7 证据对齐 Rust 行为，功能覆盖后再移除旧服务交付路径。

### WP-05 日志与可观测性

- SDK/legacy stdout 日志、批量确认、SSE。
- COS 归档、附件上传、Web 实时日志组件。
- 指标、告警和审计查询。

### WP-06 Android 与 OTP

- Android 绑定、队列、规则、权限、Room outbox、WorkManager。
- 服务端 OTP ingest/wait/match/consume。
- `rpa_sdk.otp.open_session()`、`session.wait_code()`、执行 Token 和并发消费测试。
- Web OTP 队列、设备和脱敏审计。

### WP-07 生产化

- HA、备份恢复、COS 生命周期、限流和安全扫描。
- 多端自动化、压力/混沌测试、灰度和回滚。
- 运行手册、故障手册、数据保留和审计验收。

## 4. 依赖图

```mermaid
flowchart LR
    WP1[WP-01 契约与身份] --> WP2[WP-02 流程与版本]
    WP1 --> WP3[WP-03 计划与执行]
    WP2 --> WP3
    WP1 --> WP4[WP-04 Tauri Agent]
    WP3 --> WP4
    WP3 --> WP5[WP-05 日志]
    WP4 --> WP5
    WP1 --> WP6[WP-06 Android/OTP]
    WP3 --> WP6
    WP4 --> WP7[WP-07 生产化]
    WP5 --> WP7
    WP6 --> WP7
```

## 5. 里程碑

| 里程碑 | 范围 | 演示标准 |
|---|---|---|
| M1 契约可用 | WP-01 | 三端完成绑定和鉴权 |
| M2 流程可发布 | WP-02 | React 上传 ZIP，服务端校验并发布到 COS |
| M3 首次运行 | WP-03 + WP-04 | 立即计划指定 Agent，独立 venv 执行并回传结果 |
| M4 可观测 | WP-05 | 实时日志、截图、取消、断网补报 |
| M5 验证码闭环 | WP-06 | Android 上报，rpa_sdk 直接等待和消费，不经过 Agent |
| M6 生产就绪 | WP-07 | HA、备份、安全、压力和故障演练通过 |

## 6. 联调场景

1. `FIXED + IMMEDIATE + SPECIFIED + SERIAL`：最小主链路。
2. `LATEST_PUBLISHED + CRON + AUTO + PARALLEL`：完整调度链路。
3. 发布不兼容 Schema：计划触发返回 `PARAMETERS_INVALID` 错误码，不创建执行。
4. Agent 离线、恢复、lease 过期、旧 Agent 上报被 fencing。
5. 串行任务等待时后到并行任务不能插队。
6. Android 断网上报恢复，两个执行竞争同一 channel_id 时第二个执行进入 `CHANNEL_BUSY`。本期改造后（本期已实施，MySQL live 已验证、真机待验证）增加：同手机号不同 channel 竞争返回 `PHONE_BUSY`，不同手机号并行。

## 7. Definition of Done

每个工作包完成必须同时满足：代码评审、单元测试、契约测试、关键 E2E、迁移/回滚、指标和告警、权限测试、用户文档、运维说明。仅完成页面或单个接口不算工作包完成。

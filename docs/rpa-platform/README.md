# RPA Platform Design Documents

这是一套面向评审、拆分开发和联调的 RPA 平台详细设计文档。当前 MVP 由 FastAPI 服务端、React Web 管理端、Windows Tauri 2 + Rust 桌面 Agent 和 `rpa_sdk` 组成；Rust 管理 Agent 生命周期和执行，Python 仅运行流程业务代码。Android OTP 为独立模块。

OTP 模块进入开发阶段时，先阅读 [OTP 开发项目结构](../rpa-platform-otp-project-structure.md)，其中明确 API、Web、Android、`rpa_sdk` 和完整平台 venv 管理的边界。

## 文档目录

店铺固定路由与共享Profile正在逐任务实施：[实施契约](26-shop-profile-implementation.md)、[运行与迁移说明](27-shop-profile-operations.md)、[开发测试进度](../plans/2026-12-03-shop-profile-development-test-tasks.md)。真实商家登录和灰度以任务验收记录为准。

当前 MVP 的完整设计入口：[当前 MVP 完整设计](25-current-mvp-design.md)。本文包含范围、架构、流程接入、任务计划、Agent、本地执行、日志、数据库、API、配置和验收设计；各专题文档提供更细的实现契约。

默认流程只记录退出状态和日志，需要业务结果时在 manifest 设置 outputs.enabled:true。编写结果契约时，阅读 [流程输出规范 v1](../../apps/process-cli/docs/result-schema.md)，并从 `apps/process-cli/templates/result-contract/` 复制 Schema 及成功/失败样例。

| 文档 | 内容 | 主要读者 |
|---|---|---|
| [00-glossary-and-contracts.md](00-glossary-and-contracts.md) | 统一术语、对象关系、状态和跨端契约 | 全体开发、测试、产品 |
| [01-overall-architecture.md](01-overall-architecture.md) | 总体架构、C4、部署、核心时序和非功能要求 | 架构、后端、运维 |
| [02-react-web-design.md](02-react-web-design.md) | React 管理端功能、页面、交互、组件和权限 | Web、产品、设计 |
| [03-backend-design.md](03-backend-design.md) | 服务端模块、业务流程、接口分层、任务调度 | 后端、架构、测试 |
| [04-database-design.md](04-database-design.md) | MySQL 表、字段、索引、约束、保留策略 | 后端、DBA、数据测试 |
| [05-tauri-agent-design.md](05-tauri-agent-design.md) | Tauri 桌面端架构、任务监管、环境、托盘交互 | 桌面端、Rust、Windows |
| [06-android-otp-design.md](06-android-otp-design.md) | Android 短信采集、队列、权限、outbox 和交互 | Android、后端、安全 |
| [07-rpa-sdk-and-script-contract.md](07-rpa-sdk-and-script-contract.md) | Python SDK、脚本包、参数、日志、OTP 核心接口 | RPA 脚本、SDK、Agent |
| [08-api-contracts.md](08-api-contracts.md) | REST/WebSocket/SSE、错误码、幂等和示例 | 全端联调、测试 |
| [svc-gateway-integration.md](svc-gateway-integration.md) | 外部网关对接 SVC 流程查询与立即任务创建接口，含逐字段说明和错误处理 | 外部系统、网关开发、联调 |
| [09-operations-security-testing.md](09-operations-security-testing.md) | 部署、监控、安全、备份、灰度、测试和验收 | 运维、QA、安全 |
| [10-project-breakdown.md](10-project-breakdown.md) | 项目目录、团队分工、依赖、里程碑和联调计划 | 项目经理、Tech Lead、全体开发 |
| [11-process-onboarding-and-agent-review.md](11-process-onboarding-and-agent-review.md) | 流程接入主链路、桌面 Agent 控制补充和设计遗漏评审 | 产品、架构、RPA、桌面端、运维 |
| [12-mvp-process-plan-agent-design.md](12-mvp-process-plan-agent-design.md) | MVP：流程管理、简单计划配置和 Windows 桌面 Agent | 产品、后端、Web、桌面端、RPA、QA |
| [22-mvp-implementation-plan.md](22-mvp-implementation-plan.md) | MVP 开发任务拆分、测试分层和里程碑 | Tech Lead、后端、Agent、Web、QA |
| [24-task-creation-tasks.md](24-task-creation-tasks.md) | 类型参数、Excel 上传、Agent 下载和真实执行验证任务 | 后端、Web、Agent、QA、DBA |
| [25-current-mvp-design.md](25-current-mvp-design.md) | 当前 MVP 完整设计基线与相对早期设计的变化 | 全体开发、测试、运维 |
| [mvp_platform_schema.sql](mvp_platform_schema.sql) | MVP MySQL 初始化建表语句（字段含 COMMENT） | 后端、DBA |

## 设计基线

当前 MVP 的工程规范统一记录在仓库根目录 [AGENTS.md](../../AGENTS.md)，作为后续开发和评审入口。

当前流程生命周期基线：流程新增必须同时提交首个版本；流程状态由版本状态派生，至少存在 `PUBLISHED` 版本时为启动，否则为禁用；流程列表提供编辑、详情、删除，不提供流程级启停；版本详情支持版本启停和删除，删除最后一个版本会删除流程。流程版本只有 `PUBLISHED`、`RETIRED`。

- Web 使用 React + TypeScript。
- Windows Agent 使用 Tauri 2 + Rust + React/TypeScript，发布为签名 EXE/MSI。
- 业务流程脚本不使用 PyInstaller；每个流程版本在 Agent 上拥有独立 Python `venv`。
- 脚本包、日志归档、截图和附件使用腾讯云 COS；COS Bucket 默认私有，使用 STS 或短期预签名 URL。
- 领域关系固定为：`流程 -> 流程版本 -> 任务计划 -> 任务执行`。
- 任务计划创建时自动寻找最新 `PUBLISHED` 版本并固定绑定；后续新版本不改变已有计划绑定。`LATEST_PUBLISHED` 作为兼容/目标态策略名保留，但 MVP 不在每次触发时动态解析。
- Windows Agent 的能力只参与任务调度和执行准入；验证码由脚本进程内的 `rpa_sdk` 直接访问服务端处理。
- 流程版本声明 `SERIAL` 或 `PARALLEL`；键盘、鼠标、前台窗口和共享 profile 操作必须使用 `SERIAL`。
- Android App 名称为“健客短信接收器”，启动图标统一使用 `apps/android-otp/app/src/main/res/drawable-nodpi/app_logo.png`。

## 阅读顺序

1. 先看术语和跨端契约，冻结对象名称和状态。
2. 架构人员阅读总体架构和后端设计。
3. Web、桌面、Android 和 SDK 团队阅读各自分册。
4. 联调前以 API 契约为唯一接口事实来源。
5. 上线前按运维、安全和测试分册执行验收。

## 版本约定

文档中的接口路径使用 `/api/v1`。示例中的 ULID、时间、哈希和 Token 均为占位值。接口字段一旦进入已发布版本，不删除字段，只增加可选字段并递增契约版本。

# RPA 平台 MVP：任务拆分与测试计划

## 1. 交付切片

| 切片 | 内容 | 状态 | 验收测试 |
|---|---|---|---|
| M0 基础模型 | SQLAlchemy 表模型；无物理外键；用户名 `created_by`；`log_source`；审计表 | 已完成 | `test_rpa_platform_repository.py` |
| M1 流程与版本 | 流程+首版本创建、流程编辑/详情/删除、版本上传发布/启停/删除、制品指纹、包内 manifest 事实来源 | 已完成 | 流程/版本 API 集成测试 |
| M2 计划 | IMMEDIATE/CRON 配置；创建时固定最新已发布版本；参数和浏览器快照 | 已完成（基础） | 版本固定回归测试 |
| M3 执行控制 | 执行幂等、Agent claim、lease generation/token fencing、状态/日志/完成/取消接口 | 已完成 | claim/renew/complete/cancel API 测试 |
| M4 Scheduler | API Pod 内 loop、Cron、`FIRE_ONCE`、`SKIP`、唯一约束兜底 | 已完成（核心） | Scheduler tick 单元测试；leader 接入待部署验证 |
| M5 Agent 运行器 | Windows Tauri/Rust 桌面端、中心 API、绑定/心跳/领取/租约、Python 流程进程、stdout/stderr、结果回传、Job Object | 进行中：Rust claim/lease/流程子进程/日志和结果闭环已接入；原 Python 实现作为对照 | Rust 单元/契约测试、真实 Windows 执行验收；Job Object、持久离线 spool 待完成 |
| M6 Web 控制台 | 流程/版本、计划、执行日志、Agent 绑定与管控 | 已完成（MVP 首版） | RPA 页面 Vitest、TypeScript 编译与 Vite 构建 |
| M7 发布与运维 | MVP migration、COS/Nacos 配置、Scheduler 开关 | 已完成；开发和生产均按 Nacos 配置使用 COS | SQL/编译/构建冒烟；真实 COS/生产 MySQL 待部署验证 |

2026-11-17 Web 任务计划更新：隐藏独立执行记录菜单，执行详情/日志继续从计划行访问；计划表格以绑定版本号和统一执行时间展示，不显示 Cron、原定时间、下次触发和最近执行摘要；执行日志采用服务端游标分页。
2026-11-19 客户端安装包：新增 `/downloads` 安装包页展示 Android OTP APK 和桌面机器人 EXE/MSI；APK 通过 `apps/android-otp/scripts/publish-cos.py` 发布到 COS，版本清单和下载由 `/api/v1/android-otp/releases/latest` 提供；`/agents` 菜单文案改为“机器人管理”。

### 2026-09-09 流程包与 CLI 规则

2026-11-03 更新：业务结果改为可选，默认只采集日志和退出状态；显式 outputs.enabled:true 才要求 Schema/输出文件。任务和验证见 [可选结果采集任务](../../apps/process-cli/docs/optional-results-tasks.md)，数据库沿用可空 Schema/输出列，无需迁移。

- 新增流程必须提交完整 ZIP；Web 先调用 `package/inspect`，API 在 `with-version` 再次校验，成功后首版本直接 `PUBLISHED`。
- `rpa.yaml` 的身份和可选展示元数据是首建事实来源，CLI 不提供同名覆盖参数。
- 发布 CLI 及源码启动脚本均位于 `apps/process-cli`，安装后使用 `rpa-process`；未安装时使用 `python apps/process-cli/rpa-process.py`。根目录 `scripts/` 保留旧版本工具。
- `create/publish --package` 和 `validate` 均支持目录及 ZIP：目录自动临时打包，校验后上传，退出清理；传输端保持现有 multipart ZIP 协议。

## 5. 2026-09-09 继续开发记录

- `AgentHttpClient.upload_artifact`：按 API multipart 契约上传运行产物，自动推断 MIME 类型。
- `LocalAgentRunner`：claim 后按 SHA-256 下载并安全解压流程包；优先使用服务端 `manifest.runtime.entrypoint`；业务进程启动后上报 `RUNNING`；轮询取消请求并终止本地进程。
- `scripts/migrate.py`：先创建 OTP 元数据，再幂等执行 RPA MVP SQL migration。
- `main.py`：生产运行配置从 Nacos 读取 COS；单元测试可显式使用隔离适配器，禁止以未配置的本地存储作为生产默认值。

## 2. 当前已开发接口

```text
POST /api/v1/processes/with-version
PATCH /api/v1/processes/{process_id}
DELETE /api/v1/processes/{process_id}
POST /api/v1/processes/{process_id}/versions
PATCH /api/v1/process-versions/{version_id}/status
DELETE /api/v1/process-versions/{version_id}
POST /api/v1/task-plans
GET  /api/v1/task-plans/{plan_id}
POST /api/v1/executions/claim
POST /api/v1/executions/{execution_id}/lease/renew
POST /api/v1/executions/{execution_id}/status
POST /api/v1/executions/{execution_id}/logs:batch
GET  /api/v1/executions/{execution_id}/logs
POST /api/v1/executions/{execution_id}/complete
POST /api/v1/executions/{execution_id}/cancel

GET  /api/v1/agents
POST /api/v1/agents/{agent_id}/heartbeat
POST /api/v1/agents/{agent_id}/pause-receive
POST /api/v1/agents/{agent_id}/resume-receive
POST /api/v1/agents/{agent_id}/revoke
```

写入接口使用 `X-Username` 作为当前用户名，保存到 `created_by` 快照及审计事件。流程版本上传并校验成功后直接为 `PUBLISHED`；计划不传版本时在创建事务中绑定当时最新版本。

## 3. 测试分层

### 3.1 单元测试

- 用户名快照写入和审计事件生成。
- `LATEST_PUBLISHED` 只在计划创建时解析一次。
- `request_id_hash` 幂等创建执行。
- `log_source` 仅允许 `PLATFORM/PROCESS`，并保持统一 seq。
- lease token 哈希、generation fencing、错误 token 拒绝。

### 3.2 集成测试

- SQLite 临时数据库验证流程→版本→计划→执行闭环。
- MySQL migration 验证 10 张 MVP 表、无 `FOREIGN KEY`、字段注释完整。
- API 返回状态码、错误码和用户名字段。
- 流程首版本一体化创建、版本启停驱动流程状态、删除最后版本联动删除流程。

### 3.3 E2E/故障测试

- 多 API Pod 竞争 `scheduler_lock` 只允许一个 leader 扫描。
- Cron 重启不重复生成；错过多个触发点只补一次。
- 运行中重叠触发按 `SKIP`。
- Agent 断网后按 seq 补报日志且结果不重复提交。
- 旧 lease/generation 无法写日志、状态或结果。
- 取消任务结束 Python、driver 和浏览器进程树。

## 4. 开发顺序

1. 完成 M3：执行状态变更、日志批量接口、完成接口。
2. 完成 M4：Scheduler leader 与 Cron 计算器。
3. 完成 M5：Agent claim/lease/runner/spool。
4. 完成 M6：Web 页面和日志筛选。
5. 完成 M7：迁移、COS/Nacos 配置与部署验证。

Agent 操作日志 V1 的共享查询与批量写入均采用网关 Basic，通过独立开关在防直连验收后启用。实现与验收范围见 [Agent 操作日志 V1](25-agent-operation-log-v1.md)。

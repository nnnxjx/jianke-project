# 从流程创建任务与调度补齐

用户确认：一次性任务支持立即或指定时间执行，周期任务使用 Cron。

- [x] T1 API 按绑定版本 JSON Schema 校验入参；失败无计划/执行写入。HTTP 测试先失败 5 项，修复后通过。
- [x] T2 预览版本并发校验 expectedVersionId；发布新版本导致 409，创建后版本固定。HTTP 测试先失败，再通过。
- [x] T3 SCHEDULED 指定时间单次执行，UTC 存储与北京时间转换；到期前不生成执行，重复 tick 不重复触发，已触发禁止恢复。HTTP+Scheduler 测试先失败，再通过。
- [x] T4 流程列表/详情入口与计划菜单复用创建弹窗；动态入参、默认值、必填提示、禁止禁用流程创建。Web 测试先失败，再通过。
- [x] T5 一次性立即/指定时间和 Cron 周期交互；Cron 必填，日期必须提供且显式 +08:00 传输。Web 交互测试通过。
- [x] T6 数据库 009 迁移：scheduled_at、触发类型枚举和 CHECK；已对 Nacos 配置的 MySQL 连续执行两次成功。
- [x] T7 回归 API、Agent、Web 与 Web 构建；详细命令与结果记录在 apps/web/artifacts/task-creation-20261103/VERIFICATION.txt。

任务计划是调度配置，TaskExecution 是某一次执行记录。IMMEDIATE 保存配置后生成一次执行；SCHEDULED 保存配置到 scheduledAt 后只生成一次；CRON 每个触发点生成执行。所有执行都沿用计划固定的版本及入参快照。

数据表约束和字段见 12-mvp-process-plan-agent-design.md；增量 SQL 为 apps/api/migrations/009_task_plan_scheduled.sql。本轮继续由用户手动管理 API 进程。

## 带类型参数与 Excel 上传（2026-11-03）

- [x] E1 API/COS HTTP：xlsx/xls 工作簿、类型/内容/大小校验、流程版本/参数/用户绑定、引用快照、租约下载和不可删除的已引用文件。
- [x] E2 参数类型：发布 Schema 及创建任务时验证 JSON Schema 标准类型；CLI/API/Web 共用 type-required/format 约定；Excel 表示为 string + format:excel。
- [x] E3 Agent：下载后校验 hash/size，落盘到执行目录并仅在送入子进程的 input.json 转换为本机绝对路径。失败时流程子进程不启动，执行失败且写 PLATFORM 日志。
- [x] E4 Web：类型标签、Excel 上传/Agent 本地路径二选一、文件名回显、上传期禁用提交、取消/换流程清理未绑定文件、中文错误提示。
- [x] E5 MySQL Migration 010：task_input_file 字段说明/索引已核对，无物理外键；迁移已重复执行。
- [x] E6 实际 HTTP 上传 Excel → COS → Agent 租约下载 → 真实子进程读工作簿 → API 状态/日志回读，并清理精确测试数据及对象。

Web Vitest 只发现正式 `apps/web/tests/**/*.test.{ts,tsx}`，不发现 artifacts 中保存的历史测试副本。

## PDD 任务入参与发布模式（2026-11-04）

- [x] 仅保留 PDD 平台参数 `excelPath`，Manifest 发布版本提升到 1.2.0。旧已发布 Schema 的可选 `limit`、`mode` 等即使存在，Web 也默认不渲染；可选 Schema 字段须显式 `x-task-visible: true` 才允许展示。
- [x] 隐藏的旧版 PDD `mode` 若枚举中包含 `publish`，页面会提交平台固定值 publish，不暴露 validate/prepare 控件。
- [x] Agent 给所有平台执行子进程设置 `RPA_EXECUTION_SOURCE=platform`。PDD 入口优先使用此可信来源强制 publish；本地运行默认 publish；开发者可显式 JSON mode=validate/prepare 做验证，平台来源无条件 publish。
- [x] 删除本期没有接入执行端的 Web automationMode 控件；浏览器类型、headless 和任务计划调度配置仍是平台运行配置，不是流程参数。
- [x] Web 验证旧版多可选参数 Schema 仍只显示必填 Excel；旧 `mode=validate` 会被隐藏并锁定为 publish；新建任务的 parameters 不含 limit。

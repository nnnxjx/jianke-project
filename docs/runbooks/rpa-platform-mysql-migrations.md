# RPA 平台 MySQL 迁移交接

**适用范围：**已有平台/OTP 数据库，补齐 RPA 流程、Agent、计划、执行、日志和输入文件表。  
**本次错误：**`Table 'rpa_platform.process' doesn't exist`，说明目标库尚未创建 RPA 基础表；执行 `007` 起的 RPA 迁移。

## 执行顺序

在仓库根目录运行迁移脚本。它从当前 `RPA_CONFIG_SOURCE` 所指的 Nacos 数据源连接 MySQL/MariaDB；执行前确认配置确实指向要更新的目标库，并备份目标库。

```powershell
$env:RPA_CONFIG_SOURCE = "nacos"
python apps/api/scripts/migrate.py
```

脚本自动执行 OTP SQLAlchemy schema bootstrap，然后按 `007 -> 008 -> 009 -> 010 -> 011` 顺序处理 RPA schema。不要在已部署环境手动按字母顺序或只挑 `011` 执行。`009` 含 `ALTER/DROP/ADD CHECK`，迁移脚本会先检查现状并按 MySQL/MariaDB 方言处理；直接复制 SQL 重跑不保证幂等。

如果目标是**全新空数据库**且该服务也需要 OTP/API-key 功能，还要先按项目既有数据库发布流程应用 OTP 的 `001` 至 `006`。若 OTP schema 已存在，不要重新执行会改变 OTP 表结构的历史脚本；`migrate.py` 中的 metadata bootstrap 用于确保既有 OTP 表存在。

## RPA 迁移明细

| 顺序 | 文件 | 变更内容 | 重复执行说明 |
|---|---|---|---|
| 1 | [007_rpa_mvp_schema.sql](../../apps/api/migrations/007_rpa_mvp_schema.sql) | 创建 `process`、`process_version`、`agent_device`、`agent_bind_code`、`task_plan`、`task_execution`、`execution_log`、`execution_artifact`、`scheduler_lock`、`audit_event`；包含当前计划类型 `IMMEDIATE/SCHEDULED/CRON`、执行五状态基础结构。无物理外键。 | 表使用 `CREATE TABLE IF NOT EXISTS`。已有同名旧结构不会自动升级，仍需对应后续迁移或人工核对列结构。 |
| 2 | [008_execution_log_reliability.sql](../../apps/api/migrations/008_execution_log_reliability.sql) | `execution_log` 增加 `event_id VARCHAR(64)`、`payload_hash CHAR(64)`，增加 `(execution_id,event_id)` 唯一键，支持日志幂等补报及内容冲突检查。 | 迁移脚本检查列和索引后跳过已存在项；不要直接反复执行原始 `ALTER` SQL。 |
| 3 | [009_task_plan_scheduled.sql](../../apps/api/migrations/009_task_plan_scheduled.sql) | `task_plan` 增加 `scheduled_at DATETIME(6)`；触发类型扩大为 `IMMEDIATE/SCHEDULED/CRON`；更新 trigger/CHECK 约束，使指定时间单次任务和 Cron 周期任务均可配置。 | 迁移脚本检查列、ENUM、CHECK 后跳过已完成项，并处理 MySQL/MariaDB 删除 CHECK 的语法差异。 |
| 4 | [010_task_input_file.sql](../../apps/api/migrations/010_task_input_file.sql) | 创建 `task_input_file`，记录流程版本、参数名、文件名、COS object key、SHA-256、大小、MIME、上传用户名和时间；仅为短 ID 外键语义关联，不创建物理外键。 | `CREATE TABLE IF NOT EXISTS`。 |
| 5 | [011_minimal_execution_status.sql](../../apps/api/migrations/011_minimal_execution_status.sql) | 把历史 `LEASED/PREPARING/CANCELLING/LOST/VERSION_UNAVAILABLE` 映射到当前状态；claim 成功后的旧租约记录转 `RUNNING`；存在取消请求的旧活动状态转 `CANCELLED`；将 ENUM 收敛为 `QUEUED/RUNNING/SUCCEEDED/FAILED/CANCELLED`。 | 迁移脚本发现 status ENUM 已是五值时跳过该迁移中的全部语句。若第一次执行中断，不要只凭 ENUM 判断数据映射已完成；先核查数据再决定恢复步骤。 |

## 关键表用途

| 表 | 用途 |
|---|---|
| `process` | 流程目录。缺少此表时 `/svc/processes`、`/api/v1/processes` 查询会产生本次看到的 MySQL 1146。 |
| `process_version` | 流程发布版本和 COS 包元数据。 |
| `agent_device` / `agent_bind_code` | 本机 Agent 绑定、心跳、接收开关和绑定码。 |
| `task_plan` | 固定流程版本、Agent、参数及立即/指定时间/Cron 计划。 |
| `task_execution` | 每次运行记录、状态、输入快照、lease 和结果。 |
| `execution_log` | `PLATFORM/PROCESS` 日志及 eventId 幂等键。 |
| `execution_artifact` | 运行附件的 COS 元数据。 |
| `task_input_file` | Web 上传 Excel 等输入文件的 COS 元数据。 |
| `scheduler_lock` | 多 API Pod 内 Scheduler 的数据库 leader lease。 |
| `audit_event` | 用户/系统关键控制操作审计。 |

## 迁移后核验

在**目标数据库**执行：

```sql
SELECT DATABASE();

SHOW TABLES LIKE 'process';
SHOW TABLES LIKE 'process_version';
SHOW TABLES LIKE 'agent_device';
SHOW TABLES LIKE 'task_plan';
SHOW TABLES LIKE 'task_execution';
SHOW TABLES LIKE 'execution_log';
SHOW TABLES LIKE 'task_input_file';

SHOW CREATE TABLE task_execution;
SHOW CREATE TABLE task_plan;
SHOW CREATE TABLE execution_log;

SELECT COUNT(*) AS process_count FROM process;
```

`task_execution.status` 应显示为 `ENUM('QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED')`；`task_plan.trigger_type` 应包含 `IMMEDIATE`、`SCHEDULED`、`CRON`。`process_count=0` 合法，重点是表存在且 API 可查询。

## 注意

- 在目标库执行迁移，不要把 `RPA_DATABASE_URL`/Nacos 切到本机 SQLite 或错误的 schema。
- SQL 表关联均由应用层校验，没有物理外键。
- DDL 通常隐式提交；迁移前备份，执行中断后先检查 `SHOW CREATE TABLE` 和实际数据状态。
- 历史完整平台 SQL `rpa_platform_schema.sql`、`rpa_platform_schema_v2.sql` 不是当前 MVP 的迁移入口；不要用它们覆盖 `007` 至 `011`。

# 店铺固定 Agent / 共享 Profile 迁移包

## 本次改动

| 对象 | 改动 |
| --- | --- |
| `shop_agent_binding` | 新增店铺与 Agent 绑定、修订号及受控迁移信息 |
| `shop_browser_profile` | 新增共享 Profile、浏览器类型、Profile 与环境代次 |
| `shop_login_config` | 新增登录方式、账号、手机号、OTP 通道、凭据引用及加密密码 |
| `process` | 增加路由策略、配置 JSON、配置修订号，共 3 个字段 |
| `task_plan` | 增加店铺、Profile、路由策略及绑定快照，共 6 个字段 |
| `task_execution` | 增加上述快照及 Profile 代次、浏览器快照，共 8 个字段 |
| 索引 | 三张新表按店铺 SHA-256 唯一；计划、执行增加绑定 ID 索引 |

不维护本地店铺主数据；店铺仍来自上游接口。历史记录保留 `LEGACY`，不改现有 Agent，不回填店铺或登录配置，不搬迁本机浏览器目录。

## 适用范围与前置版本

这是 **015 店铺模块的增量发布包**，不是从任意旧版本升级的全量脚本。适用于已有平台库，MySQL 8.0+ / MariaDB 10.2+；最低必须已有 `process`、`task_plan`、`task_execution`。

部署当前完整应用前，确认以下历史迁移已执行。文件名有重复数字，按完整文件名区分，不能只判断“执行到了 012/014”：

| 前置文件（位于上两级 migrations 目录） | 结构标识 |
| --- | --- |
| `012_pending_assignment.sql` | `task_plan.agent_id` 可空，执行状态包含 `PENDING_ASSIGNMENT` |
| `012_otp_phone_session.sql` | `otp_active_phone_session` 表、`otp_session.expires_at`、`otp_channel.enabled` |
| `013_otp_session_request_id.sql` | `otp_session.request_id`、`ux_otp_session_channel_request` 唯一索引 |
| `014_otp_channel_soft_delete.sql` | `otp_channel.deleted_at` |
| `014_agent_operation_log.sql` | `agent_operation`、`agent_operation_event` 表 |

上述文件不在本包内重复执行，缺项先按仓库迁移入口补齐。不要向已有库执行 `rpa_platform_current_mysql.sql` 充当增量迁移。

## 执行顺序

1. 暂停 API 写入、Scheduler 及 Agent 新任务领取，排空正在执行的任务，并备份目标数据库。
2. 在数据库客户端选择实际目标库，执行 `SELECT DATABASE(), VERSION();` 核对。
3. **同一连接完整执行 `01_upgrade.sql`**，客户端遇错停止，不启用 `--force`。脚本无需创建存储过程。
4. 执行 `02_verify.sql`，应返回 **64 项 PASS**。再核对六张受影响表的 `SHOW CREATE TABLE`，确认既有同名字段类型和索引定义与原始 `015_shop_profile.sql` 一致。
5. 发布应用，再恢复调度与领取；需要店铺目录/密码维护时补齐 Nacos `shop_directory` / `shop_credentials`，模板为 `apps/api/config/nacos/shop-profile.example.yaml`。

从仓库根目录启动 mysql 客户端，连接已配置目标库后执行：

```sql
SOURCE apps/api/migrations/releases/20261207_shop_profile/01_upgrade.sql;
SOURCE apps/api/migrations/releases/20261207_shop_profile/02_verify.sql;
```

客户端必须支持在同一会话运行 `SET` / `PREPARE` / `EXECUTE` / `DEALLOCATE PREPARE`。Navicat、DBeaver 等按完整脚本执行，不只执行光标所在语句。DDL 会隐式提交，不能依赖 `ROLLBACK` 撤销。

## 重跑与回退

- 缺失列或索引才新增，已存在对象按名称跳过；支持中断后重跑，也可补齐早期015缺少的 `password_ciphertext`。不修改历史迁移源文件。
- `CREATE TABLE IF NOT EXISTS` 不会修复已有表的其他结构差异；核对不通过时先定位差异，不继续发布。
- 优先回退应用并保留新增字段。确需删除015结构时，先停写、排空任务，并确认店铺配置/绑定/Profile及新快照均未使用，再调用现有 `app.rpa_platform.shop_migration.downgrade(engine)`；它会先检查 `SHOP_MIGRATION_IN_USE`，只删除015对象。已写入新业务数据时从备份恢复，不直接删表。
- 本次仅交付迁移文件；没有在原业务库执行迁移。

## 已完成验证

在独立临时 MariaDB 10.2.12 库分别验证旧版结构、部分015结构、当前结构：升级重复执行、64项核对、旧流程数据保留、回退后重新升级均通过（3项集成测试）。MySQL 8.0未单独实测。

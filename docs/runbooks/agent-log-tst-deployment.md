# Agent Log TST 接入与回滚

接入分支基于已经从远端获取的 `develop` 提交 `23f24c952a16fae2e16c707c3b0aa1e8892b48d1`。仓库中的 Jenkins 和 Ingress 模板描述 DEV。TST 镜像来源、发布清单和实际入口由发布负责人核对。

## 配置

- FastAPI 使用平台原有的数据库、存储和调度配置。容器用 `python -m app.server`，禁止 Uvicorn 改写代理头。Agent Log 的写入来源固定为 `mcp`。
- Java MCP 沿用其环境配置。上报启用前须确认单写实例与持久化 Outbox 目录，凭据继续由部署环境注入。

## 上线顺序

1. 通过变更审批确认目标 TST 镜像、Nacos Data ID、Group、Namespace 和 MariaDB 基线。核对 `012_pending_assignment.sql`、`012_otp_phone_session.sql`、`013_otp_session_request_id.sql` 和 `014_otp_channel_soft_delete.sql`。备份数据库，使用目标镜像及 TST 已批准配置，在独立迁移作业执行 `python -m scripts.migrate`。命令按完整文件名先执行 OTP 014，再创建 Agent Log 014 的两张表。核对唯一键，保留 OTP 的软删除数据。旧的结构对齐 SQL 不用于这次部署。MySQL/MariaDB 的 DDL 可能隐式提交，不能依赖事务回滚代替备份。
2. 发布前由运维验证 API Ingress、Web 反代、Service 和 Pod 路径均无法绕过网关直达读写接口。仓库的 DEV API Ingress 模板转发根路径，须单独核对该入口对 Agent Log 路径的限制。网关侧验证缺少或使用错误 Basic 时 GET 和 POST 均不转发。未完成防直连验证时暂停发布。
3. 核对外部 `/rpaPlatform/agent-operations` 原样保留查询参数，并转发到内部 `/svc/agent-operations`。发布后核对健康和现有 OTP/RPA 功能。使用部署方批准的连接方式，保留 Java TLS 校验配置。
4. 在获批时间窗先验收 Basic、列表和详情 GET，再验收合成 Agent Log POST。检查 MariaDB、重复补报、Outbox 深度与 `source_ip_origin=tcp-peer`。商品测试走独立授权流程。

## 回滚

先关闭 Java `RPA_AGENT_LOG_UPLOAD_ENABLED`，保留持久化 Outbox 和 OperationStore。由网关下线 Agent Log 读写路由并通过发布平台回滚镜像。保留 014 两张表及已入库日志，旧 API 不依赖它们。数据库恢复由 DBA 根据备份和后续业务写入决定。恢复上报时保留原 Outbox 和事件 ID，且继续使用 `mcp` 来源。

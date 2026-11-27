# Agent Log TST 接入与回滚

接入分支基于已经从远端获取的 `develop` 提交 `23f24c952a16fae2e16c707c3b0aa1e8892b48d1`。仓库中的 Jenkins 和 Ingress 模板描述 DEV。TST 镜像来源、发布清单和实际入口由发布负责人核对。

## 配置

- FastAPI 使用 [Nacos 模板](../../apps/api/config/nacos/agent-log-tst.example.yml)。容器用 `python -m app.server`，禁止 Uvicorn 改写代理头。Kubernetes 使用原有 `RPA_CONFIG_SOURCE=nacos`、`NACOS_SERVER_ADDRESSES`、`NACOS_NAMESPACE`、`NACOS_GROUP`、`NACOS_DATA_ID`、`NACOS_USERNAME` 和 `NACOS_PASSWORD` 注入机制。Nacos 数据库账号及凭据由现有 Secret 管理。
- 本地隔离 `env` 模式可用 `RPA_AGENT_LOG_SHARED_READ_ALL_SOURCES`、`RPA_AGENT_LOG_SHARED_READ_SOURCES`、`RPA_AGENT_LOG_GATEWAY_WRITE_SOURCE_SYSTEM`、`RPA_AGENT_LOG_GATEWAY_WRITE_TRUSTED_PEER_IPS`、`RPA_AGENT_LOG_GATEWAY_WRITE_LINK_ALL_PROCESSES`、`RPA_AGENT_LOG_GATEWAY_WRITE_LINK_PROCESS_IDS`。列表用逗号分隔，布尔值为 `true` 或 `false`。TST 使用 Nacos 的配置段。
- Java MCP 使用 `config/agent-log-tst.example.yml`。设置 `RPA_AGENT_LOG_GATEWAY_BASE_URL`、`RPA_AGENT_LOG_USERNAME`、`RPA_AGENT_LOG_PASSWORD` 和 `RPA_AGENT_LOG_OUTBOX_DIRECTORY`，上报由 `RPA_AGENT_LOG_CAPTURE_ENABLED`、`RPA_AGENT_LOG_UPLOAD_ENABLED` 控制。凭据经 Secret 注入，上报启用前须确认单写实例及持久化 Outbox 目录。

## 上线顺序

1. 通过变更审批确认目标 TST 镜像、Nacos Data ID、Group、Namespace 和 MariaDB 基线。核对 `012_pending_assignment.sql`、`012_otp_phone_session.sql`、`013_otp_session_request_id.sql` 和 `014_otp_channel_soft_delete.sql`。备份数据库，使用目标镜像及 TST 已批准配置，在独立迁移作业执行 `python -m scripts.migrate`。命令按完整文件名先执行 OTP 014，再创建 Agent Log 014 的两张表。核对唯一键，保留 OTP 的软删除数据。旧的结构对齐 SQL 不用于这次部署。MySQL/MariaDB 的 DDL 可能隐式提交，不能依赖事务回滚代替备份。
2. 使用默认关闭配置启动候选，核对健康、现有 OTP/RPA 功能，以及 Agent Log 未启用时的拒绝响应。确认外部 `/rpaPlatform/agent-operations` 原样保留查询参数，并转发到内部 `/svc/agent-operations`，现有 Gateway Basic 覆盖两个 GET 和批量 POST。
3. 运维提供 FastAPI 实际看到的 Gateway TCP 地址及网络隔离证据。分别从非网关节点、现有 API Ingress、Web 反代及可达的 Service 路径做反向验证。伪造 `Forwarded` 或 `X-Forwarded-For` 仍应被拒绝。若 Gateway 与绕过链路共用来源地址，先做网络隔离。`gateway_write` 继续为 `null`，共享读取继续关闭。
4. 修复 TST HTTPS 证书主机名问题，使用接收服务所在网络核验主机名、信任链和 DNS。禁止关闭 Java TLS 校验。之后使用运维确认的 TCP 地址启用统一来源和全流程关联。GET 与 POST 复用同一 TCP 信任配置。若只批准 GET，网关应先限制该批量 POST，Java 上传仍保持关闭。
5. 在获批时间窗先验收 Basic、列表和详情 GET，再单独获批合成 Agent Log POST。检查 MariaDB、重复补报、Outbox 深度与 `source_ip_origin=tcp-peer`。商品测试走独立授权流程。

## 回滚

先关闭 Java `RPA_AGENT_LOG_UPLOAD_ENABLED`，保留持久化 Outbox 和 OperationStore。再将共享读取关闭并将 `gateway_write` 恢复为 `null`，从发布平台回滚镜像与路由配置。保留 014 两张表及已入库日志，旧 API 不依赖它们。需要恢复数据库时由 DBA 根据备份和后续业务写入决定，避免覆盖其它业务数据。恢复上报使用原 Outbox、原事件 ID 和稳定的 `source_system`，避免跨来源重复入库。

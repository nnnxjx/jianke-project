# Agent Log TST 接入与回滚

接入分支基于已经从远端获取的 `develop` 提交 `23f24c952a16fae2e16c707c3b0aa1e8892b48d1`。仓库中的 Jenkins 和 Ingress 模板描述 DEV。TST 镜像来源、发布清单和实际入口由发布负责人核对。

## 配置

- FastAPI 使用 [Nacos 模板](../../apps/api/config/nacos/agent-log-tst.example.yml)。容器用 `python -m app.server`，禁止 Uvicorn 改写代理头。Kubernetes 使用原有 `RPA_CONFIG_SOURCE=nacos`、`NACOS_SERVER_ADDRESSES`、`NACOS_NAMESPACE`、`NACOS_GROUP`、`NACOS_DATA_ID`、`NACOS_USERNAME` 和 `NACOS_PASSWORD` 注入机制。Nacos 数据库账号及凭据由现有 Secret 管理。
- 本地隔离 `env` 模式可用 `RPA_AGENT_LOG_READ_ENABLED`、`RPA_AGENT_LOG_GATEWAY_WRITE_SOURCE_SYSTEM`、`RPA_AGENT_LOG_GATEWAY_WRITE_POST_ENABLED`、`RPA_AGENT_LOG_GATEWAY_WRITE_LINK_ALL_PROCESSES`、`RPA_AGENT_LOG_GATEWAY_WRITE_LINK_PROCESS_IDS`。列表用逗号分隔，布尔值为 `true` 或 `false`。TST 使用 Nacos 的配置段。清除旧版的读取来源列表和全来源开关。`trusted_peer_ips` 也可清除。没有显式设置开关的读写端点保持关闭。
- Java MCP 使用 `config/agent-log-tst.example.yml`。设置 `RPA_AGENT_LOG_GATEWAY_BASE_URL`、`RPA_AGENT_LOG_USERNAME`、`RPA_AGENT_LOG_PASSWORD` 和 `RPA_AGENT_LOG_OUTBOX_DIRECTORY`，上报由 `RPA_AGENT_LOG_CAPTURE_ENABLED`、`RPA_AGENT_LOG_UPLOAD_ENABLED` 控制。凭据经 Secret 注入，上报启用前须确认单写实例及持久化 Outbox 目录。

## 上线顺序

1. 通过变更审批确认目标 TST 镜像、Nacos Data ID、Group、Namespace 和 MariaDB 基线。核对 `012_pending_assignment.sql`、`012_otp_phone_session.sql`、`013_otp_session_request_id.sql` 和 `014_otp_channel_soft_delete.sql`。备份数据库，使用目标镜像及 TST 已批准配置，在独立迁移作业执行 `python -m scripts.migrate`。命令按完整文件名先执行 OTP 014，再创建 Agent Log 014 的两张表。核对唯一键，保留 OTP 的软删除数据。旧的结构对齐 SQL 不用于这次部署。MySQL/MariaDB 的 DDL 可能隐式提交，不能依赖事务回滚代替备份。
2. 使用默认关闭配置启动候选，核对健康、现有 OTP/RPA 功能，以及 Agent Log 未启用时的拒绝响应。确认外部 `/rpaPlatform/agent-operations` 原样保留查询参数，并转发到内部 `/svc/agent-operations`，现有 Gateway Basic 覆盖两个 GET 和批量 POST。
3. 运维在读写关闭时验收网络边界。从非网关网络验证读写路径经 API Ingress、Web 反代、Service 或 Pod 访问均被网络层或代理拒绝。FastAPI 的默认拒绝响应只能证明开关关闭。网关侧验证无 Basic 或错误 Basic 的 GET 和 POST 都不会被转发。防直连未验收时保持两个开关关闭。仓库的 DEV API Ingress 模板转发根路径，不能作为隔离证明。
4. 相关端点验收后分别启用。GET 开启 `read_enabled` 后读取所有来源。POST 配置固定 `source_system`、流程关联范围并开启 `gateway_write.post_enabled`。使用部署方批准的连接方式，保留 Java TLS 校验配置。
5. 在获批时间窗先验收 Basic、列表和详情 GET，再单独获批合成 Agent Log POST。检查 MariaDB、重复补报、Outbox 深度与 `source_ip_origin=tcp-peer`。商品测试走独立授权流程。

## 回滚

先关闭 Java `RPA_AGENT_LOG_UPLOAD_ENABLED`，保留持久化 Outbox 和 OperationStore。再关闭 `read_enabled` 并将 `gateway_write` 恢复为 `null`，从发布平台回滚镜像与路由配置。保留 014 两张表及已入库日志，旧 API 不依赖它们。需要恢复数据库时由 DBA 根据备份和后续业务写入决定，避免覆盖其它业务数据。恢复上报使用原 Outbox、原事件 ID 和稳定的 `source_system`，避免跨来源重复入库。

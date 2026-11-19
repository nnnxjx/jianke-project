# RPA Platform API Nacos 配置

已创建配置：

- Server：`http://172.24.30.15:8848`
- Namespace：`22e429e7-4764-4f69-89ab-e597da783169`
- Group：`jk-mall`
- Data ID：`rpa-platform-api`
- Format：YAML

当前配置字段（已于 2026-09-08 发布到 Nacos）：

```yaml
database:
  host: 172.17.250.112
  port: 3306
  name: rpa_platform
  username: develop
  password: <Nacos 中已配置，本文不重复记录>
  pool_size: 5
  max_overflow: 10
  pool_recycle_seconds: 1800
storage:
  provider: cos
  region: ap-guangzhou
  bucket: rpa-platform-mock
  endpoint: https://cos.ap-guangzhou.myqcloud.com
  artifact_prefix: artifacts/
  execution_prefix: executions/
  signed_url_expire_seconds: 900
  secret_id: MOCK_SECRET_ID
  secret_key: MOCK_SECRET_KEY
scheduler:
  enabled: false
  poll_seconds: 10
  lease_seconds: 30
```

若需通过 Web/API 下载 APK 或 IPA，COS 默认 Bucket 域名会返回 `DownloadForbidden`。需先在 COS Bucket 绑定可访问的自定义域名并完成 DNS CNAME/HTTPS 配置，再将 Nacos `storage.endpoint` 设为该自定义域名（例如 `https://apk-download.example.com`）。API SDK 会把标准 `cos.<region>.myqcloud.com` 识别为 `Endpoint`，把 Bucket 域名或自定义 CNAME 识别为 `Domain`。只有填写配置而未在 COS 绑定域名和 DNS 时，下载仍不可用。

上面的 YAML 是字段格式示例，不表示当前 Nacos 实际值。2026-10-30 通过运行配置读取确认：`storage.provider=cos`、Bucket 为 `rpa-platform-test-1308937102`、Scheduler 已启用。真实 COS 上传/下载和签名 URL 尚未在本次日志迁移中验证；密钥只从 Nacos 读取，不记录在本文。

验证命令：

```powershell
Invoke-WebRequest 'http://172.24.30.15:8848/nacos/v1/cs/configs?dataId=rpa-platform-api&group=jk-mall&tenant=22e429e7-4764-4f69-89ab-e597da783169'
```

响应展示当前配置；禁止将返回内容中的凭据复制到日志或提交到仓库。

`artifact_prefix`/`execution_prefix` 只是同一 COS Bucket 内的对象目录前缀。当前推荐保持 `artifacts/` 与 `executions/`，不需要修改；如需环境隔离，可统一改为 `rpa-prod/artifacts/`、`rpa-prod/executions/`，但只影响新上传对象。

验证结果（2026-09-09）：未设置 `RPA_CONFIG_SOURCE` 时 API 默认读取 Nacos；解析到 `172.17.250.112:3306/rpa_platform`，连接返回 MariaDB `10.2.12`。已在该数据库执行 `007_rpa_mvp_schema.sql`，创建 10 张 RPA 表；表结构核对结果为 0 个物理外键、0 个无字段描述列。目标库 API 查询 `/health`、`/processes`、`/task-plans`、`/executions`、`/agents` 均返回 200。

验证结果（2026-10-30）：通过默认 Nacos 配置连接 `rpa_platform`（MariaDB `10.2.12`），执行 `apps/api/scripts/migrate.py` 应用 `008_execution_log_reliability.sql` 并重复执行验证幂等。`execution_log.event_id VARCHAR(64)`、`payload_hash CHAR(64)` 已存在，唯一索引 `uk_execution_log_event(execution_id,event_id)` 已核验为唯一，日志表物理外键数为 0。迁移只增加字段和唯一索引，未清理或重写日志数据；核验时日志行数为 0。

验证结果（2026-11-02）：显式 live 用例 `apps/api/tests/integration/test_agent_cos_live.py` 已通过当前 Nacos 的真实 MySQL/COS；未替换数据库、COS、DPAPI 和 uv 环境管理。测试中的中心 API 由本地当前代码启动并仅对该实例关闭 Scheduler，不更改 Nacos 配置或操作已有定时任务。验证了 ZIP 实际 COS 上传/读取、绑定码兑换与 DPAPI 存储、立即计划、执行服务心跳/领取、uv 独立 venv、运行中 stdout/stderr 入库、最终结果、完成幂等、运行附件上传下载。测试精确 ID 的记录及 COS 对象在结束后清理并核对。报告：`artifacts/live-agent-20261102/report.json`。

重复验证命令（从仓库根目录运行，需要 Windows 登录会话）：

```powershell
$env:PYTHONPATH='apps/api'
$env:RPA_CONFIG_SOURCE='nacos'
$env:RPA_RUN_MYSQL_LIVE='1'
$env:RPA_RUN_AGENT_COS_LIVE='1'
$env:RPA_LIVE_REPORT='artifacts/live-agent-20261102/report.json'
python -m pytest -p no:asyncio -q apps/api/tests/integration/test_agent_cos_live.py --tb=short
```

这是当前代码通过本地 HTTP API 访问真实依赖的集成验证；部署域名/Ingress/TLS、跨机器网络、Chrome/Sincerely 业务自动化、Cron 多 Pod 接管及升级回滚尚须单独验收。用例启动前要求没有待领取任务，避免现有兼容路由领取其他流程。

真实数据库测试命令：

```powershell
$env:PYTHONPATH='apps/api'
$env:RPA_CONFIG_SOURCE='nacos'
$env:RPA_RUN_MYSQL_LIVE='1'
pytest -p no:asyncio -q apps/api/tests/integration/test_mysql_live.py
```

结果：`1 passed`。该测试使用 Nacos 目标数据库，并在结束时清理测试数据。

Kubernetes 中保持以下启动参数：

```text
RPA_CONFIG_SOURCE=nacos
NACOS_SERVER_ADDRESSES=http://172.24.30.15:8848
NACOS_NAMESPACE=22e429e7-4764-4f69-89ab-e597da783169
NACOS_GROUP=jk-mall
NACOS_DATA_ID=rpa-platform-api
```

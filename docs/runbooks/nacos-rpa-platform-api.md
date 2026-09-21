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

当前 `storage` 为 COS mock 配置，用于 API/Agent 联调。真实配置到位后，在同一个 Nacos Data ID 中替换 `bucket`、`endpoint`、`secret_id`、`secret_key`；字段名称保持不变。

验证命令：

```powershell
Invoke-WebRequest 'http://172.24.30.15:8848/nacos/v1/cs/configs?dataId=rpa-platform-api&group=jk-mall&tenant=22e429e7-4764-4f69-89ab-e597da783169'
```

应能看到 `storage.provider=cos`、`storage.bucket=rpa-platform-mock`、`storage.endpoint=https://cos.ap-guangzhou.myqcloud.com` 和 `scheduler` 节点。

`artifact_prefix`/`execution_prefix` 只是同一 COS Bucket 内的对象目录前缀。当前推荐保持 `artifacts/` 与 `executions/`，不需要修改；如需环境隔离，可统一改为 `rpa-prod/artifacts/`、`rpa-prod/executions/`，但只影响新上传对象。

验证结果（2026-09-09）：未设置 `RPA_CONFIG_SOURCE` 时 API 默认读取 Nacos；解析到 `172.17.250.112:3306/rpa_platform`，连接返回 MariaDB `10.2.12`。已在该数据库执行 `007_rpa_mvp_schema.sql`，创建 10 张 RPA 表；表结构核对结果为 0 个物理外键、0 个无字段描述列。目标库 API 查询 `/health`、`/processes`、`/task-plans`、`/executions`、`/agents` 均返回 200。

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

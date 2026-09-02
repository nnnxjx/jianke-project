# RPA Platform API Nacos 配置

已创建配置：

- Server：`http://172.24.30.15:8848`
- Namespace：`22e429e7-4764-4f69-89ab-e597da783169`
- Group：`jk-mall`
- Data ID：`rpa-platform-api`
- Format：YAML

当前配置字段：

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
```

验证结果：API 的 Nacos 解析器读取成功，使用该配置连接 MySQL 后 `SELECT 1` 返回 `1`。

Kubernetes 中保持以下启动参数：

```text
RPA_CONFIG_SOURCE=nacos
NACOS_SERVER_ADDRESSES=http://172.24.30.15:8848
NACOS_NAMESPACE=22e429e7-4764-4f69-89ab-e597da783169
NACOS_GROUP=jk-mall
NACOS_DATA_ID=rpa-platform-api
```

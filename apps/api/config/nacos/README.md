# Nacos Mock 配置

仓库级配置规范见 [AGENTS.md](../../../../AGENTS.md)。开发、测试、预发布和生产均使用 COS；本文件的 mock JSON 只用于字段结构占位，不代表 API 可以回退到本地文件存储。

`rpa-platform-api.mock.json` 用于本地开发和联调占位，COS 参数均为 mock 值。拿到真实配置后，直接在 Nacos 对应 `dataId/group/namespace` 中替换 `storage` 节点，不需要修改 API 代码。

Nacos 中必须存在以下完整节点：`database`、`storage`、`scheduler`。其中 `storage` 至少包含 `provider: cos`、`region`、`bucket`、`endpoint`、`artifact_prefix`、`execution_prefix`、`signed_url_expire_seconds`、`secret_id`、`secret_key`。

API 默认从 Nacos 读取运行配置；只有单元测试或明确的本地 fixture 才设置 `RPA_CONFIG_SOURCE=env`。

建议环境变量：

```text
RPA_CONFIG_SOURCE=nacos
NACOS_SERVER_ADDRESSES=http://127.0.0.1:8848
NACOS_NAMESPACE=<namespace>
NACOS_GROUP=<group>
NACOS_DATA_ID=rpa-platform-api
```

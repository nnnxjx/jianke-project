# RPA Platform

项目工程规范和设计同步入口： [AGENTS.md](AGENTS.md)。RPA 平台详细设计见 [docs/rpa-platform/README.md](docs/rpa-platform/README.md)。

当前仓库包含 OTP API、React Web、Android OTP App 和后续完整平台组件。

## Runtime Configuration

生产环境使用 Nacos 作为运行配置中心。容器只读取以下启动参数：

- `RPA_CONFIG_SOURCE=nacos`
- `NACOS_SERVER_ADDRESSES`
- `NACOS_NAMESPACE`
- `NACOS_GROUP`
- `NACOS_DATA_ID`
- 可选：`NACOS_USERNAME`、`NACOS_PASSWORD`

MySQL 地址、账号、连接池参数和业务运行参数统一放在 Nacos YAML 中。数据库密码不提交到仓库。

## API Development

```bash
cd apps/api
python -m pytest tests -q -p no:asyncio
RPA_CONFIG_SOURCE=nacos uvicorn app.main:app --reload
```

未设置 `RPA_CONFIG_SOURCE` 时，API 默认读取 Nacos；不要通过未配置的本地 MySQL 默认值启动服务。单元测试会在 `tests/conftest.py` 中显式切换到 SQLite 隔离库；真实数据库测试使用 `RPA_RUN_MYSQL_LIVE=1`。

API 启动时始终创建数据库 Repository，应用工厂也要求显式注入 Repository。

API 启动后可访问：

- Scalar API 文档：`http://localhost:8000/scalar`
- OpenAPI Schema：`http://localhost:8000/openapi.json`

## Docker

```bash
docker build -f apps/api/Dockerfile -t registry.jianke.com/library/rpa-platform-api:latest apps/api
```

## Kubernetes

部署文件位于 `kubernetes/`，详见 [kubernetes/README.md](kubernetes/README.md)。

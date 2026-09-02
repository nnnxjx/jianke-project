# RPA Platform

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

API 启动时始终创建数据库 Repository，应用工厂也要求显式注入 Repository。

API 启动后可访问：

- Scalar API 文档：`http://localhost:8000/scalar`
- OpenAPI Schema：`http://localhost:8000/openapi.json`

## Docker

```bash
docker build -t registry.jianke.com/library/rpa-platform-api:latest .
```

## Kubernetes

部署文件位于 `kubernetes/`，详见 [kubernetes/README.md](kubernetes/README.md)。

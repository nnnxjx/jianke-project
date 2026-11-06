# RPA Platform Kubernetes Deployment

## Files

- `rpa-platform-api.yaml`: API Deployment、Service 和 Ingress。
- `rpa-platform-web.yaml`: Web Deployment、Service 和 Ingress。
- `../apps/api/Dockerfile`: API 镜像构建文件；构建上下文使用 `apps/api/`。
- `../apps/web/Dockerfile`: Web 镜像构建文件。
- `../Jenkinsfile`: 使用公司共享库并行构建两个镜像、发布镜像并应用 Kubernetes 清单。

## Deploy

Jenkins 会把 `$NAMESPACE` 和 `$IMAGE_TAG` 注入清单。手工部署时：

```bash
kubectl -n dev apply -f rpa-platform-api.yaml
kubectl -n dev apply -f rpa-platform-web.yaml
```

## Nacos Bootstrap

Kubernetes 只提供 Nacos 启动参数，运行时数据库和业务配置不写入清单：

- `RPA_CONFIG_SOURCE=nacos`
- `NACOS_SERVER_ADDRESSES=http://172.24.30.15:8848`
- `NACOS_NAMESPACE=22e429e7-4764-4f69-89ab-e597da783169`
- `NACOS_GROUP=jk-mall`
- `NACOS_DATA_ID=rpa-platform-api`

Nacos 配置内容使用 YAML，示例：

```yaml
database:
  host: 172.17.250.112
  port: 3306
  name: rpa_platform
  username: develop
  password: "***"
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

`storage` 是 API、Agent 和 COS 授权接口共用的对象存储配置。当前值是联调 mock，占位密钥不能访问真实 COS；拿到真实配置后只替换 `bucket`、`endpoint`、`secret_id`、`secret_key`，不要修改代码或 Deployment。

启用 Nacos 认证时，通过 Kubernetes Secret 注入 `NACOS_USERNAME` 和 `NACOS_PASSWORD`，不要把密码写入 YAML 清单或 Git。

## Health Check

```bash
curl http://rpa-platform-api.dev.jianke.com/health
curl http://rpa-platform-web.dev.jianke.com/
```

# 08. API、实时通道与错误契约

## API 文档

- Scalar API Reference：`/scalar`
- OpenAPI Schema：`/openapi.json`
- Scalar 页面不加入 OpenAPI 路由列表，仅用于接口浏览和调试。

## 1. 通用请求

请求头：

```text
Authorization: Bearer <token>
X-Request-Id: <client-idempotency-key>
X-Trace-Id: <optional-trace-id>
Content-Type: application/json
```

响应统一包含 `data` 或 `error`、`trace_id`。分页使用 `items`、`next_cursor`、`has_more`。

## 2. 身份和设备

```text
POST /api/v1/auth/login
POST /api/v1/auth/refresh
POST /api/v1/agents/bind/start
POST /api/v1/agents/bind/complete
POST /api/v1/agents/{agent_id}/heartbeat
POST /api/v1/agents/{agent_id}/pause-receive
POST /api/v1/agents/{agent_id}/revoke
GET  /api/v1/agents?status=ONLINE
```

## 3. 流程和版本

```text
GET  /api/v1/processes
POST /api/v1/processes
GET  /api/v1/processes/{id}
PATCH /api/v1/processes/{id}
POST /api/v1/processes/{id}/versions
POST /api/v1/process-versions/{id}/upload-authorize
POST /api/v1/process-versions/{id}/submit
POST /api/v1/process-versions/{id}/publish
POST /api/v1/process-versions/{id}/retire
GET  /api/v1/process-versions/{id}/plan-impact-preview
```

COS 上传采用“两步”：服务端返回短期上传 URL，客户端直传后提交 object key、大小和 SHA-256。服务端异步或同步校验对象。

## 4. 任务计划和执行

```text
GET  /api/v1/task-plans
POST /api/v1/task-plans
GET  /api/v1/task-plans/{id}
PATCH /api/v1/task-plans/{id}
POST /api/v1/task-plans/{id}/trigger
POST /api/v1/task-plans/{id}/pause
POST /api/v1/task-plans/{id}/resume
GET  /api/v1/executions
GET  /api/v1/executions/{id}
POST /api/v1/executions/{id}/cancel
POST /api/v1/executions/{id}/retry
```

### 创建计划请求

```json
{
  "processId": "01P...",
  "name": "抖音处方每日审核",
  "versionPolicy": "LATEST_PUBLISHED",
  "trigger": {"type": "CRON", "expression": "0 9 * * *", "timezone": "Asia/Shanghai"},
  "agent": {"mode": "AUTO", "selector": {"labels": {"office": "gz"}}},
  "browser": {"type": "chrome", "profile": "named:shop-a"},
  "parameters": {"shopName": "A 店", "otpQueue": "shop-a"},
  "retryPolicy": {"maxAttempts": 2}
}
```

### Agent claim 响应

```json
{
  "executionId": "01E...",
  "lease": {"token": "opaque", "generation": 4, "until": "2026-08-13T10:30:00Z"},
  "process": {
    "code": "douyin-prescription",
    "version": "1.3.0",
    "executionMode": "SERIAL",
    "parallelLimitPerAgent": 1,
    "artifact": {"downloadUrl": "https://cos-signed-url", "sha256": "..."}
  },
  "runtime": {"python": "3.12.4", "entrypoint": "src/main.py", "lockfile": "requirements.lock"},
  "parameters": {"serviceUrl": "https://...", "otpQueue": "shop-a"},
  "browser": {"type": "chrome", "profile": "shop-a"},
  "executionToken": "sdk-short-lived-token"
}
```

## 5. Agent 执行接口

```text
POST /api/v1/executions/claim
POST /api/v1/executions/{id}/lease/renew
POST /api/v1/executions/{id}/status
POST /api/v1/executions/{id}/logs:batch
POST /api/v1/executions/{id}/artifacts/authorize
POST /api/v1/executions/{id}/complete
POST /api/v1/executions/{id}/cancel-ack
```

日志批量请求：

```json
{"attempt":1,"fromSeq":42,"toSeq":43,"items":[{"seq":42,"level":"INFO","event":"step.started","message":"..."}]}
```

返回 `ackedSeq`，重复批次返回同一确认。

## 6. SDK OTP 接口

通用 API 直连 AK/SK：

```text
GET   /api/v1/access-keys
POST  /api/v1/access-keys
PATCH /api/v1/access-keys/{credential_id}
POST  /api/v1/access-keys/{credential_id}/rotate
GET   /api/v1/otp/devices
PATCH /api/v1/otp/devices/{device_id}?enabled=true|false
```

AK/SK 是所有需要与 API 直接通信的客户端凭证，不限定 Android。Android 设备绑定是当前已接入的使用场景之一，其他 App、服务或自动化客户端应复用同一套凭证管理与校验机制，并按对应接口权限接入。

创建 AK/SK 请求包含 `name`、`remark`。响应中的 `accessKey` 可持续查看，`secretKey` 只在创建或轮换时返回一次；服务端只保存 SK 的 SHA-256 哈希。停用 AK/SK 时撤销该凭证关联的 API 访问，并同时撤销已经绑定的设备 Token。轮换生成新的 SK，旧 SK 立即失效，但不会重新激活已经撤销的访问令牌。

```text
GET  /api/v1/otp/queues
POST /api/v1/otp/queues
GET  /api/v1/otp/queues/{queue_id}
PATCH /api/v1/otp/queues/{queue_id}
DELETE /api/v1/otp/queues/{queue_id}
GET  /api/v1/otp/queues/{queue_id}/messages?page=1&pageSize=20
POST /api/v1/otp/waits
GET  /api/v1/otp/waits/{wait_id}?timeout=30
POST /api/v1/otp/messages/{message_id}/consume
```

SDK 请求必须携带执行 Token。服务端根据 Token 的 `execution_id` 读取已授权 OTP 队列。Windows Agent Token 不能调用这些接口。

Android 绑定与上报：

```text
POST /api/v1/otp/devices/bind
GET  /api/v1/otp/device/queues
POST /api/v1/otp/device/channels
POST /api/v1/otp/device/messages
```

`POST /otp/devices/bind` 使用 AK/SK 和设备名称换取 `deviceId`、`deviceToken`。后续三个设备接口使用 `Authorization: Bearer <deviceToken>`，App 不在短信请求中重复携带 SK。队列接口返回服务端可用队列；通道接口注册手机号、队列 ID、发送方、关键字和验证码正则，并把通道归属到当前设备；消息接口使用设备身份生成幂等消息，只允许写入当前设备注册的通道。

队列 ID 由服务端自动生成，格式为 `queue-` 加 32 位小写 UUID4 十六进制字符串，例如 `queue-550e8400e29b41d4a716446655440000`。`queue-` 前缀用于快速区分队列资源 ID 与消息、会话等其他资源 ID；ID 创建后保持不变。队列列表支持可选查询参数 `keyword`，由服务端匹配队列 ID 或名称。队列创建/更新字段：`queueName`、`consumeOrder`（`FIFO`/`LIFO`）、`remark`、`messageTtlMinutes`（分钟）。`queueName` 去除首尾空格后必须唯一；新增或修改时与其他队列重名返回 `409` 和 `QUEUE_NAME_EXISTS`。队列响应包含 `pendingCount`、`consumedCount`、`messageTtlMinutes` 和固定 `status: ACTIVE`。消息分页响应包含消息 ID、状态、入队时间、失效时间、消费时间、消费者、发送方和内容。消息超过队列 TTL 后自动标记为 `EXPIRED`，消费接口返回 `OTP_EXPIRED`（410）。

## 7. 实时通道

- `GET /api/v1/realtime/events`：WebSocket，设备、任务状态、计划告警。
- `GET /api/v1/executions/{id}/logs/stream`：SSE，支持 `Last-Event-ID`。
- 断线不影响事实状态；客户端必须重新 GET 详情并从 seq/cursor 补齐。

## 8. 错误码

| HTTP | code | 说明 | 客户端行为 |
|---:|---|---|---|
| 400 | `VALIDATION_ERROR` | 请求字段不合法 | 定位字段并修改 |
| 401 | `TOKEN_EXPIRED` | Token 失效 | 刷新或重新绑定 |
| 401 | `ACCESS_KEY_INVALID` | AK/SK 无效或已停用 | 重新生成或启用凭证 |
| 401 | `DEVICE_TOKEN_INVALID` | 设备 Token 无效或已撤销 | 使用有效 AK/SK 重新绑定 |
| 403 | `DEVICE_CHANNEL_FORBIDDEN` | 当前设备不拥有目标通道 | 停止上报并重新注册通道 |
| 403 | `FORBIDDEN` | 无资源权限 | 停止重试 |
| 404 | `RESOURCE_NOT_FOUND` | 资源不存在 | 刷新页面 |
| 409 | `IDEMPOTENCY_CONFLICT` | 幂等键内容不同 | 显示并人工处理 |
| 409 | `LEASE_FENCED` | lease 已过期 | 停止写入，重新查询 |
| 409 | `OTP_ALREADY_CONSUMED` | 验证码已消费 | 业务决定重发 |
| 422 | `CONFIGURATION_ERROR` | 参数不兼容 | 修复计划 |
| 423 | `VERSION_UNAVAILABLE` | 版本不可用 | 修改指定版本 |
| 429 | `RATE_LIMITED` | 请求过多 | 按 Retry-After 退避 |
| 500 | `INTERNAL_ERROR` | 服务端错误 | 有边界地重试并带 request_id |

## 9. 幂等规则

- 创建流程版本：`tenant + process + version`。
- 触发计划：客户端 `X-Request-Id`。
- Cron 生成：`plan + scheduled_fire_time`。
- Android 上报：设备生成 `idempotency_key`。
- 日志：`execution + attempt + seq`。
- 完成任务：同一 execution 只接受首次合法结果。

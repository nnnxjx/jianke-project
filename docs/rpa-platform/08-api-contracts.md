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
POST /api/v1/agents/{agent_id}/unbind
DELETE /api/v1/agents/{agent_id}
GET  /api/v1/agents?status=ONLINE
```

## 3. 流程和版本

可选结果采集（2026-11-03）：manifest.outputs.enabled 缺省 false，只接受 YAML boolean；非对象 outputs 或非布尔 enabled 返回 OUTPUTS_CONFIG_INVALID。显式 true 才要求 resultSchema 文件并校验 JSON；false/缺省忽略遗留 Schema。inspect/version/claim 返回 resultEnabled；关闭时 resultSchema 为 null。complete 的 output 可空，按绑定版本开关决定保存或忽略；TaskExecution.outputSnapshot 可空。非零 exitCode 不能以 SUCCEEDED 完成；已启用结果的 FAILED 执行可保留合法 output 供诊断。既有版本不批量改写，旧的仅 resultSchema 配置不隐式启用。

时间契约补充（2026-11-02）：Agent 绑定码 `expiresAt` 使用带 `Z` 的 UTC ISO 8601 字符串，有效期保持 10 分钟；不得将 UTC 数据库值直接序列化为无时区字符串。Web 固定以 `Asia/Shanghai` 展示并标注北京时间，兼容读取历史无时区 UTC 响应。

MVP 的流程创建必须带首个版本包。流程状态由版本状态派生，不提供流程级启停接口；版本详情负责状态编辑和删除。

```text
GET  /api/v1/processes
POST /api/v1/processes/with-version
GET  /api/v1/processes/{id}
PATCH /api/v1/processes/{id}
DELETE /api/v1/processes/{id}
POST /api/v1/processes/{id}/versions
POST /api/v1/processes/{id}/versions/upload
GET  /api/v1/processes/{id}/versions
PATCH /api/v1/process-versions/{id}/status
DELETE /api/v1/process-versions/{id}
POST /api/v1/process-versions/{id}/upload-authorize
POST /api/v1/process-versions/{id}/submit
POST /api/v1/process-versions/{id}/publish
POST /api/v1/process-versions/{id}/retire
GET  /api/v1/process-versions/{id}/plan-impact-preview
```

完整平台 COS 上传采用“两步”：服务端返回短期上传 URL，客户端直传后提交 object key、大小和 SHA-256。MVP 流程首版本使用 multipart 直接提交 ZIP，由 API 完成校验、COS 写入和版本入库。

`POST /api/v1/processes/with-version` 使用 multipart 字段 `package`，该字段必填。`rpa.yaml` 是首建流程的事实来源：`code/version` 必须存在，`name/description/owner` 存在时由服务端采用；兼容字段只用于旧客户端传递相同值或在 manifest 缺少可选字段时提供缺省值，若与包内已有值不同则返回 `MANIFEST_METADATA_MISMATCH`。服务端同时校验入口、lock 文件及 `schemas/result.json`，成功后版本直接为 `PUBLISHED`。`PATCH /process-versions/{id}/status` 只接受 `PUBLISHED` 或 `RETIRED`；删除最后一个版本会删除流程并返回 `processDeleted=true`。流程列表响应返回 `latestVersion`、`versionList`、`versionCount`、`latestVersionStatus`、`createdAt`、`updatedAt`，其中 `versionList` 为版本号按 `/` 拼接的展示字段。

`POST /api/v1/processes/package/inspect` 接收一个 ZIP，仅做包校验和元数据预览，不写数据库、不写 COS。创建页面必须先调用或等价地在前端读取该结果，再提交完整包；服务端最终仍以包内 manifest 为准。

`POST /api/v1/processes/{id}/versions/upload?version={version}` 使用 multipart `package`。首次发布返回 `201`。同一流程再次上传相同版本号返回 `422 VERSION_ALREADY_EXISTS`，已发布版本的 ZIP 和任务绑定保留。包内流程编码或版本不匹配时仍拒绝发布。

旧的 `POST /api/v1/processes` 仅返回 `PACKAGE_REQUIRED`，不再创建空流程；所有新流程必须使用 `with-version` 一次提交 ZIP 和首版本。

## 4. 任务计划和执行

### 桌面 Agent 安装包分发

`GET /api/v1/desktop-agent/releases/latest` 返回最新版本与可用安装格式元数据；`GET /api/v1/desktop-agent/releases/latest/{format}` 下载 `nsis`（EXE）或 `msi` 安装包。安装包对象保存在共用 `artifact_prefix` 下的 `desktop-agent/<version>/<sha256>/<filename>`，最新清单位于 `desktop-agent/latest.json`；API 不向 Web 暴露 COS key。发布通过 `apps/desktop-agent/scripts/publish-cos.py` 完成。

Android OTP APK 分发：`GET /api/v1/android-otp/releases/latest` 返回版本、文件名、大小、SHA-256 和下载地址；`GET /api/v1/android-otp/releases/latest/apk` 下载 APK。对象保存在共用 `artifact_prefix` 下的 `android-otp/<version>/<sha256>/<filename>`，最新清单位于 `android-otp/latest.json`。发布脚本 `apps/android-otp/scripts/publish-cos.py` 先上传 APK，再更新清单。清单缺失返回 `ANDROID_OTP_RELEASE_NOT_FOUND`（404），清单无效返回 `ANDROID_OTP_RELEASE_INVALID`（500），对象缺失返回 `ANDROID_OTP_PACKAGE_NOT_FOUND`（404），对象不可用返回 `ANDROID_OTP_PACKAGE_UNAVAILABLE`（502），大小或 SHA-256 不匹配返回 `ANDROID_OTP_PACKAGE_INTEGRITY_FAILED`（500）。

```text
POST /svc/task-input-files
GET  /api/v1/task-plans
POST /api/v1/task-plans
POST /api/v1/task-input-files
DELETE /api/v1/task-input-files/{fileId}
GET  /api/v1/task-plans/{id}
PATCH /api/v1/task-plans/{id}
POST /api/v1/task-plans/{id}/trigger
POST /api/v1/task-plans/{id}/pause
POST /api/v1/task-plans/{id}/resume
GET  /api/v1/executions
GET  /api/v1/executions/{id}
POST /api/v1/executions/{id}/cancel
POST /api/v1/executions/{id}/retry
POST /api/v1/executions/{executionId}/input-files/{fileId}/download
```

`POST /svc/task-input-files` 接收 multipart 字段 `processId`、`expectedVersionId`、`parameterName`、`file` 和可选 `username`；用于外部网关按 `/svc` 路由代理上传。`username` 为空时记录为 `system`。Excel 引用随后作为 JSON `parameters` 字段传给 `/svc/processes/{processId}/tasks`。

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

当前 MVP 契约：批量请求为 `{agentId, leaseToken, leaseGeneration, entries}`，每批最多 100 条、512 KiB。日志条目使用 camelCase：`eventId/eventTime/logSource/level/event/message/step/fields`；单条 message 上限 16,000 字符，fields JSON 上限 32 KiB。脚本输出统一为 `PROCESS`，平台和执行服务自身事件为 `PLATFORM`。eventId 最长 64 字符；相同 ID/内容是幂等重试并被确认，ID 相同而内容不同时返回 `LOG_EVENT_CONFLICT`。旧的 snake_case 字段及无 eventId 请求继续兼容，但无 ID 不保证重试幂等。响应返回 `acknowledgedEventIds`。

日志查询支持 `afterSeq`、`limit`（默认 100、最大 500）、`logSource`、`level`、`keyword`、`event`、`fromTime`、`toTime`，返回 `nextCursor/hasMore`。Web 执行详情以 `afterSeq/nextCursor/hasMore` 实现服务端游标分页，默认请求 `limit=10`，并支持 30、50、100。终态后 24 小时允许原 Agent 使用原 token/generation 补报；已撤销设备或无效凭证不允许补报。本期不新增服务端日志脱敏处理。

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
GET  /api/v1/otp/device/channels
GET  /api/v1/otp/device/channels/{channel_id}
PATCH /api/v1/otp/device/channels/{channel_id}
POST /api/v1/otp/device/channels/{channel_id}/retire
POST /api/v1/otp/device/messages
```

> 说明：`POST /otp/device/channels` 与 `POST /otp/device/messages` 为当前已实现接口；channel 列表、详情、更新、退役四个接口为本期改造目标（本期已实施，MySQL live 已验证、真机待验证），字段和错误码以本节改造说明为准。

`POST /otp/devices/bind` 使用 AK/SK 和设备名称换取 `deviceId`、`deviceToken`。设备接口使用 `Authorization: Bearer <deviceToken>`，App 不在短信请求中重复携带 SK。队列接口返回服务端可用队列；通道接口注册手机号、队列 ID、发送方、关键字和验证码正则，并把通道归属到当前设备；消息接口使用设备身份生成幂等消息，只允许写入当前设备注册的通道。

### OTP 单手机号多队列改造（本期已实施，MySQL live 已验证、真机待验证）

本期 D01–D09 全部采纳评审稿推荐方案。Service 端新增 channel 生命周期接口，均使用设备 Token 身份并记录设备操作来源；创建设备 channel 时校验队列存在（不存在返回 `404 / QUEUE_NOT_FOUND`），不再静默自动建队列。旧管理端兼容接口 `POST /otp/channels` 保留自动建队列，仅用于测试／迁移。

- `GET /api/v1/otp/device/channels`：只返回当前设备未退役的 channel，含 `channelId`、`phoneNumber`、`queueId`、`senderPattern`、`keywordPatterns`、`codeRegex`、`ttlSeconds`、`matchMode`、`deviceId`，供 App 恢复配置。
- `GET /api/v1/otp/device/channels/{channel_id}`：返回单条 channel 详情，非当前设备返回 `DEVICE_CHANNEL_FORBIDDEN`。
- `PATCH /api/v1/otp/device/channels/{channel_id}`：部分更新匹配规则，省略的字段保持原值（不传 `codeRegex` 不会清空、不传 `ttlSeconds` 不会重置）；手机号和队列归属不可修改。已退役 channel 返回 `422 / CHANNEL_RETIRED`。重复保存按已确认的唯一性规则幂等处理，不无条件创建新 channel。
- `POST /api/v1/otp/device/channels/{channel_id}/retire`：停用／退役 channel；有消息或历史 Session 的 channel 优先逻辑退役并保留历史关联；重复退役幂等（幂等重试不返回 404）。
- `GET /api/v1/otp/queues/{queue_id}/channels`：返回该队列未退役的关联通道（手机号、设备、发送方匹配、关键字、有效期），供 Web 队列详情展示与排障；本期只读，不新增 Web channel 管理菜单。
- `DELETE /api/v1/otp/queues/{queue_id}`：队列下仍有启用中的通道返回 `409 / QUEUE_IN_USE`；仅剩已退役通道时，先把这些通道软删除（`otp_channel.deleted_at`）以保留消息／会话历史，再删除队列行。
- 队列消息响应包含 `channelId`，便于在消息列表定位上报通道。
- `POST /api/v1/otp/device/messages`：上报仍带 `idempotencyKey`、`channelId`、`sender`、`body`；同键同内容重试幂等成功，同键不同 `channelId` 或内容返回 `409 / IDEMPOTENCY_CONFLICT`，不返回另一个 channel 的成功结果。跨设备、已失效或已退役 channel 写入被拒绝。
- Session 创建支持 `timeoutSeconds`（服务端校验 1–600 秒并存储到期时间）；同手机号占用竞争返回 `409 / PHONE_BUSY`，同 channel 仍返回 `CHANNEL_BUSY`。可选 `requestId`（≤64 字符）作为幂等键：同 channel 且同 `requestId` 的活动 Session 直接返回同一 `sessionId`；Session 到期、关闭或消费后再次复用该键会创建新 Session。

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
| 409 | `IDEMPOTENCY_CONFLICT` | 幂等键复用了不同的 channel 或内容 | 显示并人工处理 |
| 409 | `LEASE_FENCED` | lease 已过期 | 停止写入，重新查询 |
| 409 | `LOG_EVENT_CONFLICT` | 相同 eventId 的规范化内容不一致 | 保留本地记录并报告协议冲突 |
| 409 | `LOG_REPLAY_EXPIRED` | 终态日志补报超过 24 小时 | 停止重试并保留本地诊断数据 |
| 422 | `LOG_BATCH_TOO_LARGE` | 日志批次数量或字节数超限 | 拆分批次 |
| 422 | `LOG_ENTRY_INVALID` | 日志字段或 message 超限 | 修正单条日志 |
| 422 | `LOG_FIELDS_INVALID` | fields 不是 JSON 对象或超过 32 KiB | 缩减结构化上下文 |
| 422 | `LOG_QUERY_INVALID` | 游标、筛选或 limit 不合法 | 修正查询参数 |
| 409 | `OTP_ALREADY_CONSUMED` | 验证码已消费 | 业务决定重发 |
| 409 | `CHANNEL_BUSY` | 同一 channel 已有活动 Session | 等待或稍后重试 |
| 409 | `PHONE_BUSY` | 同一规范化手机号已有活动 Session（本期已实施，MySQL live 已验证、真机待验证） | 不触发发送验证码；稍后重试或由业务流程决定退避 |
| 404 | `CHANNEL_NOT_FOUND` | channel 不存在 | 刷新列表后重试 |
| 404 | `SESSION_NOT_FOUND` | Session 不存在或已关闭 | 重新创建 Session |
| 404 | `QUEUE_NOT_FOUND` | 队列不存在（创建设备 channel 时校验） | 先在 Web 创建队列 |
| 408 | `OTP_TIMEOUT` | 等待验证码超时 | 重新发起流程 |
| 410 | `OTP_EXPIRED` | 消息已过期 | 停止消费，重新发起流程 |
| 410 | `OTP_SESSION_EXPIRED` | Session 已到服务端到期时间，锁已释放 | 停止轮询，重新发起流程 |
| 422 | `CHANNEL_RETIRED` | channel 已退役，禁止写入或更新 | 新建规则后重试 |
| 422 | `PARAMETERS_INVALID` | 参数不符合固定流程版本 Schema | 修复计划参数 |
| 422 | `PACKAGE_REQUIRED` | 新流程必须提交 ZIP 首版本包 | 使用 `with-version` 提交包 |
| 422 | `PACKAGE_ZIP_INVALID` | ZIP 无法读取或包含不安全路径 | 重新构建流程包 |
| 422 | `MANIFEST_IDENTITY_REQUIRED` | `rpa.yaml` 缺少 code/version | 补齐 manifest 后重新打包 |
| 422 | `MANIFEST_IDENTITY_MISMATCH` | 外部 code/version 与包内值不一致 | 以包内值为准 |
| 422 | `VERSION_ALREADY_EXISTS` | 该流程版本已存在 | 查看已有版本或使用新版本号 |
| 422 | `MANIFEST_METADATA_MISMATCH` | 外部可选元数据与包内值不一致 | 删除覆盖字段或修正 manifest |
| 422 | `PACKAGE_RUNTIME_FILE_MISSING` | 入口或 lock 文件缺失 | 按 manifest 补齐文件 |
| 422 | `RESULT_SCHEMA_REQUIRED` | 缺少 schemas/result.json | 添加结果 Schema |
| 422 | `OUTPUTS_CONFIG_INVALID` | outputs 非对象或 enabled 非布尔值 | 配置 enabled: true/false，或省略 outputs |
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


## 拼多多非药商品流程（2026-09-18）

新增独立流程包 `processes/pdd-non-drug-sale`，使用 DrissionPage 接入 Agent 的 CDP 浏览器。输入为 Excel 路径及明确的售价规则；一行商品对应一个单规格商品。按商品名搜索分类、选择弹窗首项、等待分类加载、选择精确品牌，再填写图片、标题、库存、价格、规格编码并提交。完整契约见 [13-pdd-non-drug-sale.md](13-pdd-non-drug-sale.md)。本次不变更平台 Web、后端 API、数据库或表结构。SDK 本地运行能力现包含 OTP、控制台日志与浏览器直启；日志 JSON/text 均只写 stdout，Agent 的结构化上报和附件上报属于后续扩展。


## SDK 本地运行更新（2026-09-20）

以 [14-sdk-local-runtime.md](14-sdk-local-runtime.md) 为本地运行、控制台日志与浏览器启动的现行契约。PDD 1.1.0 使用 SDK 本地直启，无需 RPA_BROWSER_SPEC_FILE。控制台日志包含系统/业务分类与商品上下文；结果改为 logOutput=console 和 executionId。旧文中的日志文件及强制 CDP 配置仅描述 1.0.0。平台托管、日志补报为后续扩展；本次 Web、HTTP API 与数据库表结构不变。


## 中文用户名传输修复（2026-11-03）

操作者用户名不使用 HTTP Header，统一通过 URL query 参数 `username` 传递。客户端按 UTF-8 URL 编码，服务端框架解码后保存用户名原文。缺失或空白返回 `USERNAME_REQUIRED`。外部网关负责统一认证，RPA API 不增加 SVC 专用认证。

## 外部网关 SVC 接口

SVC 路由供外部统一认证网关查询可用流程并创建立即任务。外部网关负责认证；这两个路由不要求 RPA 专用认证头。请求和响应使用 JSON（GET 无请求体），字段使用 camelCase。任务由平台自动分配给兼容 Agent 中活动任务总量最少者；Agent 正在执行时仍可分配，新任务在该 Agent 队列中等待。

### 查询可用流程

```text
GET /svc/processes
```

成功响应为 `200`：

```json
{
  "items": [
    {
      "id": "01PROCESS...",
      "code": "inventory-audit",
      "name": "库存审核",
      "description": "每日库存检查",
      "owner": "运营组",
      "latestVersionId": "01VERSION...",
      "latestVersion": "1.2.0",
      "parameterSchema": {
        "type": "object",
        "required": ["shopName"],
        "properties": {"shopName": {"type": "string", "title": "店铺名称"}}
      },
      "resultEnabled": false
    }
  ]
}
```

仅返回启用且存在 `PUBLISHED` 版本的流程；`latestVersionId`、`latestVersion` 和 `parameterSchema` 均来自最新已发布版本。`parameterSchema` 为 JSON 对象，`resultEnabled` 表示该版本是否启用结果采集。响应不包含 COS object key、上传地址或凭证。无可用流程时返回 `{"items": []}`。

### 创建立即任务

```text
POST /svc/processes/{processId}/tasks
Content-Type: application/json
```

所有字段（包括可选的 `username` 和 `requestId`）均放在 JSON body，不从 query 或用户名 Header 读取。外部网关认证信息按网关部署约定传递，RPA SVC 路由本身不校验额外认证头。

请求字段：

| 字段 | 类型 | 必填 | 约束与默认值 |
|---|---|---:|---|
| `agentId` | string | 否 | 兼容字段；省略时按活动任务总量将任务分配给负载最少的兼容 Agent。 |
| `username` | string | 否 | 最长 128 字符；省略或去除首尾空白后为空时，`createdBy` 使用 `system`。 |
| `requestId` | string | 否 | 最长 128 字符；用于逻辑请求幂等。省略或空白时服务端生成。重试同一逻辑操作应复用同一值。 |
| `expectedVersionId` | string | 否 | 客户端基于某版参数 Schema 构造请求时传入；若最新发布版本已变化，返回版本冲突。 |
| `name` | string | 否 | 1 至 128 字符；省略时按 `流程名称-北京时间YYYYMMDD-HHmmss-六位标识` 生成。 |
| `parameters` | object | 否 | 默认 `{}`；按最终绑定版本的 `parameterSchema` 校验。 |
| `browser` | object | 否 | 缺省为 `{type: sincerely, headless: false, profileMode: named, profileName: default, downloadPolicy: task_directory}`。 |

示例：

```json
{
  "username": "网关操作员",
  "requestId": "gateway-inventory-audit-20261106-001",
  "expectedVersionId": "01VERSION...",
  "name": "广州店库存审核",
  "parameters": {"shopName": "广州店"},
  "browser": {"type": "chrome", "profileMode": "named", "profileName": "shop-a"}
}
```

成功返回 `201 Created`：

```json
{
  "processId": "01PROCESS...",
  "processVersionId": "01VERSION...",
  "taskPlanId": "01PLAN...",
  "executionId": "01EXECUTION...",
  "agentId": "01AGENT...",
  "taskName": "库存审核-20261106-103012-ABC123",
  "status": "QUEUED"
}
```

SVC 不指定 Agent 时先创建 `PENDING_ASSIGNMENT`。Scheduler 仅从在线、30 秒心跳有效、允许领取且无 `RUNNING` 执行的 Agent 中按 `QUEUED + RUNNING` 执行数升序选择，任务量相同时按 Agent ID 稳定排序；无候选时保持待分配，不拒绝任务创建。

服务端选择请求处理时最新的 `PUBLISHED` 版本，在同一创建事务中校验 `expectedVersionId`、参数 Schema 及输入文件引用，然后创建 `IMMEDIATE` 计划和唯一一次 `PENDING_ASSIGNMENT` 执行；Scheduler 分配后写入计划及执行 `agentId` 并转 `QUEUED`。创建者用户名按前述规则写入审计和 `createdBy`。相同 `requestId` 的重试返回已创建的计划/执行标识，不重复创建。该接口不提供周期调度参数。

任务名称候选格式：

| 候选 | 示例 | 说明 |
|---|---|---|
| **流程名 + 北京时间 + 短标识（当前默认）** | `库存审核-20261106-103012-ABC123` | 易读且可区分同秒请求 |
| 流程名 + 网关请求编号 | `库存审核-gateway-001` | 需网关传 `requestId`，便于按调用方追踪 |
| 流程名 + Agent 名 + 时间 | `库存审核-执行机器01-20261106-103012` | 适合人工按机器筛查 |

错误响应使用稳定 `code`；参数 Schema 错误响应另含 `details`：

| HTTP | code | 触发条件 |
|---:|---|---|
| 404 | `PROCESS_NOT_FOUND` | 路径中的流程不存在。 |
| 404 | `AGENT_NOT_FOUND` | Agent 不存在或已撤销。 |
| 409 | `PROCESS_DISABLED` | 流程已禁用。 |
| 409 | `TASK_PLAN_VERSION_CHANGED` | 提交的 `expectedVersionId` 与当前最新已发布版本不一致。 |
| 422 | `PUBLISHED_VERSION_NOT_FOUND` | 流程没有可用的已发布版本。 |
| 422 | `PARAMETERS_INVALID` | `parameters` 不符合绑定版本 Schema；响应 `details` 包含错误路径和原因。 |
| 422 | `PARAMETER_SCHEMA_INVALID` | 绑定版本的参数 Schema 无效。 |
| 409 / 422 | `INPUT_FILE_*` | 输入文件引用、归属或绑定校验失败；具体错误码及状态码见“带类型参数与 Excel 输入”。 |
| 422 | `REQUEST_VALIDATION_FAILED` | Content-Type、JSON 结构或字段长度/类型不符合请求模型；`details` 不包含原始请求体/上传文件内容。 |

`GET /svc/processes` 仅返回 `200`。`POST` 成功为 `201`；错误响应不创建计划或执行。SVC 不指定 Agent 时先创建 `PENDING_ASSIGNMENT` 执行，Scheduler 仅从 ONLINE、心跳 30 秒内有效、`receive_enabled=true` 且当前无 `RUNNING` 执行的 Agent 中选择，按 `QUEUED + RUNNING` 负载升序、Agent ID 稳定排序。分配后绑定计划和执行并转为 `QUEUED`；无候选时保持待分配，不返回 `NO_AVAILABLE_AGENT`。


## 从流程创建任务与入参校验（2026-11-03）

流程列表和流程详情提供“创建任务”，禁用流程禁止创建。复用任务计划页面的创建弹窗，并预选流程；RPA 主菜单显示流程、任务计划、机器人管理和客户端安装包入口，执行详情从任务计划访问。
创建时读取最新 PUBLISHED 版本的 parameterSchema，展示版本号、必填标记、中文说明、默认值。基础类型使用表单控件；对象/数组使用 JSON 编辑。服务端按最终绑定版本再次校验 JSON Schema（required/type/enum/范围/嵌套等），失败时不写入计划或执行，返回 422 PARAMETERS_INVALID 和 details（path/message）。Schema 无效返回 PARAMETER_SCHEMA_INVALID。
客户端提交 expectedVersionId，服务端在创建事务中选择最新 PUBLISHED；若预览版本已变化，返回 409 TASK_PLAN_VERSION_CHANGED，要求重载并核对参数。创建成功固定绑定版本，后续发布不改变该计划。
立即一次性任务使用 IMMEDIATE，创建后只生成一次执行；周期定时任务使用 CRON，Cron 必填并校验，固定北京时间。任务计划列表将类型相关时间统一映射到 executionTime；Cron、scheduledAt、nextFireAt 仍属于 API 调度契约。一次性任务不展示暂停/恢复周期调度操作。参数文件路径指向执行 Agent 机器，平台不验证本机文件存在。
用户已确认：一次性任务可立即执行（IMMEDIATE）或指定时间执行一次（SCHEDULED）；周期任务使用 CRON。SCHEDULED 使用 scheduledAt（必须带时区且晚于当前时间），前端按北京时间解释所选时间，后端转 UTC 存储 scheduled_at DATETIME(6)。非 SCHEDULED 禁止 scheduledAt；非 CRON 禁止 cronExpression。Scheduler 到期只生成一次执行，并原子完成已触发状态/next_fire_at 清空，暂停与恢复保留原定时间，已触发后禁止恢复。Web 计划表格仅展示统一执行时间、绑定版本号与状态；创建后版本固定。数据库迁移 009 扩展类型枚举、增加 scheduled_at 中文描述并更新 CHECK，保留无外键及索引规范。


### 创建任务错误码

| HTTP | code | 含义 |
|---|---|---|
| 422 | PARAMETERS_INVALID | 入参不符合绑定版本 Schema，details 返回 path/message |
| 422 | PARAMETER_SCHEMA_INVALID | 版本参数定义无效 |
| 409 | TASK_PLAN_VERSION_CHANGED | 预览版本已变化，重载并核对参数 |
| 422 | SCHEDULED_TIME_INVALID | 单次指定执行时间缺失、无时区或不晚于当前时间 |
| 422 | SCHEDULED_TIME_FORBIDDEN | 非 SCHEDULED 却传入 scheduledAt |
| 422 | CRON_EXPRESSION_REQUIRED_OR_FORBIDDEN | Cron 字段与触发类型不匹配 |
| 422 | CRON_EXPRESSION_INVALID | Cron 格式或取值无效，要求五段 |
| 409 | TASK_PLAN_ALREADY_TRIGGERED | 已触发的单次任务禁止恢复 |
| 409 | TASK_PLAN_NOT_SCHEDULABLE | 立即任务没有周期调度可暂停/恢复 |

POST /api/v1/task-plans 字段为 processId、expectedVersionId（可选预览并发校验）、agentId、name、triggerType、cronExpression、scheduledAt、parameters、browser。SCHEDULED 的 scheduledAt 必须为带时区的 ISO 8601；响应返回 scheduledAt/nextFireAt/lastFireAt（可空，非空为带 Z 的 UTC）。立即任务返回 executionId；延期任务创建时不生成执行。

`GET /api/v1/task-plans` 与单计划响应保留 `processVersionId` 供接口关联，同时返回 `processVersion`（绑定版本号）和统一展示字段 `executionTime`。`executionTime` 按 SCHEDULED 的 `scheduled_at`、CRON 的 `next_fire_at`、IMMEDIATE 的 `created_at` 计算并以 UTC `Z` 返回；未设置时为 null。Web 计划列表以版本号和单一执行时间列展示，不需要逐计划查询版本详情。


## 带类型参数与 Excel 输入（2026-11-03）

参数使用 JSON Schema 标准类型 string/integer/number/boolean/object/array，properties 的命名字段须声明 type（或 $ref/组合 Schema）。Excel 字段定义为 type:string + format:excel，不使用非标准 type:excel；Web 显示类型并提供上传控件，仍兼容手填 Agent 本地路径。旧已发布版本的 string excelPath 视为 Excel 字段，保留原版本快照不改写。

例如流程 manifest 的参数契约：

```yaml
parameters:
  type: object
  required: [excelPath, limit]
  properties:
    excelPath:
      type: string
      format: excel
      title: 商品 Excel
    limit:
      type: integer
      minimum: 1
```

CLI、发布 API 和任务 API 均拒绝 properties 中缺少 type 的字段，或非 JSON Schema 的自定义 type。Web 按 Schema 类型显示表单并在提交前验证；API 按版本快照再次验证，JSON parameters 必须为对象。
上传链路：Web multipart POST /api/v1/task-input-files（processId、expectedVersionId、parameterName、file）；校验真实 XLSX/XLS 工作簿、扩展名、20 MiB 限制后上传 COS，保存 task_input_file 元数据，返回 reference=rpa-file://ID。计划/执行参数快照保存引用字符串，服务端核对文件所属版本、参数名和上传用户名，不接收任意 COS key/URL；定时任务重复使用相同不可变文件。
Agent claim 返回 inputFiles 元数据；下载使用 POST /api/v1/executions/{executionId}/input-files/{fileId}/download，携带 agentId/leaseToken/leaseGeneration。服务器校验当前租约及执行快照实际引用该文件。Agent 下载并核对 SHA-256/字节数，保存到本次执行 input-files 目录；仅运行 input.json 将引用替换为绝对本地路径，数据库快照仍保留引用。失败记录 FAILED、错误码及 PLATFORM 日志，业务脚本不启动。
COS 使用原 execution_prefix 下的 inputs/{id}/file.xlsx 或 file.xls；新增 task_input_file 表，26 位应用 ID、UTC DATETIME(6)、中文 COMMENT、无物理外键，长度超过 64 的列不建立索引。上传/删除写审计；已绑定计划的输入文件保留，禁止删除；未使用文件可由同一上传用户删除，Web 取消/替换草稿时清理。
原流程仍以 excelPath 本地路径读取 Excel，无需理解 COS 或文件引用。新增/上传版本先验证参数类型；原已发布版本不批量重写。所有日期和展示时区按北京时间。

Excel 端点返回 `{id, reference, fileName, sha256, sizeBytes, contentType}`。multipart 字段为 `processId/expectedVersionId/parameterName/file`。claim 仅返回被输入快照引用的 `inputFiles` 元数据；Agent 下载 JSON 为 `{agentId, leaseToken, leaseGeneration}`，下载必须处于该 execution 的有效 lease。

类型及文件错误：422 `PARAMETER_TYPE_REQUIRED`、`PARAMETER_SCHEMA_INVALID`、`INPUT_FILE_TYPE_INVALID`、`INPUT_FILE_SIZE_INVALID`、`INPUT_FILE_CONTENT_INVALID`、`INPUT_FILE_PARAMETER_INVALID`；409 `INPUT_FILE_NOT_FOUND`、`INPUT_FILE_BINDING_INVALID`、`INPUT_FILE_OWNER_MISMATCH`、`INPUT_FILE_IN_USE`、`INPUT_FILE_NOT_REFERENCED`、`INPUT_FILE_HASH_MISMATCH`。COS 上传/读取基础设施失败分别返回 `INPUT_FILE_UPLOAD_FAILED` 和 `INPUT_FILE_DOWNLOAD_FAILED`。


## 任务参数表单与平台执行模式（2026-11-04）

Web 只提交 required 或显式 `x-task-visible: true` 参数。PDD `mode` 不属于平台任务请求；Agent 标记来源为 platform，流程按正式 publish 执行。本地调试的 mode 不改变平台执行的 publish 决策。

可选字段可用 `x-task-hidden-when: [SHOP_AFFINITY]` 在匹配的分配策略下隐藏，优先于 `x-task-visible: true`。全局必填字段始终显示。该扩展只影响 Web 表单，服务端参数校验不变。


## 流程创建任务表单精简（2026-11-04）

当前 PDD Web 任务 parameters 仅含 excelPath 文件引用/本地路径。mode、limit 等留给流程内部默认值或本地开发配置。Agent 传入 RPA_EXECUTION_SOURCE=platform 后 PDD 强制 publish；Web/API 参数不能切换为 validate/prepare。



## Agent 在线状态与租约恢复（2026-11-04）

Agent 默认每 5 秒在 run_cycle 起始处向中心发送心跳。`agent_device.status` 是最后一次上报状态，不代表实时在线；有效在线以 `last_seen_at` 距服务端 UTC 当前时间不超过 30 秒计算。Agent 列表 API 返回过期 ONLINE 为 OFFLINE，领取接口也必须拒绝过期心跳，避免孤儿 Agent 接新任务。Web Agent 页面每 5 秒刷新机器列表。

Tauri Agent 运行于当前登录 Windows 用户交互会话，以支持可见浏览器自动化；不是 Session 0 服务。自动启动复选框写入当前用户 Run 项，启动 watchdog 监护桌面进程；异常退出后自动重启，正常退出则停止。用户登出或关机后停止心跳。

Agent claim 成功即进入 `RUNNING`；已领取租约过期转 `FAILED/AGENT_LEASE_EXPIRED`，不重新排队、不自动重领。只有未领取的 `QUEUED` 执行可以再次 claim。claim 和回收写 `PLATFORM` 日志。

桌面 Agent 自动启动使用当前用户 Run 项；开启后启动 watchdog 监护桌面进程，异常退出后自动重启，正常退出则停止。服务端租约负责识别失联执行，Agent 重启后不重放已 claim 任务。


## 执行状态最小集合（2026-11-04）

TaskExecution.status 使用 `PENDING_ASSIGNMENT`、`QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELLED`。调度分配前保持待分配；claim 事务立即置 `RUNNING` 并写 `started_at`；本机包/输入下载和 venv 准备阶段均为运行中。Agent 进程启动后的 `RUNNING` 上报是幂等确认。取消通过 `cancel_requested_at` 表达，Agent 停止执行后完成为 `CANCELLED`。
已领取执行租约/心跳过期转为 FAILED/AGENT_LEASE_EXPIRED 并清除租约，不回队列；版本不可用通过错误响应表示，不是执行状态。
当前 API 执行状态为 `PENDING_ASSIGNMENT`、`QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELLED`。执行详情提供实际执行 Agent 的 `agentId`、`agentName`，未分配/未领取时为 null。Migration 012 加入待分配状态。

Agent 操作日志 V1 的 GET 和 POST 均由网关验证 Basic。GET 可查询全部来源，POST 固定写入来源并核验流程关联。发布前须验收防直连。详见 [Agent 操作日志 V1](25-agent-operation-log-v1.md)。


## SDK OTP 占用等待统一封装（2026-12-02）

`rpa-sdk` 新增 `OtpClient.acquire()`：先成功申请 Session，再进入上下文执行发送验证码；仅对 PHONE_BUSY/CHANNEL_BUSY 按间隔重试，提供总等待预算、取消回调及异常清理。原 open_session 保持立即返回占用错误；服务端依旧负责手机号/channel 互斥、Session到期和消费释放，不增加服务端排队。详细接口及HTTP超时边界见 07-rpa-sdk-and-script-contract.md 第6节。本次无Web页面、数据库字段或HTTP契约变更；原有Session接口沿用。


## 店铺固定路由与共享Profile实施（2026-12-03）

新增能力按[实施契约](26-shop-profile-implementation.md)及[开发测试任务](../plans/2026-12-03-shop-profile-development-test-tasks.md)逐项交付。originType来自上游店铺目录；Web配置策略，同店跨流程/同机独立RPA共用受管理Profile。GET /api/v1/shops及SHOP_DIRECTORY_NOT_CONFIGURED、SHOP_DIRECTORY_UNAVAILABLE见实施契约。绑定/Profile/账号配置、迁移和浏览器接入仍按测试状态实施，旧流程/计划不自动改写。

`POST /api/v1/shop-agent-bindings/{id}/migrations` 的 `requestId` 是 1 至 128 字符的幂等标识。Web 使用 32 位十六进制字符串，现有 UUID 请求标识仍兼容。目标机器不存在、已撤销、未完成绑定或等于当前机器时，开始迁移返回 `409 / AGENT_NOT_FOUND`。


### 桌面重新绑定调用约定（2026-12-03）
沿用 POST /api/v1/agents/bind/complete（code/name/fingerprint）创建新 Agent，桌面重新绑定提交新指纹并使用响应 agentId/token 替换本地身份。旧记录、旧计划及执行不迁移。心跳返回 401 AGENT_TOKEN_INVALID 时桌面标记 REVOKED，提示使用新绑定码。Tauri bind_agent 本地命令新增 AGENT_BIND_BUSY（领取、执行或绑定中），其他失败保留原配置；UI 使用中文错误提示。


## 店铺登录配置交互优化（2026-12-07）

新增GET /api/v1/shop-login-configs：200 {"items":[{"originType":"003","loginMethod":"PASSWORD","revision":1,"hasPassword":true}]}。只返回已保存记录的摘要，不含账号、手机号、密码、密文或登录有效性。读取无username要求，与现有读取接口一致。GET/PUT /api/v1/shops/{originType}/login-config的PUT使用query username及expectedRevision；密码通过password字段提交，由服务端使用Nacos Fernet密钥加密写入数据库。密码未变更时省略password并保留原密文；credentialRef不属于请求/响应契约，额外字段返回REQUEST_VALIDATION_FAILED。短信选择复用GET /api/v1/otp/queues和GET /api/v1/otp/queues/{queueId}/channels，不增加写接口或修改OTP契约。

2026-12-08数据库迁移016删除shop_login_config.credential_ref；密码仅通过password录入并在数据库Fernet密文保存。Nacos shop_credentials只含encryption_key，无values配置。


## 登录方式精简与展示手机号（2026-12-07）

PUT /api/v1/shops/{originType}/login-config的PASSWORD请求可带选填loginPhone，空字符串清空；GET继续回显。POST /api/v1/executions/{executionId}/shop-login-context在PASSWORD下固定loginPhone=""、otpChannelId=null，仅管理界面使用手机号。历史SMS读取/执行兼容保留，Web停止新增SMS配置，不自动修改旧配置。username query、expectedRevision和密码保存契约不变。

## 机器人解绑、重绑和删除

- POST /api/v1/agents/bind-codes 接受可选 JSON {"targetAgentId":"..."}，仅可为已解绑且未删除的记录签发专用码。
- POST /api/v1/agents/bind/complete 兑换专用码时返回原 agentId、新 token 和原 name。失效、过期或已用的码返回 409 BIND_CODE_INVALID，已占用的指纹返回 409 AGENT_FINGERPRINT_CONFLICT。
- POST /api/v1/agents/{agentId}/unbind 作废凭证并返回 REVOKED。兼容路径 /revoke 使用相同语义。运行中执行返回 409 AGENT_HAS_RUNNING_EXECUTIONS。
- DELETE /api/v1/agents/{agentId} 返回 {"agentId":"...","deleted":true}。未解绑返回 409 AGENT_NOT_UNBOUND，有效定时计划或未结束的已分配任务返回 409 AGENT_HAS_ACTIVE_WORK。
- 目标不存在或已删除返回 404 AGENT_NOT_FOUND。管理写接口缺失或空白 query username 返回 USERNAME_REQUIRED。成功解绑与删除重复提交保持同一结果。

## 店铺任务领取异常隔离

POST /api/v1/executions/claim 对失效候选记录执行错误码 SHOP_NOT_FOUND、SHOP_PLATFORM_MISMATCH、SHOP_DIRECTORY_IDENTITY_CHANGED、SHOP_BINDING_REVISION_CHANGED 或 SHOP_AGENT_UNAVAILABLE。Profile 未就绪沿用 SHOP_BINDING_REVISION_CHANGED，未登记的校验 ValueError 统一记录 SHOP_VALIDATION_FAILED。仅 SHOP_BINDING_MIGRATING 保留排队，继续领取下一条。无可领取任务返回 200 和 {"execution":null}。Agent 自身未就绪仍返回 409 AGENT_NOT_READY。

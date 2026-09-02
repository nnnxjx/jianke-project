# Android App 短信验证码模块技术评审

## 1. 模块定位

短信验证码模块解决两个问题：Android 手机收到短信后可靠上报；RPA 流程能够拿到与当前登录请求对应的验证码。

模块由三部分组成：

```text
Android App --上报--> OTP 服务端 <--等待/消费-- rpa_sdk <--调用-- Python 流程
```

## 2. 业务边界

### 2.1 模块负责

- Android 设备绑定和队列配置。
- 短信或通知采集、发送方/关键字匹配和验证码解析。
- 本地加密 outbox、失败重试和重复上报处理。
- OTP 队列授权、消息 TTL、匹配、等待和一次性消费。
- `rpa_sdk.otp.wait()` 运行时接口。
- 上报、匹配、消费、过期和撤销审计。

## 3. 核心规则

### 3.1 谁能做什么

| 端 | 权限 |
|---|---|
| Android App | 只能向绑定的队列写入消息 |
| `rpa_sdk` | 只能读取当前任务授权的队列，并消费一次 |
| Web 管理端 | 管理队列、设备和脱敏审计 |

队列编码只是业务标识，不是权限。所有操作都由服务端按租户、设备/执行 ID 和队列授权校验。

### 3.2 验证码不能只取“最新一条”

多个账号可能共用一个短信通道。短信内容没有办法区分多个登录窗口，因此服务端不按“最新一条”猜测归属，而是先锁定通道，再接收锁定期间的下一条有效短信。服务端按以下条件匹配：

```text
tenant_id + channel_id + received_after + AVAILABLE + 未过期
```

## 3.3 同一短信通道的并发规则

如果短信只有验证码，没有能区分请求的字段，不能按“最新一条”、到达顺序或时间最近进行匹配。短信延迟、重发和网络抖动都会让这种方案串码。

此时必须把通道设置为 `CHANNEL_SERIAL`：

1. 以实际手机号或短信线路建立 `channel_id`。
2. 同一 `channel_id` 同时只允许一个有效 OTP session。
3. 后来的执行进入 `CHANNEL_BUSY`，前一个 session 消费、过期或取消后再开始。
4. 需要并发时，为不同执行配置独立手机号或短信线路。

同一流程的并发数不能代替 OTP 通道并发数。桌面任务可以是 `PARALLEL`，但共享手机号的 OTP 通道仍必须串行。

### 3.4 通道关键字匹配

通道配置包含手机号、发送方、业务关键字、验证码正则、有效期和并发模式。以拼多多管理后台为例：

```yaml
channelId: pdd-admin-phone-01
phoneNumber: "+8613800138000"
senderPattern: "拼多多"
keywordPatterns:
  - "验证码"
  - "拼多多管理后台"
codeRegex: "(?<!\\d)\\d{6}(?!\\d)"
ttlSeconds: 600
matchMode: CHANNEL_SERIAL
```

短信：

```text
【拼多多】验证码：609992，您正在验证拼多多管理后台手机号，请于10分钟内完成验证，若非本人操作，请忽略此短信。
```

这条短信会匹配发送方和两个关键字，提取验证码 `609992`。验证码只会交给当前持有该通道 Session 的流程，其他流程不能读取或抢占这条短信。

关键字只用于确认“这是一条拼多多后台验证码”，不能区分同一手机号上的多个窗口。匹配顺序固定为：发送方 -> 关键字 -> 验证码 -> 当前通道 Session。

## 4. 总体架构

```mermaid
flowchart LR
    SMS[短信/通知] --> App[Android OTP App]
    App --> Outbox[加密 Room Outbox]
    Outbox --> API[OTP API]
    API --> DB[(MySQL 8.0)]
    API --> Redis[(Redis 通知)]
    Flow[Python RPA 流程] --> SDK[rpa_sdk]
    SDK --> API
    Web[管理端] --> API
```

这里的“通道”不是 Redis queue。通道是数据库中的逻辑资源，表示一个实际手机号/短信线路、消息匹配规则和并发策略。验证码消息、Session 状态和消费结果以 MySQL 为准，Redis 只做加速和通知。

Redis 的用途：

```text
otp:channel:{channel_id}:lock
  CHANNEL_SERIAL 的短租约，SET NX PX；数据库唯一约束是最终兜底

otp:wait:{wait_id}:notify
  Pub/Sub 或 Stream，用于唤醒等待中的 rpa_sdk

otp:session:{session_id}:expires
  过期扫描的 Sorted Set，实际状态仍回写 MySQL
```

Redis 锁丢失、重启或过期不会造成错误放行。创建 Session 时仍要在 MySQL 中写入 `otp_active_session`；Redis 只减少并发冲突下的数据库压力。SDK 收不到 Redis 通知时继续轮询 API，不依赖通知可靠送达。

## 5. Android App 设计

### 5.1 技术栈和目录

- Kotlin、Jetpack Compose、Hilt、Room、WorkManager、OkHttp。
- Android Keystore 保存设备 Token 和数据库密钥。

```text
android-otp/
  capture/       # 短信接收、通知监听适配器
  parser/        # 发送方、关键字和验证码解析
  queue/         # 队列和规则配置
  outbox/        # Room 加密消息
  sync/          # WorkManager 上报、重试
  auth/          # 绑定、Token、撤销
  ui/            # Compose 页面
```

### 5.2 首次绑定

```mermaid
sequenceDiagram
    actor Admin as 管理员
    participant App as Android App
    participant API as RPA Server
    Admin->>API: 创建一次性绑定码
    App->>API: 提交服务地址和绑定码
    API-->>App: 设备 Token、设备信息和授权队列
    App->>App: Keystore 保存 Token，初始化加密数据库
    App-->>Admin: 显示绑定完成
```

二维码只放服务地址和一次性绑定码，不放长期 Token。绑定码过期、重复使用或服务地址不是 HTTPS 时，App 直接拒绝。

### 5.3 页面

首页只展示运营人员真正需要的信息：连接状态、当前队列、最后上报时间、待重试数量、权限状态、立即同步和暂停采集。

通道设置页需要填写手机号，并选择服务端授权的队列。手机号用于确认这台 App 对应的实际短信线路，不参与验证码文本匹配；服务端加密保存，页面只显示掩码。切换通道前显示未发送消息数量，用户必须确认这些消息继续留在原通道或停止上报。

通道设置字段：

| 字段 | 说明 |
|---|---|
| 手机号 | 必填，建议使用 E.164 格式；大陆手机号可填写 11 位号码，保存时统一格式化 |
| 队列 | 选择服务端授权队列 |
| 发送方匹配 | 例如 `拼多多` |
| 关键字 | 例如 `验证码`、`拼多多管理后台` |
| 验证码正则 | 例如 6 位数字 |
| 匹配模式 | 固定为 `CHANNEL_SERIAL` |

规则配置页包含：手机号、发送方匹配、短信关键字、验证码正则、有效期。提供测试输入，结果只显示掩码验证码。保存后生成规则版本。

权限页分别处理短信/通知、后台运行、电池优化和网络权限。每项显示当前状态和跳转系统设置按钮。

### 5.4 本地数据

```text
OtpDevice(id, tenantId, serverUrl, status, tokenRef)
OtpChannel(id, otpDeviceId, phoneNumberEncrypted, queueId,
           matchMode, maxActiveSessions, enabled)
CaptureRule(id, version, senderPattern, keywordPattern,
             codeRegex, ttlSeconds)
OutboxMessage(idempotencyKey, payloadCiphertext, attempts,
              nextAttemptAt, status, lastErrorCode)
SyncEvent(id, type, result, traceId, createdAt)
```

验证码提取后只在内存中短暂存在。outbox 使用 Keystore 派生密钥加密，服务端确认后删除或标记完成。

## 6. 短信采集和上报

### 6.1 处理流程

```mermaid
flowchart TD
    A[收到短信/通知] --> B[发送方和关键字匹配]
    B -->|不匹配| C[记录掩码诊断，不上报]
    B -->|匹配| D[提取验证码]
    D -->|失败| C
    D --> E[生成幂等键]
    E --> F[加密写入 Outbox]
    F --> G[WorkManager 上报]
    G -->|成功| H[标记完成]
    G -->|网络失败| I[按退避时间重试]
```

### 6.1.1 同一流程多开时的调用顺序

流程必须先创建 OTP Session，再点击页面上的“发送验证码”：

```python
session = otp.open_session(
    channel="pdd-admin-phone-01",
    timeout_seconds=120,
)

page.click_send_code()
code = session.wait_code()
```

| 模式 | Session 行为 | 同一通道并发 |
|---|---|---|
| `CHANNEL_SERIAL` | 申请通道租约 | 同一通道只允许一个有效 Session |

如果先点击发送、后创建 Session，服务端无法确认短信属于哪个窗口，必须拒绝这种调用，不能按时间猜测。

### 6.2 上报请求

```http
POST /api/v1/otp/devices/{device_id}/messages
Authorization: Bearer <android-device-token>
X-Request-Id: <idempotency-key>
```

```json
{
  "idempotencyKey": "device-01:message-9921",
  "queueId": "01Q...",
  "channelId": "01C...",
  "phoneNumber": "+8613800138000",
  "ruleVersion": "rule-3",
  "receivedAt": "2026-08-21T09:12:30Z",
  "senderMasked": "1069****",
  "codeCiphertext": "base64(...)"
}
```

默认不上报短信全文。若确有排查需要，必须单独加密并设置更短保留期。

### 6.3 重试规则

| 响应 | 处理 |
|---|---|
| 2xx | outbox 完成 |
| 401/403 | 停止重试，提示重新绑定或重新授权 |
| 404 | 停止重试，提示重新选择队列 |
| 409 重复幂等键 | 视为成功 |
| 网络错误、408、429、5xx | 指数退避，5 秒到 30 分钟 |

App 重启后从 `nextAttemptAt` 恢复，不生成新的幂等键。

## 7. 服务端数据和状态

### 7.1 表

```text
otp_queue(
  id, tenant_id, code, name, retention_seconds, enabled
)
otp_channel(
  id, tenant_id, otp_device_id, phone_number_ciphertext,
  queue_id, match_mode, max_active_sessions, enabled
)
otp_message(
  id, tenant_id, queue_id, channel_id, idempotency_key,
  sender_masked, code_ciphertext, received_at, expires_at,
  status, reserved_by_execution_id, consumed_at
)
otp_wait(
  id, tenant_id, execution_id, queue_id, channel_id,
  received_after, expires_at, status, matched_message_id
)
otp_session(
  id, execution_id, channel_id, match_mode,
  status, started_at, expires_at, closed_at
)
```

`CHANNEL_SERIAL` 通道必须有 MySQL 锁表约束：同一 `channel_id` 同时只能存在一个活动 session。使用 `otp_active_session.channel_id` 主键：

```sql
create table otp_active_session (
  channel_id varchar(26) primary key,
  session_id varchar(26) not null unique,
  created_at datetime(6) not null
);
```

申请 Session 时插入失败即返回 `CHANNEL_BUSY`，不能返回一个“稍后可能匹配错”的 wait。

### 7.2 消息状态

```mermaid
stateDiagram-v2
    [*] --> AVAILABLE
    AVAILABLE --> RESERVED: wait 匹配
    RESERVED --> CONSUMED: SDK 消费
    AVAILABLE --> EXPIRED: TTL 到期
    RESERVED --> EXPIRED: wait 超时
    CONSUMED --> [*]
    EXPIRED --> [*]
```

### 7.3 原子消费

消费事务必须锁定消息并同时检查执行 ID、队列、状态和过期时间：

```sql
begin;
select id from otp_message
 where id = :message_id
   and status = 'RESERVED'
   and reserved_by_execution_id = :execution_id
   and expires_at > now()
 for update;
update otp_message
   set status = 'CONSUMED', consumed_at = now()
 where id = :message_id;
commit;
```

提交成功后才解密返回。重复消费返回 `OTP_ALREADY_CONSUMED`，不返回验证码。

## 8. `rpa_sdk` 接口

流程代码只需要：

```python
from rpa_sdk import context, otp

session = otp.open_session(
    channel=context.inputs["otpChannel"],
    timeout_seconds=120,
)
page.click_send_code()
code = session.wait_code()
```

`channel_id` 是服务端生成的内部 ID，指向一个具体手机号/短信线路和它的匹配规则，用户不需要填写。`otp.open_session()` 先申请该通道的唯一活动 Session；`session.wait_code()` 只匹配该 Session 创建之后、发送方和关键字规则均符合的下一条有效短信，并完成原子消费和内存引用清理。它直接 HTTPS 访问服务端，不通过 Windows Agent。

SDK 对业务代码暴露稳定错误：

```text
OtpTimeout
OtpUnauthorized
OtpQueueNotFound
OtpChannelBusy
OtpExpired
OtpAlreadyConsumed
OtpTransportError
```

## 9. API

```text
POST /api/v1/otp/devices/bind
GET  /api/v1/otp/queues
POST /api/v1/otp/queues
GET  /api/v1/otp/queues/{queue_id}
GET  /api/v1/otp/queues/{queue_id}/messages?page=1&pageSize=20
POST /api/v1/otp/devices/{device_id}/messages
POST /api/v1/otp/waits
GET  /api/v1/otp/waits/{wait_id}?timeout=30
POST /api/v1/otp/messages/{message_id}/consume
GET  /api/v1/otp/audit
```

队列列表和详情返回：`queueId`、`queueName`、`pendingCount`、`consumedCount`、`consumeOrder`、`remark`、`messageTtlMinutes`、`status`、`createdAt`。创建队列请求包含 `queueName`、`consumeOrder`（`FIFO`/`LIFO`）、`remark` 和消息最大堆积时长 `messageTtlMinutes`（分钟）。

分页消息响应包含 `items`、`page`、`pageSize`、`total`。单条消息包含 `messageId`、`status`、`enqueuedAt`、`expiresAt`、`consumedAt`、`consumer`、`sender` 和 `content`。消息状态为 `AVAILABLE`、`CONSUMED` 或 `EXPIRED`。

队列自身不会因为时间自动失效。消息入队时按队列的 `messageTtlMinutes` 计算 `expiresAt`；未消费消息到达 `expiresAt` 后自动变为 `EXPIRED`，消费接口返回 HTTP 410 和 `OTP_EXPIRED`。

`/otp/waits` 和 `/consume` 只接受流程执行 Token。Windows Agent Token 没有这些 scope。

## 10. 安全和保留

- App Token 存 Keystore，可由服务端撤销。
- SDK Token 限制到 `execution_id` 和允许队列。
- 验证码密文使用 KMS/信封密钥加密。
- 日志、异常、埋点、COS 和数据库普通字段不保存验证码明文。
- API 响应禁止缓存，验证码默认 5 分钟过期，消费一次即失效。
- 上报、匹配、消费、过期、设备撤销全部写审计。

## 11. 验收用例

1. App 绑定、队列选择、规则配置和权限引导完整可用。
2. 断网期间消息留在 outbox，恢复后按原幂等键上报。
3. 同一短信重复收到不会生成两条有效消息。
4. 两个执行竞争同一通道时，后一个进入 `CHANNEL_BUSY`，不会拿到前一个验证码。
5. 两个执行竞争同一消息，只有一个消费成功。
6. Windows Agent 无法调用 OTP 接口。
7. Token 失效、队列禁用、TTL 到期和越租户访问均返回明确错误。

## 12. 需要评审确认的事项

- Android 的发布渠道以及短信/通知权限方案。
- 是否保存加密短信全文，保存多久。
- 同一手机号是否需要拆分为多个独立短信通道。
- Web 已将原短信通道列表调整为队列配置，并通过 Modal 展示队列详情、消息分页以及新增/编辑表单；Android App 当前仅保存队列名称并执行上报探测，接入真实上报时应改为使用 `queueId`。消息 TTL 由服务端统一计算，App 无需判断队列失效。
- `rpa-sdk` 增加队列列表和消息查询方法，原 `open_session(channel=...)` 保持兼容；后续流程配置可将输入从 `otpChannel` 迁移为 `otpQueue`，由服务端选择可用短信通道。
- KMS、密钥轮换和灾备方案。
- 队列峰值上报量、并发等待数和服务端容量。

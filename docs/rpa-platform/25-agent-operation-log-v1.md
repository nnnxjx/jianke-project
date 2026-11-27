# Agent 操作日志 V1

本分册定义 Agent 操作日志服务端契约。既有 RPA 运行日志、平台审计及任务创建行为继续遵循原分册。Java MCP 与网关的真实接入留待后续验收。

## 设计决策

- 两张表 `agent_operation`、`agent_operation_event`。一次操作按可信 `sourceSystem` 和稳定 `operationKey` 去重，可补充 Java MCP 的 `operationId`。当前 Java MCP 的日期/UUID 和摘要式编号均小于 64 字符。V1 将业务编号上限收敛到 64 个 ASCII 字符，按仓库索引规范直接索引该列，无冗余哈希列。标识大小写敏感。
- 关联事件只保存 `executionId` 和结构化 `linkEvidence`（固定证据类型、`taskPlanId`、`processVersionId`）。服务端核对平台记录及来源允许的流程；操作归属证据来自受信服务的本地受理回执。关联不产生任务或日志副本。未知提交允许无执行 ID。
- 每项事务独立，按来源和事件 ID 去重，并对相同规范化内容返回重复确认。按操作内序号写入时间线。同一操作的写事务串行。低序号事件可以补报及补齐开始时间；状态按序号推进，较新事件不能造成阶段回退或覆盖明确终态。
- 查询统一使用服务端配置的共享读取范围。service-gateway 校验 Basic，FastAPI 的 GET 不读取具体账号、身份字段或客户端提交的权限。批量写入默认拒绝。受控网关连接可绑定一个服务端写入来源，关联范围由配置限定。Agent 类型和客户端实例为追踪元数据。
- 路由定义见本分册的接口约定。Web 不新增页面，Java/Bridge 由后续独立接入。

## 接口约定

外部使用 `/rpaPlatform/agent-operations`，内部使用 `/svc/agent-operations`。服务端暴露批量 `POST /events/batch`、操作列表 `GET` 和详情 `GET /{id}`。三个接口均要求可信网关 TCP 对端，读取统一应用服务端共享范围。JSON 使用 camelCase。

- 批量接受 1–100 项、实际请求体最多 256 KiB、重新序列化后的单项最多 8 KiB。逐项响应有 `ACCEPTED`、`DUPLICATE`、`REJECTED`。客户端通过 `index` 或 `eventId` 确认，暂时性错误按 `retryable` 补报。网络超时可重传原始事件；补报不会触发 RPA 创建。
- 列表按来源和创建时间过滤，支持工具、类型、状态、Agent 来源、客户端实例和业务编号精确筛选。用时间和 ID 分页，默认最近七天，最长 31 天。详情的事件按 `eventSeq` 分页，执行按去重后的 ID 分页，并提供现有运行日志平台路径。游标绑定查询范围；迟到的较低序号事件通过刷新第一页查看。
- 数据库新增使用 `014_agent_operation_log.sql`。迁移执行器先保护已应用 `012_pending_assignment.sql` 的六状态 ENUM，按需补齐待分配字段。按完整文件名依序执行原 OTP 012、013、`014_otp_channel_soft_delete.sql`，再执行独立的 Agent Log 014。两份 014 迁移针对不同的表。不通过应用启动创建 Agent Log 表。

```mermaid
erDiagram
    AGENT_OPERATION ||--o{ AGENT_OPERATION_EVENT : "包含关键事件"
    TASK_EXECUTION o|--o{ AGENT_OPERATION_EVENT : "由关联事件引用"
    TASK_EXECUTION ||--o{ EXECUTION_LOG : "保存实际运行日志"
```

表字段、长度、可空性和索引以 [014 DDL](../../apps/api/migrations/014_agent_operation_log.sql) 为准。两张表均以应用生成的 ULID 为主键，使用逻辑关联。操作列表使用 `(source_system, created_at, id)`，业务编号精确查询使用 `(source_system, operation_id, created_at, id)`。事件唯一键为 `(source_system, event_id)` 和 `(agent_operation_id, event_seq)`。同一操作的去重执行列表通过 `(agent_operation_id, execution_id)` 查询。


## Java MCP 接口协议

### 受控网关写入配置

RPA API 从 Nacos 加载 `agent_log.gateway_write`。该段提供读写共用的网关 TCP 对端名单和 POST 固定来源。缺失或为 `null` 时，写入和已启用共享范围的查询都无法通过对端校验。`source_system` 由服务端分配，TST 建议为 `java-mcp-tst`。WorkBuddy 和 Octop 经同一 Java MCP 时共用该来源，`agent_source` 继续区分客户端。`trusted_peer_ips` 由运维核实，每项只接受单个有效 IP。

容器入口 `python -m app.server` 禁用 Uvicorn 代理头改写。FastAPI 使用该入口的实际 TCP 对端校验名单，Basic 由网关校验。首次接受操作时保存该对端的二进制 `source_ip`，`source_ip_origin` 为 `tcp-peer`。后续事件和重放保留首次写入的值，历史空值保留。

发布前需要证明允许的地址仅由完成 Basic 和写入准入的网关链路使用，特别要核实 NAT、共享反向代理、Ingress 和直连路径。若部署只看到可被其他调用方共用的对端地址，保持 `gateway_write: null`。Java 使用经验证的 HTTPS 主机和现有证书校验。

### 批量上报

使用批准的 HTTPS 网关入口和 Basic 服务账号，发送 `POST /rpaPlatform/agent-operations/events/batch`，请求头为 `Content-Type: application/json`。服务端要求 UTF-8 JSON；不接受压缩请求。以下为最小的未知提交事件。

```json
{
  "events": [{
    "eventId": "evt-batch-1-3",
    "eventSeq": 3,
    "eventType": "SUBMISSION_RESULT",
    "eventStatus": "SUBMISSION_UNCERTAIN",
    "occurredAt": "2026-11-24T05:49:00Z",
    "errorCode": "RPA_SUBMISSION_UNCERTAIN",
    "operation": {
      "operationKey": "mcp-batch-1",
      "operationId": "op_excel_example",
      "toolName": "product-publish",
      "operationType": "PRODUCT_PUBLISH"
    }
  }]
}
```

```json
{
  "items": [{
    "index": 0,
    "eventId": "evt-batch-1-3",
    "operationRecordId": "01KAS9YRX8JE9FK97MZFJ7C4WK",
    "eventRecordId": "01KAS9YRX9JE9FK97MZFJ7C4WK",
    "result": "ACCEPTED",
    "code": null,
    "retryable": false
  }],
  "accepted": 1,
  "duplicates": 0,
  "rejected": 0
}
```

| 字段 | 约束 |
|---|---|
| `eventId`、`operation.operationKey` | 必填，1–64 个 ASCII 标识字符，允许英文字母、数字、点、下划线、冒号、连字符。分别在可信来源内标识事件和操作。 |
| `eventSeq` | 必填整数，1 至 2^53−1，同一操作内唯一。序号有空档时可随后补齐。 |
| `occurredAt` | RFC 3339，必须带时区，最多 6 位小数。服务端转为 UTC，允许积压补报，拒绝超前接收时间 10 分钟以上的事件。响应使用 `Z` 时间。 |
| `operation.toolName`、`operation.operationType` | 必填。工具允许现有九项 MCP 工具。操作类型为 `PLATFORM_QUERY`、`SHOP_QUERY`、`PRODUCT_QUERY`、`PRODUCT_PUBLISH`、`PRODUCT_UNPUBLISH`、`PRODUCT_REPRICE`、`PRICE_COMPARE`、`OPERATION_STATUS_QUERY`、`OTHER`。 |
| `operation.operationId`、`traceId`、`agentSource`、`clientInstanceId` | 可空。前三项上限 64 字符，客户端实例上限 128，均用 ASCII 标识字符。首次非空可补齐。之后须保留同一值。 |
| `targetSummary` | 位于 `operation` 下，可空。只接受 `platform`、`channelCode`、`itemCount`。前两项为长度不超过 64 的 ASCII 标识，数量为 0 至 2^31−1 的整数。 |
| `summary`、`errorCode` | 可空，摘要最多 500 字符，错误码最多 64 个 ASCII 标识字符。明确失败、拒绝和结果未知应带错误码。摘要只传预先脱敏的业务说明。 |
| `payload` | 可空，只接受 `itemCount`、`succeededCount`、`failedCount` 或观测事件的 `rpaStatus`。数量规则同上。 |
| `executionId`、`linkEvidence` | 关联事件必填；证据为 `{"kind":"VALIDATED_CREATE_RECEIPT","taskPlanId":"…","processVersionId":"…"}`。三个 RPA 标识均为 26 位大写字母或数字。观测事件只要求已有的 `executionId` 及 `payload.rpaStatus`。其他事件省略两字段或传 NULL。 |

禁止将凭据、对话、员工信息、原始 HTTP 或 Excel 内容放入字段。服务端拒绝未知字段、已知的敏感字段和常见凭据格式，客户端仍须预先脱敏摘要。服务端识别来源和 IP，客户端请求中不允许填写 `sourceSystem` 或 `sourceIp`。

| 事件 | 合法状态 |
|---|---|
| `TOOL_STARTED` | `STARTED` |
| `PRECHECK_RESULT` | `PRECHECK_PASSED`、`REJECTED` |
| `USER_DECISION` | `CONFIRMED`、`CANCELLED` |
| `SUBMISSION_RESULT` | `SUBMISSION_UNCERTAIN`、`REJECTED` |
| `RPA_EXECUTION_LINKED` | `RPA_ACCEPTED` |
| `OPERATION_RESULT` | `SUCCEEDED`、`FAILED`、`CANCELLED` |
| `RPA_STATUS_OBSERVED` | 省略或 NULL。平台状态填入 `payload.rpaStatus`。 |

收到 `ACCEPTED` 或 `DUPLICATE` 才移除队列项。HTTP 200 中的 `REJECTED` 带 `code` 和 `retryable`。典型码为 `EVENT_INVALID`、`SENSITIVE_EVENT_FIELD`、`AGENT_LOG_EVENT_TOO_LARGE`、`EVENT_TIME_INVALID`、`EVENT_ID_CONFLICT`、`EVENT_SEQ_CONFLICT`、`OPERATION_METADATA_CONFLICT`、`OPERATION_STATE_CONFLICT`、`RPA_EXECUTION_NOT_FOUND`、`EXECUTION_LINK_UNVERIFIED`、`EXECUTION_LINK_PENDING`、`EVENT_WRITE_RETRY`。后两种允许原样重试。相同事件必须重传事件原始内容，后续补充数据使用新事件。

HTTP 级错误使用 `{"code":"..."}`。批量写入保留 400 `AGENT_LOG_INVALID_JSON`、401 `AGENT_LOG_AUTH_REQUIRED`、403 `AGENT_LOG_WRITE_FORBIDDEN`、413 `AGENT_LOG_BATCH_TOO_LARGE`、415 `AGENT_LOG_CONTENT_TYPE_INVALID`、422 `AGENT_LOG_BATCH_INVALID` 或标准的 `REQUEST_VALIDATION_FAILED`、503 `AGENT_LOG_STORAGE_UNAVAILABLE`。服务网关可独立返回认证和限流错误。超时或 503 时允许原样重发批次，先前已提交的项仍可去重。

### 列表和详情

- `GET /rpaPlatform/agent-operations` 接受 `fromTime`、`toTime`、`sourceSystem`、`agentSource`、`clientInstanceId`、`operationId`、`toolName`、`operationType`、`status`、`limit`、`cursor`。时间范围为 `createdAt` 左闭右开，显式传入时须成对填写。默认 50 条，上限 100。返回 `{"items":[...],"hasMore":false,"nextCursor":null}`。列表记录包含主表 ID、来源、业务编号、工具、目标摘要、状态和时间。
- `GET /rpaPlatform/agent-operations/{id}` 接受 `eventLimit`、`eventCursor`、`executionLimit`、`executionCursor`。两组默认 30、上限 100。返回 `operation`、`events`、`executions`。后两项各自含 `items`、`hasMore`、`nextCursor`。关联项提供 `executionId` 与 `logs.platformApiPath`，以及 `afterSeq`、`limit` 参数名。日志内容继续由现有执行日志接口提供。
- 查询每次应用服务端共享来源集合。列表的 `sourceSystem` 只用于过滤集合内的数据；请求路径、查询参数、游标和 Header 均不能扩大范围。详情按主键及共享来源集合匹配。共享查询保留 `sourceIp` 和 `sourceIpOrigin` 响应字段，值均为 `null`；写入审计仍按原契约保存可信 IP。
- Basic 凭据缺失或无效由网关拒绝。服务端未启用读取范围时返回 403 `AGENT_LOG_READ_FORBIDDEN`。已配置读取范围时，不可信 TCP 对端返回 401 `AGENT_LOG_AUTH_REQUIRED`。限定列表模式下，可信调用者筛选范围外来源时返回 403，详情在范围外或不存在时返回 404 `AGENT_OPERATION_NOT_FOUND`。保留 400 的游标与时间范围错误、422 的参数校验和 503 的存储异常。

### 共享读取配置

TST 统一读取通过 `shared_read_all_sources: true` 显式授权查询所有服务端固定来源，涵盖后续登记的来源。关闭时兼容原有精确列表，空列表表示拒绝。`gateway_write.link_all_processes: true` 显式开启全流程关联，仍要求执行和流程存在，执行的 planId、processVersionId 与受理证据一致。历史版本仍可用于自己的执行。全流程关闭且列表为空时拒绝关联。两个开关都默认为 `false`，空列表、`null` 或通配符不会开启全量权限。

```yaml
agent_log:
  shared_read_all_sources: false
  shared_read_sources: []
  gateway_write: null
```

开启前必须证明名单中的对端地址只能通过完成 Basic 的网关链路访问受保护接口。需要核对 API Ingress、Web 反代、Service 直连及 SNAT 下的源地址。上线条件和关闭步骤见 [TST 接入手册](../runbooks/agent-log-tst-deployment.md)。

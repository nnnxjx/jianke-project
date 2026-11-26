# SVC 网关接口对接说明

本文面向调用 RPA 平台 SVC 接口的外部网关及业务系统，描述接口字段、调用流程、校验规则和错误处理。SVC 查询、文件上传和任务创建接口位于顶层 `/svc` 路径，不带 `/api/v1` 前缀。Excel 上传是独立 multipart 请求，不能合并到 JSON 创建任务请求。

## 1. 接口一览

| 用途 | 方法和路径 | 成功状态码 |
|---|---|---:|
| 查询可创建任务的流程及最新已发布版本 | `GET /svc/processes` | 200 |
| 上传任务 Excel | `POST /svc/task-input-files` | 201 |
| 为指定流程创建立即任务 | `POST /svc/processes/{processId}/tasks` | 201 |

请求和响应使用 UTF-8 JSON，字段名使用 camelCase。外部统一认证由部署侧网关处理；RPA 的这两个路由不要求 RPA Token 或专用认证 Header。客户端应通过受信任的网关访问服务端。

## 2. 推荐调用流程

1. 调用 `GET /svc/processes`，从返回的 `items` 中选择流程。
2. 使用所选流程的 `id` 作为 `{processId}`，读取 `latestVersionId` 和 `parameterSchema`。
3. 如果 Excel 参数需要上传，先调用 multipart `POST /svc/task-input-files`，获取 `rpa-file://...` 引用；上传请求和随后创建请求都应传相同的可信 `username`。
4. 调用 JSON `POST /svc/processes/{processId}/tasks`，将文件引用作为普通字符串放入 `parameters` 对象，并传 `expectedVersionId`。
5. 为一次业务操作生成唯一 `requestId`。网络超时或响应丢失后，使用完全相同的 `requestId` 重试；不要把该值用于另一项操作。
6. 保存成功响应中的 `taskPlanId`、`executionId` 和 `processVersionId`，用于后续查询或业务关联。

流程列表只包含已启用且至少存在一个 `PUBLISHED` 版本的流程。新版本发布后，列表返回的新 `latestVersionId` 和 Schema 可能变化；创建接口会在服务端重新选择最新已发布版本。若传入的 `expectedVersionId` 已过期，服务端返回 `409 TASK_PLAN_VERSION_CHANGED`，调用方应重新查询流程并让用户或业务规则确认参数后重试。

## 3. 查询流程

### 请求

```http
GET /svc/processes
Accept: application/json
```

不需要请求体，也不支持过滤参数。该接口返回当前所有可用流程；没有可用流程时 `items` 是空数组。

### 响应字段

成功响应：

```json
{
  "items": [
    {
      "id": "01JPROCESSIDEXAMPLE0000000000",
      "code": "inventory-audit",
      "name": "库存审核",
      "description": "每日库存检查",
      "owner": "运营组",
      "latestVersionId": "01JVERSIONIDEXAMPLE000000000",
      "latestVersion": "1.2.0",
      "parameterSchema": {
        "type": "object",
        "required": ["shopName"],
        "properties": {
          "shopName": {"type": "string", "title": "店铺名称"}
        }
      },
      "resultEnabled": false
    }
  ]
}
```

| 字段 | 类型 | 含义 |
|---|---|---|
| `items` | array | 可用于创建任务的流程集合。空数组表示当前没有可用流程。 |
| `items[].id` | string | 流程 ID。创建任务时放入 URL 的 `{processId}`。 |
| `items[].code` | string | 流程包中的稳定编码，用于业务系统识别流程；不作为创建接口的路径 ID。 |
| `items[].name` | string | 流程展示名称。 |
| `items[].description` | string | 流程说明；可以为空字符串。 |
| `items[].owner` | string | 流程负责人或所属方说明；可以为空字符串。 |
| `items[].latestVersionId` | string | 最新 `PUBLISHED` 版本的 ID。推荐在创建请求中原样作为 `expectedVersionId` 提交。 |
| `items[].latestVersion` | string | 上述版本的人类可读版本号，例如 `1.2.0`。该字段不是版本 ID。 |
| `items[].parameterSchema` | object | 该版本的 JSON Schema。用于生成/校验 `parameters`；创建时服务端仍会再次校验。 |
| `items[].resultEnabled` | boolean | 该流程版本是否启用结果采集。它不改变本接口创建任务的请求格式。 |

流程版本 Schema 的 `required` 列表定义必填参数；`properties` 定义参数名和标准 JSON Schema 类型（`string`、`integer`、`number`、`boolean`、`object`、`array`）。`enum`、数值范围、字符串长度及嵌套对象等约束均应由调用方遵守。扩展格式 `format: "excel"` 表示 Excel 字符串参数；文件引用必须是已上传且绑定到相同版本、参数名及上传用户的有效引用。任意 COS URL/object key 不属于可接受的文件引用。

## 4. 创建立即任务

该路由只接受 `application/json`。不要对此路由使用 `-F`/`--form` 上传文件；Excel 必须先调用 `POST /svc/task-input-files` 上传，再把返回的 `reference` 放进 JSON `parameters`。

### 请求

```http
POST /svc/processes/01JPROCESSIDEXAMPLE0000000000/tasks
Content-Type: application/json
Accept: application/json
```

请求体：

```json
{
  "agentId": "01JAGENTIDEXAMPLE0000000000",
  "username": "网关操作员",
  "requestId": "inventory-audit-20261106-0001",
  "expectedVersionId": "01JVERSIONIDEXAMPLE000000000",
  "name": "广州店库存审核",
  "parameters": {"shopName": "广州店"},
  "browser": {"type": "chrome", "profile": "shop-a"}
}
```

字段定义：

| 字段 | 类型 | 必填 | 限制、默认值和用途 |
|---|---|---:|---|
| URL `processId` | string | 是 | `GET /svc/processes` 返回的流程 `id`。不是流程 `code`，也不是版本 ID。 |
| `agentId` | string | 是 | 指定执行任务的 Agent ID，长度 1 至 26。服务端要求 Agent 存在且未撤销；此接口不检查其当前在线状态。 |
| `username` | string | 否 | 操作人用户名快照，最多 128 字符。省略、`null` 或去除首尾空白后为空时，服务端以 `system` 作为创建者。放在 JSON body，不放 query 或用户名 Header。 |
| `requestId` | string | 否 | 幂等请求标识，最多 128 字符。省略、`null` 或空白时由服务端生成，此时调用方无法用该值重试实现幂等。应为每项逻辑创建操作生成唯一值，并在重试时保持不变。相同值再次提交会返回已有任务标识，不会再创建一项任务。 |
| `expectedVersionId` | string | 否 | 调用方读取流程列表时看到的 `latestVersionId`。提交后如果最新发布版本已变化，服务端返回 409，避免旧 Schema 参数静默用于新版本。 |
| `name` | string | 否 | 计划名称，长度 1 至 128。省略或 `null` 时默认“流程名称 - 网关任务”。空字符串不满足请求校验。 |
| `parameters` | object | 否 | 流程输入参数对象，默认 `{}`。键名必须对应流程 Schema 中的属性，并满足该版本的必填项、类型、枚举及范围约束。 |
| `browser` | object | 否 | 浏览器配置对象，默认 `{}`，作为计划配置保存并交给后续执行链路。字段结构由流程/Agent 使用约定决定；SVC 路由不定义通用字段校验。 |

路径参数中的 `processId` 是必需的 URL 部分。Body 中未定义的字段不会作为任务配置使用；请勿把 `agentId`、用户名或业务参数放到 query string。

### 成功响应

HTTP `201 Created`：

```json
{
  "processId": "01JPROCESSIDEXAMPLE0000000000",
  "processVersionId": "01JVERSIONIDEXAMPLE000000000",
  "taskPlanId": "01JPLANIDEXAMPLE000000000000",
  "executionId": "01JEXECUTIONIDEXAMPLE0000000",
  "status": "QUEUED"
}
```

| 字段 | 类型 | 含义 |
|---|---|---|
| `processId` | string | 本次任务所属流程 ID。 |
| `processVersionId` | string | 本次计划和执行实际绑定的流程版本 ID。以此字段作为创建结果的最终版本事实。 |
| `taskPlanId` | string | 创建的立即任务计划 ID。 |
| `executionId` | string | 本次唯一执行 ID，可用于后续执行详情/日志查询。 |
| `status` | string | 创建后为 `PENDING_ASSIGNMENT`；Scheduler 分配在线空闲 Agent 后转 `QUEUED`，Agent 领取后转 `RUNNING`，最终进入 `SUCCEEDED`、`FAILED` 或 `CANCELLED`。 |

此接口创建 `IMMEDIATE` 类型计划，并同时创建一条初始状态为 `PENDING_ASSIGNMENT` 的执行。Scheduler 查询有效在线且空闲的 Agent，优先分配当前任务量较少者；无可用 Agent 时执行保持待分配。后续发布新版本不会改变本计划绑定。该接口不是“只建计划”，也不支持 CRON 或指定未来执行时间。

## 5. 错误响应及处理

业务错误响应为 JSON `{ "code": "..." }`；参数值不符合 Schema 时还会包含 `details`。请求体类型、必填字段或长度不符合请求模型时返回 HTTP 422、稳定错误码 `REQUEST_VALIDATION_FAILED` 和不含原始请求体的 `details`。不会把 multipart 文件字节回显到错误响应。

| HTTP | `code` / 响应 | 含义 | 建议处理 |
|---:|---|---|---|
| 404 | `PROCESS_NOT_FOUND` | URL 中的流程 ID 不存在。 | 重新查询流程列表并确认使用 `id` 而非 `code`。 |
| 404 | `AGENT_NOT_FOUND` | Agent ID 不存在或 Agent 已撤销。 | 更换有效 Agent ID。 |
| 409 | `PROCESS_DISABLED` | 流程当前已禁用。 | 重新查询流程；该流程恢复可用后再提交。 |
| 409 | `TASK_PLAN_VERSION_CHANGED` | `expectedVersionId` 与创建事务读取到的最新发布版本不一致。 | 重新查询流程和 Schema，重新核对参数后再提交。 |
| 422 | `PUBLISHED_VERSION_NOT_FOUND` | 流程不存在可用的已发布版本。 | 重新查询流程列表；不要对不可用流程发起创建。 |
| 422 | `PARAMETERS_INVALID` | 参数不符合该版本 Schema。 | 依据 `details` 修正对应参数后再提交。 |
| 422 | `PARAMETER_SCHEMA_INVALID` | 流程版本内的参数 Schema 本身无效。 | 联系流程维护方修复并发布有效版本。 |
| 422 | `PARAMETER_TYPE_REQUIRED` | Schema 中命名属性没有声明标准 JSON Schema 类型或合法组合 Schema。 | 联系流程维护方修复 Schema。 |
| 422 | `INPUT_FILE_PARAMETER_INVALID` | Excel 引用对应的参数名不属于当前版本允许的 Excel 字段。 | 使用 Schema 中声明为 Excel 的参数名。 |
| 422 | `INPUT_FILE_NOT_FOUND` | 引用的文件 ID 不存在。 | 重新上传/获取有效文件引用。 |
| 422 | `INPUT_FILE_BINDING_INVALID` | 文件引用未绑定到当前任务选中的流程版本或参数名。 | 使用绑定到当前流程版本及参数名的引用。 |
| 422 | `INPUT_FILE_OWNER_MISMATCH` | 引用上传者与请求中的有效 `username` 不匹配。 | 由原上传用户创建，或用当前用户重新上传文件。 |
| 422 | `REQUEST_VALIDATION_FAILED` | Content-Type 或 JSON body 结构/字段不符合请求模型。 | 确认任务创建用 JSON；Excel 文件另行上传。 |

`PARAMETERS_INVALID` 示例：

```json
{
  "code": "PARAMETERS_INVALID",
  "details": [
    {"path": "shopName", "message": "必填参数未填写"}
  ]
}
```

注意：创建请求中的 `username` 是审计用户名快照，不是认证凭证。业务网关应自行完成调用方身份认证，并只向 RPA 服务转发可信用户名。不要用相同 `requestId` 提交不同业务内容；服务端的幂等命中会返回先前创建的任务。

## 6. 端到端请求示例

### 6.1 上传 Excel 后创建任务

部署网关将 `POST /rpaPlatform/task-input-files` 代理到 RPA 服务的 `POST /svc/task-input-files`。Basic 认证由网关校验；网关应从已认证身份映射可信用户名并随 multipart 字段 `username` 转发。

先按流程查询结果确定 `PROCESS_ID`、`VERSION_ID`，再上传 Excel。不要自行设置 multipart `Content-Type`，curl 会生成 boundary：

```bash
curl --location 'http://service-gateway.tst.jianke.com/rpaPlatform/task-input-files' \
  --user "$GATEWAY_USER:$GATEWAY_PASSWORD" \
  --form 'processId=PROCESS_ID' \
  --form 'expectedVersionId=VERSION_ID' \
  --form 'parameterName=excelPath' \
  --form 'username=AUTHENTICATED_GATEWAY_USERNAME' \
  --form 'file=@C:/Users/taohe/Desktop/pdd.xlsx;type=application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
```

上传字段为 `processId`、`expectedVersionId`、`parameterName`、`file`、`username`；成功响应包含 `reference`，例如 `rpa-file://01J...`。API 限制 20 MiB，并校验 XLS/XLSX 实际工作簿内容。

再把该引用作为普通 JSON 字符串创建任务：

```bash
curl --location 'http://service-gateway.tst.jianke.com/rpaPlatform/processes/PROCESS_ID/tasks' \
  --user "$GATEWAY_USER:$GATEWAY_PASSWORD" \
  --header 'Content-Type: application/json' \
  --data '{
    "username": "AUTHENTICATED_GATEWAY_USERNAME",
    "requestId": "unique-business-request-id",
    "expectedVersionId": "VERSION_ID",
    "parameters": {"excelPath": "rpa-file://01J..."}
  }'
```

`AUTHENTICATED_GATEWAY_USERNAME` 必须在上传 multipart 字段和创建 JSON body 中相同；Basic 用户名是认证身份，不会自动成为审计 `username`，除非网关明确做此映射。Windows 本地路径仍可兼容，但路径必须存在于 Agent 执行机，不能用调用方电脑上的路径替代上传。

```bash
curl -X GET "${RPA_BASE_URL}/svc/processes" \
  -H "Accept: application/json"

curl -X POST "${RPA_BASE_URL}/svc/processes/${PROCESS_ID}/tasks" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json" \
  -d '{
    "agentId": "01JAGENTIDEXAMPLE0000000000",
    "username": "网关操作员",
    "requestId": "inventory-audit-20261106-0001",
    "expectedVersionId": "01JVERSIONIDEXAMPLE000000000",
    "parameters": {"shopName": "广州店"}
  }'
```

`${RPA_BASE_URL}`、`${PROCESS_ID}` 和示例 ID 应替换为部署地址及实际接口返回值。示例没有添加认证 Header，因为认证由外部统一认证网关负责；如果网关部署要求传递其自身凭证，应按部署约定在网关侧处理。

Agent 操作日志 V1 的接口、模型和服务身份边界见 [Agent 操作日志 V1](25-agent-operation-log-v1.md)。

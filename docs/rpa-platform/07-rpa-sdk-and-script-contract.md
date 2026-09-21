# 07. rpa_sdk 与流程脚本契约

## 1. 目标

`rpa_sdk` 是流程脚本访问平台运行时能力的唯一 Python 入口。业务脚本不拼接平台 API、不读取 Agent 内部文件、不管理 OTP HTTP 细节。

## 2. 脚本包

```text
process-package.zip
  rpa.yaml
  requirements.lock
  src/main.py
  src/modules/                 # 当前流程专属模块
  src/workflows/               # 流程步骤和页面对象
  schemas/result.json
  tests/smoke_test.py
  resources/
```

例如当前仓库的 `src/tmall_prescription/` 迁移为平台中的 `processes/tmall-prescription/`。流程源码在平台仓库的 `processes/{process_code}/` 下维护。流程专属代码放在该流程的 `src/modules/`；跨流程复用代码必须作为独立版本化 wheel 放入 `packages/rpa-modules/`，通过 `requirements.lock` 引用。流程包不能引用 API、Agent 的内部源码，也不能把多个流程合并到同一个 venv。

## 3. manifest

流程创建时先上传 ZIP；Web/API/CLI 都以包内 `rpa.yaml` 为 `code`、`version` 及可选名称、说明、负责人的事实来源，避免页面或命令行重复填写产生不一致。首建接口的 `package` 必填，服务端会再次校验包；兼容字段只能传递相同值或补齐 manifest 未提供的可选字段，不能覆盖包内值。

```yaml
schemaVersion: 1
code: douyin-prescription
version: 1.3.0
runtime:
  python: 3.12.4
  entrypoint: src/main.py
  lockfile: requirements.lock
execution:
  mode: SERIAL
  timeoutSeconds: 3600
  gracefulShutdownSeconds: 15
  parallelLimitPerAgent: 1
browsers:
  allowed: [chrome, sincerely]
parameters:
  type: object
  required: [serviceUrl, shopName]
```

## 4. 运行环境变量

| 变量 | 用途 | 脚本可写 |
|---|---|---|
| `RPA_EXECUTION_ID` | 当前执行 ID | 否 |
| `RPA_INPUT_FILE` | 参数 JSON | 否 |
| `RPA_OUTPUT_FILE` | 结果 JSON | 仅通过 SDK/原子写入 |
| `RPA_SERVER_URL` | 服务端地址 | 否 |
| `RPA_EXECUTION_TOKEN` | SDK 短期执行凭证 | 否 |
| `RPA_AGENT_ENDPOINT` | Agent 日志/进度/附件通道 | 否 |
| `RPA_BROWSER_SPEC_FILE` | 浏览器配置 | 否 |

## 5. SDK API

```python
from rpa_sdk import context, log, progress, artifact, otp

context.inputs                 # 脱敏后的输入映射
context.execution_id           # 当前执行 ID
context.started_at             # UTC 开始时间
log.info(event, message, step=None, **fields)
log.warning(event, message, step=None, **fields)
log.error(event, message, step=None, error=None, **fields)
progress.update(percent, step=None, message=None)
artifact.upload(path, type="screenshot")
otp.open_session(channel, timeout_seconds)
otp.list_queues()
otp.create_queue(name, consume_order="FIFO", remark="", message_ttl_minutes=5)
otp.queue_messages(queue, page=1, page_size=20)
session.wait_code()
context.complete(result_mapping)
context.fail(code, message)
```

## 6. OTP 核心行为

```python
session = otp.open_session(
    channel=context.inputs["otpChannel"],
    timeout_seconds=120,
)
page.click_send_code()
code = session.wait_code()
```

SDK 内部：

1. 从运行上下文读取执行 Token。
2. 校验队列是任务授权队列。
3. 创建当前 channel_id 的唯一活动 Session。
4. 以总超时预算长轮询服务端。
5. 只匹配 Session 创建之后的下一条有效短信。
6. 收到消息 ID 后调用原子消费。
7. 只返回当前调用的验证码字符串并清除本地临时引用。

`list_queues()` 和 `queue_messages()` 用于队列选择和运维查询；原 `open_session(channel=...)` 保持兼容。队列不会自动失效，队列配置中的 `message_ttl_minutes` 规定消息入队后的最大堆积时长；超时消息标记为 `EXPIRED`，消费接口返回 `OTP_EXPIRED`。

Agent 不介入上述任何步骤。

## 7. 日志契约

```json
{
  "event": "login.started",
  "message": "开始登录",
  "step": "login",
  "fields": {"shop": "masked-shop"}
}
```

SDK 自动增加 `execution_id`、`attempt`、`seq`、时间和级别。字段脱敏规则覆盖 password、token、cookie、authorization、code、phone、sms、secret。

## 8. 结果契约

脚本必须最终调用 `context.complete()` 或 `context.fail()`。结果文件需通过版本 Schema 校验。未捕获异常由 Agent 包装为 `SCRIPT_UNHANDLED_EXCEPTION`；业务失败应使用稳定业务错误码。

## 9. 兼容当前仓库

迁移顺序：

1. 保留现有入口和 Selenium 逻辑。
2. 用适配器把旧配置文件映射到 `RPA_INPUT_FILE`。
3. 先把 `print()` 由 Agent 捕获为 legacy 日志。
4. 高价值步骤迁移到 `rpa_sdk.log`。
5. 将浏览器驱动发现逐步移到 Agent，脚本接收 `RPA_BROWSER_SPEC_FILE`。
6. 每个流程独立维护 lock 文件，停止把根项目依赖合集当成运行环境。

## 10. SDK 测试

- fake server 测试等待、超时、重试、401、队列禁用和原子消费。
- 并发两个 SDK client 争抢同一消息，只允许一个成功。
- 日志脱敏快照测试。
- 断网后恢复的 seq、结果和附件补报测试。
- API contract test 确认 SDK 不依赖 Agent OTP 接口。


## 拼多多非药商品流程（2026-09-18）

新增独立流程包 `processes/pdd-non-drug-sale`，使用 DrissionPage 接入 Agent 的 CDP 浏览器。输入为 Excel 路径及明确的售价规则；一行商品对应一个单规格商品。按商品名搜索分类、选择弹窗首项、等待分类加载、选择精确品牌，再填写图片、标题、库存、价格、规格编码并提交。完整契约见 [13-pdd-non-drug-sale.md](13-pdd-non-drug-sale.md)。本次不变更平台 Web、后端 API、数据库或表结构。SDK 本地运行能力现包含 OTP、控制台日志与浏览器直启；日志 JSON/text 均只写 stdout，Agent 的结构化上报和附件上报属于后续扩展。


## SDK 本地运行更新（2026-09-20）

以 [14-sdk-local-runtime.md](14-sdk-local-runtime.md) 为本地运行、控制台日志与浏览器启动的现行契约。PDD 1.1.0 使用 SDK 本地直启，无需 RPA_BROWSER_SPEC_FILE。控制台日志包含系统/业务分类与商品上下文；结果改为 logOutput=console 和 executionId。旧文中的日志文件及强制 CDP 配置仅描述 1.0.0。平台托管、日志补报为后续扩展；本次 Web、HTTP API 与数据库表结构不变。

# 07. rpa_sdk 与流程脚本契约

## 1. 目标

`rpa_sdk` 是流程脚本访问平台运行时能力的唯一 Python 入口。业务脚本不拼接平台 API、不读取 Agent 内部文件、不管理 OTP HTTP 细节。

## 2. 脚本包

CLI 支持直接指定流程目录，由 `create/publish --package <目录>` 自动构建临时 ZIP 后校验、上传；也兼容现有 ZIP。目录以 `rpa.yaml` 所在层为根。`validate` 同样支持目录；实际交给服务端的仍是 ZIP。自动排除项和限制以 MVP 发布 CLI 章节及 `apps/process-cli/README.md` 为准。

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

### OTP 单手机号多队列改造（本期已实施，MySQL live 已验证、真机待验证）

本期 D01–D09 全部采纳评审稿推荐方案。SDK 侧变更如下：

- `open_session(channel=...)` 继续用 channel 选择业务规则，不把手机号锁交给流程代码管理；服务端负责手机号规范化与并发互斥。
- 流程统一**先申请 Session，成功后再点击／调用发送验证码**；Session 申请返回 `PHONE_BUSY`（同手机号占用）或 `CHANNEL_BUSY`（同 channel 占用）时不触发发送动作。SDK 暴露 `OtpPhoneBusy`、`OtpSessionExpired` 与既有 `OtpChannelBusy`（均继承 `OtpError`，并从 `rpa_sdk` 包根导出），业务脚本据此决定重试，兼容原有 `OtpChannelBusy` 捕获代码。
- `open_session()` 接受可选 `execution_id`（缺省读 `RPA_EXECUTION_ID`，再缺省 `current`）与可选 `request_id`。传入 `request_id` 时，网络响应丢失后的重试会复用同一活动 Session，不会误报 `CHANNEL_BUSY`；不传时保持原有立即失败语义。
- `timeoutSeconds` 与服务端 `expires_at` 语义一致；旧 Session 到期后不再发送或消费。等待时服务端返回 `410 / OTP_SESSION_EXPIRED` 时 SDK 抛 `OtpSessionExpired` 并停止轮询（锁已由服务端释放，不重复关闭）；等待超时、发送动作失败、流程取消、其他等待失败时仍主动关闭 Session。服务端到期作为最终恢复手段，不依赖客户端 `finally` 一定执行。
- 天猫极致建品从现有 `RPA_INPUT_FILE` 读取账号密码。页面要求短信验证时按手机号匹配 OTP 通道，优先通过会话取码，必要时查询同通道的本轮短信。参数与运行配置见 `processes/tmall_sale/DESIGN.md`。
- SDK 提供 `acquire(channel=..., acquire_timeout=180, timeout_seconds=120, retry_interval=1, cancelled=None)` 上下文管理器；只对 `PHONE_BUSY/CHANNEL_BUSY` 限时等待重试。每次 acquire 生成独立 requestId，并在本轮重试中复用；原 `open_session()` 保持立即失败兼容行为。`cancelled` 为可选无参布尔回调（如 `Event.is_set`），获取/等待短信期间均检查，抛 `OtpCancelled`；获取预算耗尽抛 `OtpAcquireTimeout`（继承 `OtpTimeout`）。重试不保证 FIFO 公平性。
- 流程仅在进入 acquire 上下文后触发一次发送验证码；SDK 不重试页面动作。退出上下文时未消费 Session 主动关闭；清理失败不覆盖原业务异常，附加异常说明，服务端到期负责最终释放。成功消费仍由服务端立即释放，不延长到业务登录成功。
- `session.wait_code(timeout=..., cancelled=...)` 可缩短本地等待预算；服务端 Session 从创建时计时，仍可能先到期。获取和等待使用 monotonic 预算；HTTP 请求不可被回调中断，阻塞时长由 Transport 的请求 timeout 决定，预算在响应后再次检查；网络/其他服务端错误直接传播，不自动申请新 Session 或重新发送验证码。

```python
with otp.acquire(channel=channel_id, acquire_timeout=180, cancelled=stop.is_set) as session:
    page.click_send_code()
    code = session.wait_code(timeout=90)
    page.fill_code_and_login(code)
```

- 服务端"消费短信后释放"与"业务登录成功后释放"是不同语义；当前按消费后释放执行，若要求保持到登录结果确认需另行调整 Session 生命周期和 SDK 释放协议。
- 京东药品普通发品（`jd-drug-sale`）使用相同的店铺会话及标品查询流程，读取「建品类目」后在普通发品页搜索叶子类目，只选择完整类目路径唯一一致的候选，随后进入药品发品。输入、运行及结果约定见 [京东药品普通发品](../../processes/jd_drug_sale/DESIGN.md)。

## 7. 日志契约

```json
{
  "event": "login.started",
  "message": "开始登录",
  "step": "login",
  "fields": {"shop": "masked-shop"}
}
```

SDK 自动增加 `execution_id`、`attempt`、`seq`、时间和级别。SDK 当前保留已有字段脱敏行为；平台执行日志唯一来源分类为 `logSource=PROCESS`，兼容接收旧 category 参数但不输出 `SYSTEM/BUSINESS` 分类。

## 8. 结果契约

当前规范与模板见 [流程输出规范 v1](../../apps/process-cli/docs/result-schema.md)。默认按退出码记录成功/失败、日志始终采集；仅 outputs.enabled:true 的版本需要 Schema。开启时字段由流程定义，可选用 status/errorCode/message/data 模板；保留 PDD 自有结果结构，并维护成功/失败样例做完整本地校验。关闭时无需结果样例。

当前 SDK 尚无已实现的 `context.complete()/context.fail()` 公开接口；脚本通过自身 Runtime 或原子文件写入向 `RPA_OUTPUT_FILE` 输出 JSON 对象，业务失败非零退出。Agent 当前只实现部分 Schema 校验，开启采集时非零退出也保留合法结果到 outputSnapshot，退出状态仍为失败；`SCRIPT_UNHANDLED_EXCEPTION` 是历史目标态，当前非零进程错误为 `PROCESS_EXIT_NONZERO`。逐项实际行为见规范第 6 节。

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

以 [14-sdk-local-runtime.md](14-sdk-local-runtime.md) 为本地运行、控制台日志与浏览器启动的现行契约。PDD 1.1.0 使用 SDK 本地直启，无需 RPA_BROWSER_SPEC_FILE。历史 SDK 控制台的系统/业务分类仅用于旧版本地输出，不作为平台来源；当前 SDK 统一标记 `PROCESS`。平台执行服务负责实时采集、缓存和上报。历史平台托管/日志补报范围由当前日志模块任务清单覆盖。


## 带类型参数与 Excel 输入（2026-11-03）

参数使用 JSON Schema 标准类型 string/integer/number/boolean/object/array，properties 的命名字段须声明 type（或 $ref/组合 Schema）。Excel 字段定义为 type:string + format:excel，不使用非标准 type:excel；Web 显示类型并提供上传控件，仍兼容手填 Agent 本地路径。旧已发布版本的 string excelPath 视为 Excel 字段，保留原版本快照不改写。
上传链路：Web multipart POST /api/v1/task-input-files（processId、expectedVersionId、parameterName、file）；校验真实 XLSX/XLS 工作簿、扩展名、20 MiB 限制后上传 COS，保存 task_input_file 元数据，返回 reference=rpa-file://ID。计划/执行参数快照保存引用字符串，服务端核对文件所属版本、参数名和上传用户名，不接收任意 COS key/URL；定时任务重复使用相同不可变文件。
Agent claim 返回 inputFiles 元数据；下载使用 POST /api/v1/executions/{executionId}/input-files/{fileId}/download，携带 agentId/leaseToken/leaseGeneration。服务器校验当前租约及执行快照实际引用该文件。Agent 下载并核对 SHA-256/字节数，保存到本次执行 input-files 目录；仅运行 input.json 将引用替换为绝对本地路径，数据库快照仍保留引用。失败记录 FAILED、错误码及 PLATFORM 日志，业务脚本不启动。
COS 使用原 execution_prefix 下的 inputs/{id}/file.xlsx 或 file.xls；新增 task_input_file 表，26 位应用 ID、UTC DATETIME(6)、中文 COMMENT、无物理外键，长度超过 64 的列不建立索引。上传/删除写审计；已绑定计划的输入文件保留，禁止删除；未使用文件可由同一上传用户删除，Web 取消/替换草稿时清理。
原流程仍以 excelPath 本地路径读取 Excel，无需理解 COS 或文件引用。新增/上传版本先验证参数类型；原已发布版本不批量重写。所有日期和展示时区按北京时间。


## 任务参数表单与平台执行模式（2026-11-04）

任务参数表单以 schema.required 和 `x-task-visible: true` 决定哪些字段可见；其他可选流程参数留作实现默认值或开发期配置，不出现在普通 Web 任务请求。平台 Agent 提供 `RPA_EXECUTION_SOURCE=platform`；流程可据此应用正式执行语义，本地运行保持自己的调试默认值。

可选字段可用 `x-task-hidden-when: [SHOP_AFFINITY]` 在匹配的分配策略下隐藏，优先于 `x-task-visible: true`。全局必填字段始终显示。扩展值为策略编码数组，省略时沿用原有展示规则。

快手上架 0.2.6 使用员工账号密码登录。固定店铺时隐藏 shopName、loginAccount、loginPassword，使用共享 Profile 与租约内店铺密码配置。其他策略允许成对提供账号密码。会话有效可直接复用，失效且缺少凭据时报 LOGIN_CREDENTIALS_REQUIRED，不回退短信登录。


## 流程创建任务表单精简（2026-11-04）

Schema 普通任务表单默认只显示 required；可选属性需显式设置 `x-task-visible: true`。平台 Agent 设置 `RPA_EXECUTION_SOURCE=platform`；PDD 的正式发布动作由该可信运行来源决定，而非业务 parameters。


## 店铺固定路由与共享Profile实施（2026-12-03）

新增能力按[实施契约](26-shop-profile-implementation.md)及[开发测试任务](../plans/2026-12-03-shop-profile-development-test-tasks.md)逐项交付。originType来自上游店铺目录；Web配置策略，同店跨流程/同机独立RPA共用受管理Profile。GET /api/v1/shops及SHOP_DIRECTORY_NOT_CONFIGURED、SHOP_DIRECTORY_UNAVAILABLE见实施契约。绑定/Profile/账号配置、迁移和浏览器接入仍按测试状态实施，旧流程/计划不自动改写。


## 快手员工短信登录（2026-12-16）

快手 0.2.9 复用有效会话。失效后使用员工验证码登录，先核对号码和快手通道，再由 OtpClient 取得会话并发送一次。禁止跨通道取码及记录验证码。

快手上架 0.2.11 起，固定店铺的 PASSWORD 配置将 11 位登录账号用作员工手机号。缓存失效后流程填好手机号，由操作者在可见的快手页面发送、输入验证码并登录，默认等待 300 秒。流程不填写密码、不读取验证码、不发起 OTP 会话。SMS 配置仍通过 SDK 自动收码。

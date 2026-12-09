# 项目工程规范

本文件是仓库级开发基线。产品设计细节以 `docs/rpa-platform/` 对应分册为准；实现、测试和评审必须同时满足本文件与具体分册。新增能力或改变既有语义时，先更新设计文档，再修改代码。

## 项目目录规范

- 新平台的应用代码、工具和可执行脚本统一放在 `apps/` 对应子项目下；根目录 `scripts/` 保留给旧版流程，不新增平台入口。
- 流程发布工具属于 `apps/process-cli/`。未安装 CLI 时从仓库根目录执行 `python apps/process-cli/rpa-process.py`；安装后使用 `rpa-process` 命令。
- 发布 CLI 的 `--package` 可直接指定包含 `rpa.yaml` 的流程目录，也兼容 ZIP；目录打包和临时包清理由 CLI 完成，开发者无需先手动构建 ZIP。

## Web 结构规范

- 使用 React + TypeScript + Ant Design + React Router。
- RPA 菜单包含 `/processes`、`/task-plans`、`/agents`、`/shops`、`/downloads`；`/agents` 菜单文案为“机器人管理”，`/shops` 为独立“店铺管理”（登录配置、机器绑定与共享 Profile），队列和 AK/SK 保持独立菜单。
- 统一使用 `Sider + Header + Content` 外壳。页面标题、说明和主要新增动作放在 Header 右侧；Content 放统计、筛选和表格。
- 流程列表操作为“创建任务、编辑、详情、删除”，不提供流程级启停按钮。流程状态由版本状态派生：存在 `PUBLISHED` 版本为“启动”，否则为“禁用”。版本启停和删除在流程详情中完成。
- Modal 的 `okText`、`cancelText` 必须显式设置为中文；错误统一使用中文错误码映射和 message toast。

## API 设计规范

- 路径使用 `/api/v1`，资源名复数，JSON 使用 camelCase，数据库字段使用 snake_case。
- 写操作校验用户名、业务状态并写审计；重复请求使用 `X-Request-Id` 或唯一约束保证幂等。
- 流程新增必须同时提交首个版本 ZIP；服务端校验 `rpa.yaml`、入口和 lock 文件，启用结果采集时才校验结果 Schema，然后上传 COS 并发布。
- 执行默认依据退出码记录成功/失败，日志始终采集。`rpa.yaml.outputs.enabled` 缺省为 false，结果 Schema/结果文件可省略；仅显式 true 时要求 Schema 和输出文件。`outputs.resultSchema` 单独存在不隐式启用；需要结果的历史流程须发布带显式开关的新版本。结果规范和模板见 `apps/process-cli/docs/result-schema.md`。
- 禁止创建没有版本的空流程；旧的 `POST /api/v1/processes` 只返回 `PACKAGE_REQUIRED`，新流程统一使用 `POST /api/v1/processes/with-version`。
- Web 新增流程必须先上传并解析 ZIP，`code/version/name/description/owner` 以包内 `rpa.yaml` 为首建事实来源；兼容字段只能在 manifest 缺少可选值时补齐，不能覆盖包内值。
- 流程版本只有 `PUBLISHED`、`RETIRED`。版本状态编辑和删除由版本接口完成；删除最后一个版本时服务端删除流程。
- 计划创建时绑定当时最新的 `PUBLISHED` 版本，后续发布新版本不改变已有计划绑定。
- `rpa.yaml.parameters` 使用 JSON Schema 标准类型；properties 命名字段必须声明 `type`，新增 Excel 上传字段使用 `type: string` + `format: excel`，不得创建自定义 `type: excel`。Web 上传后传文件引用；Agent 校验并下载到执行目录，再把绝对本地路径交给子进程。旧版 `excelPath` 仍兼容用户填写 Agent 本地路径。
- 错误响应至少包含稳定 `code`，并同步登记到 API 契约文档。
- 执行日志来源只使用 `PLATFORM`、`PROCESS`；SDK 与流程输出统一为 `PROCESS`，执行服务及平台监管事件为 `PLATFORM`。日志模块按 `docs/rpa-platform/23-log-module-tasks.md` 的逐任务测试状态执行；本期不新增日志脱敏，SDK 已有行为维持。
- 流程开发必须提供可直接执行的 `rpa-process` CLI；CLI 至少支持包校验和“使用包创建流程并发布首版本”。未安装时使用 `python apps/process-cli/rpa-process.py` 源码入口。

## 数据库规范

- MySQL/MariaDB 使用 `utf8mb4`、`utf8mb4_unicode_ci`、UTC `DATETIME(6)`；主键由应用生成 26 位 ULID。
- MVP 不创建物理外键；关联由 Repository/Application Service 在事务内校验。
- 长度大于 64 的字符串列不直接建立索引；唯一/快速查询使用 SHA-256 `CHAR(64)` 哈希列。
- `created_by` 等操作者字段保存用户名快照。新增字段必须带中文 `COMMENT`，同步 SQLAlchemy schema、迁移、ER 图和字段说明。

## 配置规范

- 开发、测试、预发布、生产统一使用腾讯云 COS，不因环境切换回本地文件存储。
- 数据库、COS、Scheduler 和连接池配置统一从 Nacos YAML 读取；真实密钥不得提交仓库。
- `artifact_prefix`、`execution_prefix` 是 COS object key 前缀，默认分别为 `artifacts/`、`executions/`。
- Kubernetes 只注入 Nacos 地址、namespace、group、data ID 和认证 Secret。
- 单元测试显式使用 `RPA_CONFIG_SOURCE=env` 和隔离 SQLite；真实数据库测试显式启用 Nacos/live 标记。

## 变更与验证

- 设计变更至少同步术语/契约、总体架构、Web、后端、数据库、API 和 MVP 文档中受影响章节。
- 代码变更必须补充对应测试，并运行 API、Agent、Web 测试和 Web 构建。
- 目标态能力必须明确标注为后续扩展，不得覆盖当前 MVP 事实。


## RPA 用户名传输与网关接口（2026-11-06）

需要记录操作者的普通 RPA API 使用 URL query 参数 `username`，不使用用户名 Header；缺失或空白返回 `USERNAME_REQUIRED`。外部统一认证由网关负责，RPA SVC 路由不增加认证方式。网关端点位于顶层：`GET /svc/processes`、`POST /svc/task-input-files` 和 `POST /svc/processes/{processId}/tasks`；任务创建字段在 JSON body，Excel 上传为独立 multipart。未传任务 username 时 created_by 默认为 `system`；不传 agentId 时，只按已绑定 Agent 当前 `QUEUED + RUNNING` 数量升序自动分配，平局只按 Agent ID 稳定排序，不根据 Agent 状态筛选，也不排除忙碌 Agent。没有已绑定且未撤销 Agent 才返回 `NO_AVAILABLE_AGENT`。


## 从流程创建任务与入参校验（2026-11-03）

流程列表和流程详情提供“创建任务”，禁用流程禁止创建。复用任务计划页面的创建弹窗，并预选流程；主菜单仍保持四个。
创建时读取最新 PUBLISHED 版本的 parameterSchema，展示版本号、必填标记、中文说明、默认值。基础类型使用表单控件；对象/数组使用 JSON 编辑。服务端按最终绑定版本再次校验 JSON Schema（required/type/enum/范围/嵌套等），失败时不写入计划或执行，返回 422 PARAMETERS_INVALID 和 details（path/message）。Schema 无效返回 PARAMETER_SCHEMA_INVALID。
客户端提交 expectedVersionId，服务端在创建事务中选择最新 PUBLISHED；若预览版本已变化，返回 409 TASK_PLAN_VERSION_CHANGED，要求重载并核对参数。创建成功固定绑定版本，后续发布不改变该计划。
立即一次性任务使用 IMMEDIATE，创建后只生成一次执行；周期定时任务使用 CRON，Cron 必填并校验，固定北京时间，展示下次触发时间。一次性任务不展示暂停/恢复周期调度操作。参数文件路径指向执行 Agent 机器，平台不验证本机文件存在。
用户已确认：一次性任务可立即执行（IMMEDIATE）或指定时间执行一次（SCHEDULED）；周期任务使用 CRON。SCHEDULED 使用 scheduledAt（必须带时区且晚于当前时间），前端按北京时间解释所选时间，后端转 UTC 存储 scheduled_at DATETIME(6)。非 SCHEDULED 禁止 scheduledAt；非 CRON 禁止 cronExpression。Scheduler 到期只生成一次执行，并原子完成已触发状态/next_fire_at 清空，暂停与恢复保留原定时间，已触发后禁止恢复。任务列表展示中文类型、原定时间、下次触发时间；创建后版本固定。数据库迁移 009 扩展类型枚举、增加 scheduled_at 中文描述并更新 CHECK，保留无外键及索引规范。


## 带类型参数与 Excel 输入（2026-11-03）

参数使用 JSON Schema 标准类型 string/integer/number/boolean/object/array，properties 的命名字段须声明 type（或 $ref/组合 Schema）。Excel 字段定义为 type:string + format:excel，不使用非标准 type:excel；Web 显示类型并提供上传控件，仍兼容手填 Agent 本地路径。旧已发布版本的 string excelPath 视为 Excel 字段，保留原版本快照不改写。
上传链路：Web multipart POST /api/v1/task-input-files（processId、expectedVersionId、parameterName、file）；校验真实 XLSX/XLS 工作簿、扩展名、20 MiB 限制后上传 COS，保存 task_input_file 元数据，返回 reference=rpa-file://ID。计划/执行参数快照保存引用字符串，服务端核对文件所属版本、参数名和上传用户名，不接收任意 COS key/URL；定时任务重复使用相同不可变文件。
Agent claim 返回 inputFiles 元数据；下载使用 POST /api/v1/executions/{executionId}/input-files/{fileId}/download，携带 agentId/leaseToken/leaseGeneration。服务器校验当前租约及执行快照实际引用该文件。Agent 下载并核对 SHA-256/字节数，保存到本次执行 input-files 目录；仅运行 input.json 将引用替换为绝对本地路径，数据库快照仍保留引用。失败记录 FAILED、错误码及 PLATFORM 日志，业务脚本不启动。
COS 使用原 execution_prefix 下的 inputs/{id}/file.xlsx 或 file.xls；新增 task_input_file 表，26 位应用 ID、UTC DATETIME(6)、中文 COMMENT、无物理外键，长度超过 64 的列不建立索引。上传/删除写审计；已绑定计划的输入文件保留，禁止删除；未使用文件可由同一上传用户删除，Web 取消/替换草稿时清理。
原流程仍以 excelPath 本地路径读取 Excel，无需理解 COS 或文件引用。新增/上传版本先验证参数类型；原已发布版本不批量重写。所有日期和展示时区按北京时间。


## 任务参数表单与平台执行模式（2026-11-04）

- 任务参数表单默认只展示 JSON Schema `required` 字段；可选字段仅在明确配置 `x-task-visible: true` 时展示。平台执行身份由 Agent 设置 `RPA_EXECUTION_SOURCE=platform`，流程正式动作不可由任务入参降级为 validate。


## 流程创建任务表单精简（2026-11-04）

- Web 任务参数表单仅显示 JSON Schema `required` 属性及 `x-task-visible: true` 可选属性。Agent 为平台子进程设置 `RPA_EXECUTION_SOURCE=platform`；流程可用此可信来源固定平台业务动作，Web parameters 不应覆盖。



## Agent 在线状态与租约恢复（2026-11-04）

Agent 默认每 5 秒在 run_cycle 起始处向中心发送心跳。`agent_device.status` 是最后一次上报状态，不代表实时在线；有效在线以 `last_seen_at` 距服务端 UTC 当前时间不超过 30 秒计算。Agent 列表 API 返回过期 ONLINE 为 OFFLINE，领取接口也必须拒绝过期心跳，避免孤儿 Agent 接新任务。Web Agent 页面每 5 秒刷新机器列表。

`rpa-agent run` 是当前登录 Windows 用户交互会话中的前台常驻进程，以支持可见浏览器自动化；不是 Session 0 服务。`rpa-agent install-autostart` 注册当前用户登录时启动，需用户登录才能启动可见浏览器；它不是进程崩溃即重启的 watchdog。用户登出、关机或进程退出后停止心跳。

Agent claim 成功即进入 RUNNING；已领取租约过期转 FAILED/AGENT_LEASE_EXPIRED，不重新排队、不自动重领。只有从未领取的 QUEUED 执行可以由 Agent claim。

Windows 关闭进程后的自动恢复当前通过用户登录自启和中心租约安全回收实现；进程崩溃且用户仍登录时的即时重启需 Windows Task Scheduler 监控任务或后续 supervisor/watchdog 能力。


## 执行状态最小集合（2026-11-04）

执行状态仅有 `QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELLED`。任务创建后为 `QUEUED`；Agent claim 成功即转为 `RUNNING`，包含本机下载、venv 准备和流程子进程执行阶段。claim 后的准备/启动失败转为 `FAILED` 并上报 `PLATFORM` 日志；已领取租约过期转 `FAILED/AGENT_LEASE_EXPIRED`，不回队列、不自动重领。取消请求由 `cancel_requested_at` 表示，终态为 `CANCELLED`。旧状态由 Migration 011 归并。

# 02. React Web 管理端详细设计

## 1. 产品定位与用户

Web 管理端是工作型控制台，不承担流程脚本编辑器。主要用户：

当前 MVP 执行日志使用 HTTP 增量轮询和 `afterSeq/nextCursor` 分页，支持来源/级别筛选；SSE/WebSocket 是后续目标态，不属于当前验收范围。

| 角色 | 核心任务 |
|---|---|
| 管理员 | 用户、角色、Agent、OTP 设备、系统配置 |
| 流程发布者 | 新建流程、上传版本、维护参数 Schema、发布和停用 |
| 调度员 | 生产任务计划、选择 Agent、暂停计划、重派任务 |
| 操作员 | 查看任务、日志、截图，取消和重试 |
| 审计员 | 只读查看执行、验证码审计和操作记录 |

## 2. 技术设计

执行详情的业务结果是可选项；outputSnapshot 为 null 时显示“暂无业务结果，请查看状态和日志”，不展示伪造的空对象。空对象 {} 是合法的已采集结果，不能与 null 混淆。状态、退出码、日志不依赖业务结果是否采集。

RPA 页面时间统一固定在 `Asia/Shanghai` 显示。接口 ISO 时间的 `Z`/偏移量必须参与解析；旧接口无时区的数据库 UTC 时间按 UTC 兼容解析，不按浏览器本地时区解释。绑定码弹窗显示“过期时间（北京时间）”，提示使用本机执行服务绑定。

- React 19、TypeScript、Vite。
- React Router 管理路由。
- TanStack Query 管服务端状态、缓存和请求取消。
- Ant Design 提供表格、表单、弹窗、日期和树控件。
- React Hook Form + JSON Schema adapter 生成参数表单。
- Zustand 只保存登录用户、租户、主题等客户端状态。
- SSE 接收任务日志；WebSocket 接收设备在线、任务状态等轻量事件。
- OpenAPI 生成 TypeScript client，禁止页面直接手写字段名拼请求。

## 3. 信息架构

### MVP 页面基线

RPA 菜单和路由显示流程、任务计划、机器人管理、客户端安装包四个入口：`/processes`、`/task-plans`、`/agents`、`/downloads`。`/agents` 的产品文案为“机器人管理”，API 与数据模型继续使用 Agent。执行记录不设独立菜单，任务计划行内打开最近执行详情和日志；历史执行 API 保持可用。页面统一复用 `Sider + Header + Content` 外壳；页面主要新增动作放在 Header 右侧，Content 内先放统计和表格，不放刷新按钮。流程列表操作为编辑、详情、删除；流程状态由版本状态派生，版本启停和删除在详情中完成。

```text
/dashboard
/processes
  /processes/:processId
  /processes/:processId/versions/:versionId
/task-plans
  /task-plans/new
  /task-plans/:planId
/agents
  /agents/:agentId
/downloads
/queues
/access-keys
/otp/devices
/audit
/settings/users
/settings/roles
```

当前队列管理与通用 API 凭证管理的实际 Web 路由分别为 `/queues` 和 `/access-keys`。根路径及未知路径重定向到 `/queues`；部署 Web 静态资源时，服务端必须将这两个前端路由及其他未知前端路径回退到 `index.html`，由 React Router 完成页面匹配。

左侧导航固定宽度，顶部放页面标题、说明和当前页面主要动作；全局租户、搜索、通知和用户菜单按产品壳层需要保留。主要新增动作必须与既有队列页面一致放在 Header。

## 4. 页面设计

### 4.1 登录页

字段：服务环境（仅非生产可见）、账号、密码、记住账号。登录成功根据 `returnUrl` 返回；连续失败展示剩余锁定时间。设备验证码或 SSO 可作为后续扩展。

### 4.2 概览

```text
┌─────────────────────────────────────────────────────────────┐
│ 今日执行 128  成功率 96.8%  排队 7  在线 Agent 12/14       │
├──────────────────────────┬──────────────────────────────────┤
│ 近 7 日成功/失败趋势     │ Agent 负载与离线告警            │
├──────────────────────────┼──────────────────────────────────┤
│ 失败最多的流程           │ 最近失败任务                    │
└──────────────────────────┴──────────────────────────────────┘
```

所有指标可点击进入带预设筛选的任务列表。统计卡只展示关键数字，详细说明放 tooltip。

### 4.3 流程列表

表格列：流程名称/编码、状态、最新发布版本、执行模式、更新时间、负责人、操作。

筛选：关键字、状态、负责人。操作：编辑、详情、删除。流程新增必须同时提交首个版本号和流程 ZIP。

新建流程字段：名称、唯一编码、说明、负责人、执行模式、默认并行数、允许浏览器、标签。选择串行时显示原因提示，但无需输入说明文本。

### 4.4 流程详情与版本

详情使用页签：`基本信息 | 版本 | 关联计划 | 运行统计 | 审计`。

版本表格列：版本号、发布序号、状态、Python、入口、Schema 版本、制品哈希、大小、发布人、发布时间。版本详情展示：

- `rpa.yaml` 解析结果。
- 参数 Schema 预览和试填。
- `requirements.lock` 摘要和依赖差异。
- 支持的浏览器、执行模式、并行上限。
- 制品哈希、COS object key、smoke test 结果。
- 使用 `LATEST_PUBLISHED` 的受影响计划预检。

发布操作必须二次确认，发布后版本内容不可编辑。MVP 版本只有 `PUBLISHED/RETIRED`，详情中可启用、停用和删除；删除最后版本时流程同步删除。

MVP 版本上传期间显示「上传并发布」按钮的加载状态并锁定提交，直到本次发布请求和列表刷新结束。

### 4.5 生产任务计划

采用四步表单，步骤间保存前端草稿；最后一次提交由服务端完整校验。

```text
1 选择流程版本  ->  2 配置运行参数  ->  3 选择执行目标  ->  4 触发与确认
```

**步骤 1：流程和版本**

- 选择流程。
- 版本策略默认 `最新发布版本`，可切换 `指定版本`。
- 最新模式显示“当前将使用 v1.3.0”，并提示未来触发可能使用新版。
- 指定模式显示可发布版本列表、发布时间和状态。

**步骤 2：参数和浏览器**

- 根据当前解析版本的 JSON Schema 生成参数表单。
- 敏感字段只能覆盖，不能回显原值。
- 浏览器选择 Chrome/Sincerely、版本范围、profile 策略、窗口尺寸、下载策略。
- 最新版本策略下显示“发布新版后将按新版 Schema 重新校验”。

**步骤 3：Agent**

- `指定 Agent`：表格选择一个设备，显示在线、版本、浏览器、标签、当前运行/排队数。
- `自动选择`：选择必要标签、系统、浏览器能力；右侧显示当前候选 Agent 数量。
- 指定 Agent 离线仍可保存，但立即执行前必须明确确认任务将等待。

**步骤 4：触发**

- `立即执行`：保存计划并生成一次任务。
- `定时执行`：Cron 构建器、时区、生效/失效时间、失火策略、是否启用。
- 高级配置：优先级、执行超时、重试次数、重试退避、失败通知。
- 确认页展示完整快照，敏感参数显示掩码。

提交成功：立即计划跳转到任务详情；定时计划跳转到计划详情。

### 4.6 任务计划列表与详情

列表列：计划名称、创建人、任务类型、执行时间、绑定版本号、状态、操作。执行时间统一展示：SCHEDULED 取 scheduledAt，CRON 取 nextFireAt，IMMEDIATE 取计划创建时间。列表不单独展示 Cron 表达式、原定时间、下次触发时间或最近执行摘要。计划状态由最近一次执行派生；`QUEUED` 展示“待运行”，后续展示“运行中”“成功”“失败”或“已取消”，不使用静态“已提交”代替执行状态。计划行内提供最近执行详情/日志及活动执行取消操作，不设独立执行记录菜单。

执行详情弹窗顶部展示状态、执行 Agent、退出码和错误信息。下方分为“执行日志”“输入参数”“输出结果”三个标签页，每次打开默认展示执行日志。日志表格固定表头，宽度不足时表格内部滚动。输入和输出以可复制的格式化 JSON 展示，保留缩进，长文本自动折行，超高内容在区域内滚动。

执行详情日志使用 Ant Design `Pagination` 和服务端游标分页：默认每页 10 条，可选 30、50、100 条；按 `afterSeq/nextCursor/hasMore` 请求，来源、级别或页大小变化后返回第一页，并将选定页大小传给服务端 `limit`。

详情顶部操作：立即触发、暂停/启用、编辑、克隆。编辑只影响未来执行。已有任务的参数、版本、Agent 快照不变。

详情区域：基本配置、调度配置、参数快照、最近 20 次执行、成功率趋势、配置错误。如果 `LATEST_PUBLISHED` 在新版下校验失败，页面顶部展示阻断条，并提供“按新版修复参数”。

### 4.7 任务列表

表格列：任务 ID、流程、实际版本、来源计划、触发类型、Agent、执行模式、状态、计划/开始/结束时间、耗时。

状态筛选包括：排队、Agent 本地等待、准备环境、运行、成功、失败、取消、丢失、配置错误、版本不可用。支持保存筛选视图、导出 CSV 和批量取消排队任务。

### 4.8 任务详情

```text
┌──────────────────────────────────────────────────────────────┐
│ 任务 #01K...  RUNNING  抖音处方审核 v1.3.0  [取消] [重试]  │
├──────────────────────────────┬───────────────────────────────┤
│ 状态时间线 / 当前步骤        │ Agent / 浏览器 / 运行资源     │
├──────────────────────────────┴───────────────────────────────┤
│ 页签：实时日志 | 输入输出 | 截图附件 | 执行事件 | 审计      │
│                                                              │
│ 10:12:31 INFO login.started 开始登录                         │
│ 10:12:35 INFO otp.waiting 等待验证码                         │
└──────────────────────────────────────────────────────────────┘
```

实时日志提供级别、步骤、关键词过滤，暂停滚动、跳到最新、复制单行、下载 NDJSON。日志到达时不改变表格列宽。断线显示“正在重连”，恢复后从最后 `seq` 补拉。

取消操作显示当前状态和含义。运行中的任务通过 `cancel_requested_at` 标记取消请求，Agent 结束子进程后转为 `CANCELLED`。

### 4.9 Agent 列表与详情

列表列：名称、在线、版本、系统、用户会话、浏览器、标签、运行数、排队数、CPU/内存、最后心跳。

详情：能力、当前任务、本地等待队列、历史任务、磁盘/缓存、浏览器 profile、更新状态、审计。可进行重命名、标签、禁用领取、清理空闲缓存、触发更新、撤销绑定。Web 不提供任意命令执行终端。

“客户端安装包”页集中说明并下载健客短信接收器 Android OTP APK 与 Windows 桌面机器人 EXE/MSI。下载 APK 与下载 EXE 主按钮统一放在各自卡片标题栏右侧；EXE 仅在 NSIS 包可用时展示，MSI 下载继续放在包详情内。Android OTP 使用 `GET /api/v1/android-otp/releases/latest` 查询、`GET /api/v1/android-otp/releases/latest/apk` 下载；发布脚本为 `apps/android-otp/scripts/publish-cos.py`。桌面机器人使用 `GET /api/v1/desktop-agent/releases/latest` 查询及 `GET /api/v1/desktop-agent/releases/latest/{format}` 下载；发布脚本为 `apps/desktop-agent/scripts/publish-cos.py`。两者使用共享 `artifact_prefix` 下各自隔离的目录和 `latest.json` 清单；API 校验对象路径、大小与 SHA-256，不向 Web 暴露 COS key。

### 4.10 OTP 队列与 Android 设备

OTP 队列页面展示名称、编码、授权流程、Android 写入设备、有效期、最近上报和消费成功率。消息列表只展示掩码、发送方、关联键掩码、状态和时间。

Android 设备页面展示绑定状态、应用版本、权限、队列、最后同步、outbox 数量和错误。管理员可生成一次性绑定二维码和撤销设备。

> 本期改造目标（本期已实施，MySQL live 已验证、真机待验证）：若 Web 展示或调用 channel／Session 相关接口，需按 [08-api-contracts.md](08-api-contracts.md) 增加 `PHONE_BUSY`、`DEVICE_CHANNEL_FORBIDDEN`、channel 失效等中文错误映射；队列详情可同步展示设备／手机号／channel 便于排障。独立的 Web channel 管理页面、设备—队列授权关系属于待确认／独立扩展，首期不新增菜单，App 管理 channel 即可满足。

## 5. 全局交互

### 5.1 加载与错误

- 表格首次加载使用骨架，翻页保留旧数据并显示顶部进度。
- 请求错误展示可操作信息和 `trace_id`，不直接显示后端堆栈。
- 表单 422 错误定位到具体字段；跨字段错误显示在相关分组顶部。
- 破坏性操作使用确认弹窗，确认按钮使用明确动词，如“取消任务”。

### 5.2 实时状态

- Agent 在线和任务状态通过 WebSocket 更新 TanStack Query 缓存。
- 日志单独使用 SSE，避免大日志阻塞设备事件。
- 页面后台超过 5 分钟降低刷新频率，恢复前台立即重新校准状态。

### 5.3 权限

路由守卫只改善体验，服务端仍执行最终授权。无权限的菜单隐藏；有查看权无操作权时，按钮显示但禁用并说明需要的角色。

## 6. 前端目录

```text
web/
  src/app/              # router、providers、layout
  src/features/
    processes/
    task-plans/
    executions/
    agents/
    otp/
    audit/
  src/components/       # 通用表格、状态、日志流、Schema 表单
  src/api/generated/    # OpenAPI 生成，不手改
  src/api/realtime/     # SSE/WebSocket
  src/auth/
  src/testing/
```

## 7. 可访问性与响应式

最低支持 1280px 桌面宽度；1024px 下侧栏折叠，表格横向滚动。移动端只支持查看和审批，不支持复杂计划编辑。所有图标按钮有 tooltip 和可访问名称，表单错误与字段关联，状态不只依赖颜色表达。

## 8. 前端验收

- 可以完成流程创建、版本上传发布、立即/定时计划、指定/自动 Agent 全链路。
- `FIXED/LATEST_PUBLISHED` 的页面文案、请求字段和详情展示一致。
- 日志断开重连不丢序号、不重复展示。
- 敏感字段不出现在浏览器日志、URL、埋点和错误提示中。
- Playwright 覆盖核心路径、权限、配置错误、Agent 离线和任务取消。


## 中文用户名传输修复（2026-11-03）

RPA Web 的 JSON 和 multipart 写请求均通过统一用户名请求头生成器发送 X-Username-UTF8。页面可接收 username 属性（缺省仍为 web-user，当前尚未接入登录身份）；版本发布人、计划创建人显示 API 返回的 createdBy 原文，支持中文。

原生 file input 不将 Form 中的 File 回写到 DOM value；Form 通过 files[0] 收集，避免浏览器 InvalidStateError，使中文用户名上传链路可实际操作。

任务创建表单按 Schema 显示每个字段的数据类型。`type:string, format:excel` 默认使用 Excel 上传控件，兼容的旧 `excelPath` 可选上传 Excel 或填写 Agent 本地路径。仅接受 `.xlsx/.xls` 且前端最多 20 MiB；上传成功显示原文件名，参数提交内部文件引用，不显示 COS key。取消/替换未绑定文件会清理上传草稿，正在上传期间禁用任务提交。


## 从流程创建任务与入参校验（2026-11-03）

流程列表和流程详情提供“创建任务”，禁用流程禁止创建。复用任务计划页面的创建弹窗，并预选流程；RPA 主菜单显示流程、任务计划、机器人管理和客户端安装包入口。
创建时读取最新 PUBLISHED 版本的 parameterSchema，展示版本号、必填标记、中文说明、默认值。基础类型使用表单控件；对象/数组使用 JSON 编辑。服务端按最终绑定版本再次校验 JSON Schema（required/type/enum/范围/嵌套等），失败时不写入计划或执行，返回 422 PARAMETERS_INVALID 和 details（path/message）。Schema 无效返回 PARAMETER_SCHEMA_INVALID。
客户端提交 expectedVersionId，服务端在创建事务中选择最新 PUBLISHED；若预览版本已变化，返回 409 TASK_PLAN_VERSION_CHANGED，要求重载并核对参数。创建成功固定绑定版本，后续发布不改变该计划。
立即一次性任务使用 IMMEDIATE，创建后只生成一次执行；周期定时任务使用 CRON，Cron 必填并校验，固定北京时间，展示下次触发时间。一次性任务不展示暂停/恢复周期调度操作。参数文件路径指向执行 Agent 机器，平台不验证本机文件存在。
用户已确认：一次性任务可立即执行（IMMEDIATE）或指定时间执行一次（SCHEDULED）；周期任务使用 CRON。SCHEDULED 使用 scheduledAt（必须带时区且晚于当前时间），前端按北京时间解释所选时间，后端转 UTC 存储 scheduled_at DATETIME(6)。非 SCHEDULED 禁止 scheduledAt；非 CRON 禁止 cronExpression。Scheduler 到期只生成一次执行，并原子完成已触发状态/next_fire_at 清空，暂停与恢复保留原定时间，已触发后禁止恢复。任务列表展示中文类型、原定时间、下次触发时间；创建后版本固定。数据库迁移 009 扩展类型枚举、增加 scheduled_at 中文描述并更新 CHECK，保留无外键及索引规范。

生产构建新增日历/Schema 表单后，依赖统一进入 vendor 分包，避免 React、Ant Design、dayjs 及共享 CommonJS helper 形成循环依赖。除单元测试和构建外，实际浏览器加载构建产物验证创建任务入口与入参表单。


## 带类型参数与 Excel 输入（2026-11-03）

参数使用 JSON Schema 标准类型 string/integer/number/boolean/object/array，properties 的命名字段须声明 type（或 $ref/组合 Schema）。Excel 字段定义为 type:string + format:excel，不使用非标准 type:excel；Web 显示类型并提供上传控件，仍兼容手填 Agent 本地路径。旧已发布版本的 string excelPath 视为 Excel 字段，保留原版本快照不改写。
上传链路：Web multipart POST /api/v1/task-input-files（processId、expectedVersionId、parameterName、file）；校验真实 XLSX/XLS 工作簿、扩展名、20 MiB 限制后上传 COS，保存 task_input_file 元数据，返回 reference=rpa-file://ID。计划/执行参数快照保存引用字符串，服务端核对文件所属版本、参数名和上传用户名，不接收任意 COS key/URL；定时任务重复使用相同不可变文件。
Agent claim 返回 inputFiles 元数据；下载使用 POST /api/v1/executions/{executionId}/input-files/{fileId}/download，携带 agentId/leaseToken/leaseGeneration。服务器校验当前租约及执行快照实际引用该文件。Agent 下载并核对 SHA-256/字节数，保存到本次执行 input-files 目录；仅运行 input.json 将引用替换为绝对本地路径，数据库快照仍保留引用。失败记录 FAILED、错误码及 PLATFORM 日志，业务脚本不启动。
COS 使用原 execution_prefix 下的 inputs/{id}/file.xlsx 或 file.xls；新增 task_input_file 表，26 位应用 ID、UTC DATETIME(6)、中文 COMMENT、无物理外键，长度超过 64 的列不建立索引。上传/删除写审计；已绑定计划的输入文件保留，禁止删除；未使用文件可由同一上传用户删除，Web 取消/替换草稿时清理。
原流程仍以 excelPath 本地路径读取 Excel，无需理解 COS 或文件引用。新增/上传版本先验证参数类型；原已发布版本不批量重写。所有日期和展示时区按北京时间。


## 任务参数表单与平台执行模式（2026-11-04）

流程任务表单只展示参数 Schema 的 required 字段及显式标记 `x-task-visible: true` 的可选字段。流程详情/列表的创建入口固定当前流程；任务计划页新增任务允许选择流程。Chrome/Sincerely 与是否无头属于平台运行配置；自动化模式当前未接入 Agent，故不放入表单或 browser JSON。

可选字段可用 `x-task-hidden-when: [SHOP_AFFINITY]` 在匹配的分配策略下隐藏，优先于 `x-task-visible: true`。全局必填字段始终显示。字符串声明 `format: password` 时使用密码框，仅遮挡显示，存储方式不变。


## 流程创建任务表单精简（2026-11-04）

创建任务的流程参数表单只渲染 Schema.required 字段和显式 `x-task-visible: true` 的可选字段。PDD 普通 Web 创建表单只有 Excel 输入；不暴露 mode、过滤或延时调试参数。平台任务保留浏览器类型和 headless；未实现的 automationMode 不显示也不提交。



## Agent 在线状态与租约恢复（2026-11-04）

Agent 默认每 5 秒在 run_cycle 起始处向中心发送心跳。`agent_device.status` 是最后一次上报状态，不代表实时在线；有效在线以 `last_seen_at` 距服务端 UTC 当前时间不超过 30 秒计算。Agent 列表 API 返回过期 ONLINE 为 OFFLINE，领取接口也必须拒绝过期心跳，避免孤儿 Agent 接新任务。Web Agent 页面每 5 秒刷新机器列表。

Tauri Agent 运行于当前登录 Windows 用户交互会话，以支持可见浏览器自动化；不是 Session 0 服务。自动启动复选框写入当前用户 Run 项，启动 watchdog 监护桌面进程；异常退出后自动重启，正常退出则停止。用户登出或关机后停止心跳。

Agent claim 成功即进入 `RUNNING`；已领取租约过期转 `FAILED/AGENT_LEASE_EXPIRED`，不重新排队、不自动重领。只有未领取的 `QUEUED` 执行可以再次 claim。claim 和回收写 `PLATFORM` 日志。

桌面 Agent 自动启动使用当前用户 Run 项；开启后启动 watchdog 监护桌面进程，异常退出后自动重启，正常退出则停止。服务端租约负责识别失联执行，Agent 重启后不重放已 claim 任务。


## 执行状态最小集合（2026-11-04）

Agent claim 成功即进入 `RUNNING`；本机准备和流程执行期间保持运行中。claim 后准备失败或租约/心跳过期转为 `FAILED`，不回队列、不自动重领。取消请求由 `cancel_requested_at` 表示，Agent 停止后完成为 `CANCELLED`。
已领取执行租约/心跳过期转为 FAILED/AGENT_LEASE_EXPIRED 并清除租约，不回队列；版本不可用通过错误响应表示，不是执行状态。
当前 Web 展示 `PENDING_ASSIGNMENT`（待分配）、`QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELLED` 六种执行状态。执行详情同时显示当前执行 Agent 名称和 ID；待分配时显示“待分配”。

Agent 操作日志 V1 的接口、模型和服务身份边界见 [Agent 操作日志 V1](25-agent-operation-log-v1.md)。


## SDK OTP 占用等待统一封装（2026-12-02）

`rpa-sdk` 新增 `OtpClient.acquire()`：先成功申请 Session，再进入上下文执行发送验证码；仅对 PHONE_BUSY/CHANNEL_BUSY 按间隔重试，提供总等待预算、取消回调及异常清理。原 open_session 保持立即返回占用错误；服务端依旧负责手机号/channel 互斥、Session到期和消费释放，不增加服务端排队。详细接口及HTTP超时边界见 07-rpa-sdk-and-script-contract.md 第6节。本次无Web页面、数据库字段或HTTP契约变更；原有Session接口沿用。


## 店铺固定路由与共享Profile实施（2026-12-03）

新增能力按[实施契约](26-shop-profile-implementation.md)及[开发测试任务](../plans/2026-12-03-shop-profile-development-test-tasks.md)逐项交付。originType来自上游店铺目录；Web配置策略，同店跨流程/同机独立RPA共用受管理Profile。GET /api/v1/shops及SHOP_DIRECTORY_NOT_CONFIGURED、SHOP_DIRECTORY_UNAVAILABLE见实施契约。绑定/Profile/账号配置、迁移和浏览器接入仍按测试状态实施，旧流程/计划不自动改写。


### 统一品牌图标（2026-12-04）

Web 控制台左上角品牌区及浏览器标签页采用与桌面 Agent 相同的计算机自动化图标。品牌区显示 30px 图标及原有标题，素材保存在 public/rpa-icon.svg，浏览器同时提供多尺寸 rpa-icon.ico。图标圆角外保持透明。


## 店铺账号管理入口补充（2026-12-07）

Web新增独立菜单“店铺账号管理”（`/shops`），集中维护店铺登录配置、固定Agent绑定和共享Profile；机器人页面只管理机器。店铺目录仍由上游接口提供，不新增本地店铺主数据。目录加载失败必须展示中文错误及重试入口，未配置与合法空列表分开展示；Nacos `shop_directory` 未配置时不会产生店铺选项。流程详情仍保留任务分配策略，其他API、数据库及执行身份契约不变。


## 店铺登录配置交互优化（2026-12-07）

店铺账号管理取消“选择店铺维护登录配置”自动弹窗。全部店铺列表支持名称/标识搜索、平台筛选，展示店铺名、平台、登录方式、配置状态、机器人，行操作为“配置登录/编辑登录配置”及已有绑定的迁移。配置弹窗显示店铺名称/平台：人工登录仅说明；账号密码只显示账号和密码，已有密码显示已设置并由“修改密码”展开；短信只显示手机号和可搜索通道（队列名/手机号/发送方，不手填ID）。通道来自现有队列及通道只读API，仅在短信方式下加载；失效的旧通道明确提示重新选择。读取配置失败可重试且禁止保存，加载/保存时禁止重复提交，保存成功toast并刷新摘要，错误中文toast。密码未修改时省略password字段并保留数据库密文；API不接受credentialRef。配置状态不能冒充登录验证。


## 登录方式精简与展示手机号（2026-12-07）

本补充替代上一版短信表单设计：移除短信验证码选项及通道选择。账号密码表单增加选填“手机号”，说明“仅供查看，绑定关系以第三方平台为准”；可回显、编辑、清空，空白保存为空字符串。历史SMS列表显示“历史配置（需调整）”，打开表单不自动转换，提示用户明确选择人工登录或账号密码后保存。

## 店铺配置状态筛选（2026-12-08）

店铺列表增加配置状态筛选（全部/已配置/未配置），默认按已配置优先排序，同状态内保持上游目录顺序；配置摘要仍在加载或失败时禁用状态筛选，不将未知误判为未配置。

店铺迁移的开始请求使用 `crypto.getRandomValues()` 生成 16 字节随机请求标识，并编码为十六进制。内网 HTTP 和 HTTPS 页面均可生成该标识。后端返回 `AGENT_NOT_FOUND` 时，弹窗提示目标机器不可用并要求重新选择。

## 机器人解绑、重绑和删除

在线或离线行提供暂停或恢复领取及解绑。已解绑行提供重新绑定与删除，显示机器人 ID 以区分同名机器。重绑弹窗给出该行的专用绑定码。解绑和删除需确认。

## 店铺任务领取异常隔离

执行详情沿用失败状态、错误码和平台日志展示领取前的店铺校验失败，开始时间可为空。

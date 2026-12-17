# 05. Tauri Windows Agent 详细设计

> 当前交付决策（2026-11-11）：桌面 Agent 全面采用 Tauri 2 + Rust 重构。桌面应用拥有 Agent 生命周期、中心 API 通信、任务调度、租约、执行监管、环境准备、浏览器发现、日志/结果 spool 和更新；React/TypeScript UI 仅通过受限 Tauri commands 操作 Rust 状态。Python 仅作为流程包声明的业务脚本运行时，不再承载 Agent 服务或管理核心。迁移以本分册和 [23-log-module-tasks.md](23-log-module-tasks.md) 新增的 Rust/Tauri 任务为准。

## 1. 定位

Tauri Agent 是 Windows 用户会话中的执行面。它构建为签名 EXE/MSI，不依赖系统 Python，也不使用 PyInstaller 打包业务流程。业务流程由 Agent 调用 `uv` 准备独立 venv 后启动。

Agent 的职责：登录/绑定、心跳、领取任务、执行准入、环境准备、浏览器能力、进程树管理、日志 spool、结果上报、更新。Agent 不参与 OTP 上报、等待、匹配或消费。

## 2. 技术栈与目录

- Tauri 2、Rust stable、React、TypeScript、Vite。
- `tauri-plugin-updater` 负责签名更新。
- `reqwest`/`tokio` 负责 HTTPS、轮询和后台任务；Rust 是 Agent 核心唯一事实源。
- Windows Job Object 管理 Python、driver、浏览器进程树。
- Named Pipe 或 loopback localhost 仅提供给本机流程 SDK 的日志/进度/附件通道。

```text
desktop-agent/
  src/                         # React UI
    pages/Login.tsx
    pages/AgentStatus.tsx
    pages/CurrentTasks.tsx
    pages/Settings.tsx
    components/TaskRow.tsx
  src-tauri/
    src/main.rs
    src/commands.rs             # DTO 校验后的受限 Tauri commands
    src/agent/                   # 生命周期、状态机和事件
    src/auth/
    src/api_client/
    src/supervisor/
    src/concurrency_gate/
    src/environment/
    src/browser/
    src/log_spool/
    src/ipc/
    src/updater/
  package.json
  vite.config.ts
  capabilities/default.json
  tauri.conf.json
```

当前 `apps/desktop-agent/*.py` 是迁移参考实现。Rust 覆盖对应职责并通过同一 API/进程契约验收后，旧 Python Agent 宿主、调度、HTTP 客户端、凭证、本机 API、spool 和环境管理模块从交付包移除；`apps/rpa-sdk` 与流程包 Python 代码保持不变。Agent EXE/MSI 不依赖系统 Python，受控下载/缓存 manifest 指定的 Python runtime 并启动流程子进程。

## 3. 运行结构

```mermaid
flowchart TB
    UI["React UI"] --> Commands["Tauri Commands"]
    Commands --> Core["Rust Agent Core"]
    Core --> Poller["Task Poller"]
    Core --> Gate["Concurrency Gate"]
    Core --> Env["Environment Manager"]
    Core --> Proc["Process Supervisor"]
    Core --> Spool["Log/Artifact Spool"]
    Core --> API["Server API Client"]
    Proc --> Python["venv python.exe"]
    Python --> SDK["rpa_sdk"]
    SDK --> API
    Core --> Browser["Chrome/Sincerely discovery"]
    Core --> COS["COS signed URL"]
```

React UI 不启动 shell，不读取 Token，不直接操作任务进程。所有命令由 Rust 校验当前用户、任务 ID 和状态后执行。中心 API token 由 Rust 使用 Windows DPAPI/Credential Manager 保存；UI 不获得凭据或任意文件/命令权限。

## 4. 首次绑定与登录交互

### 4.1 页面

1. 欢迎页：服务地址、环境名称、隐私说明。
2. 绑定页：输入一次性绑定码或扫描二维码。
3. 登录页：Web 账号或设备授权确认。
4. 能力检测页：系统、浏览器、交互会话、磁盘、uv、Python 下载源。
5. 完成页：Agent 名称、标签、自动启动开关。

检测失败必须展示修复动作，例如“未检测到 Chrome/Sincerely”“当前不是交互式用户会话”“磁盘剩余不足 5GB”。Agent 不因浏览器缺失而允许领取不匹配任务。

### 4.1.1 主窗口线框

```text
┌──────────────────────────────────────────────────────────────┐
│ RPA Agent     在线 · v1.2.0                     [_] [关闭]   │
├──────────────┬───────────────────────────────────────────────┤
│ 运行状态     │ 本机状态                                      │
│ 当前任务     │ Agent：广州审核机-03      领取：已启用         │
│ 等待队列     │ 会话：交互式               服务：连接正常      │
│ 环境缓存     │ Chrome 151 / Sincerely 151 磁盘：42 GB 可用    │
│ 设置         ├───────────────────────────────────────────────┤
│              │ 当前任务                                      │
│              │ 抖音处方审核 v1.3.0   RUNNING   42%  [取消]  │
│              │ 日志：登录完成，等待验证码                     │
└──────────────┴───────────────────────────────────────────────┘
```

窗口宽度低于 900px 时左侧导航折叠为图标栏；任务行高度固定，进度变化不移动取消按钮。关闭按钮默认隐藏到托盘，不直接退出。

### 4.1.2 当前任务详情

页签：`状态 | 本地日志 | 运行目录 | 诊断`。状态页显示流程、实际版本、任务 ID、执行模式、服务端状态、本地状态、环境、浏览器和运行时长。本地日志用于离线诊断，不显示 OTP、Token 或敏感输入。“打开运行目录”仅允许打开当前任务白名单目录。

### 4.2 托盘

托盘菜单：打开控制台、暂停领取、恢复领取、当前任务、日志目录、检查更新、退出 Agent。退出前若有任务，显示“隐藏到托盘”与“退出并取消任务”两个明确选项。

### 4.3 UI 命令与反馈

| 用户动作 | Rust command | 立即反馈 | 最终反馈 |
|---|---|---|---|
| 暂停领取 | `set_receive_enabled(false)` | 开关进入加载 | 心跳确认后显示已暂停 |
| 取消任务 | `request_cancel(execution_id)` | 状态变为正在取消 | Job 结束并收到服务端确认 |
| 清理缓存 | `clean_idle_cache(scope)` | 显示扫描结果 | Agent 空闲时清理本地流程包/环境缓存并返回释放空间；运行中拒绝清理 |
| 检查更新 | `check_update()` | 显示检查中 | 无新版/可下载/签名失败 |
| 打开目录 | `open_allowed_path(kind,id)` | 无 | 系统文件管理器打开白名单路径 |

Tauri command 错误统一返回 `code + message + trace_id`。重复点击按钮在 command 完成前禁用，不通过前端防抖代替 Rust 幂等检查。

## 5. 任务轮询和领取

- 在线时通过 WebSocket 接收唤醒，HTTPS `claim` 获取事实任务。
- 无 WebSocket 时每 2-5 秒长轮询，使用指数退避但设置最大 30 秒。
- 领取前上报当前运行集合、串行队列、并行队列、资源和浏览器能力。
- 领取成功立即持久化 `execution_id + lease_generation + lease_token_hash`。
- Agent 重启恢复任务时只恢复本地记录，不自动假设任务仍可运行；先向服务端查询 lease。

## 6. 本地串并行闸门

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> SERIAL_RUNNING: 队首为 SERIAL 且无运行任务
    IDLE --> PARALLEL_RUNNING: 队首为 PARALLEL 且有资源
    PARALLEL_RUNNING --> PARALLEL_RUNNING: 启动更多并行任务
    PARALLEL_RUNNING --> SERIAL_RUNNING: 串行任务成为队首且并行全部结束
    SERIAL_RUNNING --> IDLE: 串行任务结束
    PARALLEL_RUNNING --> IDLE: 最后并行任务结束
```

准入算法：

1. 按优先级和入队时间排序。
2. 队首为串行：只有运行集合为空才启动。
3. 队首为并行：若没有排在前面的串行任务，且 Agent 总资源和流程并行上限允许，则启动。
4. 一旦串行任务进入等待队首，后续并行任务不得越过它。
5. 状态更新和进程启动在同一 Rust mutex/actor 中完成，避免双启动。

## 7. 环境管理

### 目录

```text
%ProgramData%\RpaAgent\
  runtimes\python-3.12.4\
  artifacts\<sha256>\package.zip
  packages\<sha256>\
  envs\<sha256>\.venv\
  work\<execution-id>\input.json
  work\<execution-id>\output.json
  work\<execution-id>\logs.ndjson
  work\<execution-id>\artifacts\
  spool\
```

### 准备流程

1. 检查版本支持、磁盘和下载授权。
2. 从腾讯云 COS 短期 URL 下载，校验 SHA-256。
3. 使用临时目录安全解压，拒绝绝对路径和 `..`。
4. 安装或复用 manifest 指定 Python runtime。
5. `uv venv --python <manifest.runtime.python> <env>`，再 `uv pip sync --allow-empty-requirements --python <env-python> requirements.lock`；真实流程包必须包含 lock 文件。
6. 运行 smoke test，写入 `environment.ready`。
7. 原子移动环境目录，多个任务通过文件锁避免重复安装。

环境缓存 key 必须同时包含制品 SHA-256、Python 版本、平台架构和 uv 版本。

## 8. 进程监管

- 创建 Windows Job Object，所有 Python、driver、Chrome/Sincerely 子进程加入同一 Job。
- 标准输出和错误输出以 UTF-8 读取，写入本地 NDJSON spool。
- 设置工作目录、环境变量、超时、最大输出和临时文件位置。
- 任务完成先读取结果文件并校验 JSON Schema，再上传结果。
- 优雅取消：发送停止信号/本机取消文件，等待 `gracefulShutdownSeconds`，再结束 Job。
- 自动启动开启时由当前用户 Run 项启动 Agent watchdog。Watchdog 在登录后启动桌面进程，并在异常退出后重启；正常退出后 watchdog 结束。旧 Job 由 Windows 回收，服务端由 lease worker 判定结果。

## 9. SDK 本机通道

SDK 到 Agent 只提供：`log.append`、`progress.update`、`artifact.prepare_upload`、`execution.cancelled?`。通道消息必须带 execution ID 和随机 nonce。

不提供 OTP 方法，不转发服务端 OTP 请求，不返回验证码字段。脚本 SDK 的 OTP 流程直接 HTTPS 访问服务端。

## 10. 断网与恢复

| 状态 | 行为 |
|---|---|
| 下载中断 | 保留临时文件，恢复后重新下载并校验，不使用半包 |
| 执行中断网 | 继续执行；日志、结果和附件写本地 spool |
| lease 无法续租 | 进入 `LEASE_AT_RISK`；根据流程策略继续到安全点或停止 |
| 恢复联网 | 按 seq、事件和结果幂等补报 |
| Agent 重启 | 查询服务端执行状态，禁止同一执行重复启动 |

验证码请求由 `rpa_sdk` 自己处理网络重试；Agent 断网策略不能吞掉或伪造 OTP 结果。

## 11. 更新与卸载

- Tauri updater 包含版本、平台、签名和发布通道。
- 有运行任务时只下载，不安装；空闲后提示安装。
- 更新失败自动回滚上一版本，保留本地诊断日志。
- 卸载默认保留任务日志和用户配置，提供清理缓存选项。

桌面安装包发布：Tauri 生成的 NSIS EXE/MSI 由 `apps/desktop-agent/scripts/publish-cos.py` 上传到与流程 ZIP 共用的 COS `artifact_prefix` 下：`desktop-agent/<version>/<sha256>/<filename>`。最新版本清单写到 `desktop-agent/latest.json`，API 只公开版本和格式元数据，下载经 API 读取私有 COS 对象；Web 客户端安装包页提供 NSIS/MSI 下载入口。Android OTP APK 使用相同发布模式，写入 `android-otp/<version>/<sha256>/<filename>` 并由 `apps/android-otp/scripts/publish-cos.py` 更新 `android-otp/latest.json`。上传凭证从发布机环境配置读取，不提交到仓库。

## 12. 安全

- Tauri capability 白名单只允许必要 command。
- 禁止 `shell:allow-execute` 任意命令；uv、浏览器和 Python 路径由 Rust 白名单解析。
- Token 使用 Windows Credential Manager/DPAPI 保存，日志不打印。
- Agent 默认接受 HTTP 和 HTTPS 中心地址。HTTP 下绑定码、设备 Token 及后续 Agent 通信均以明文传输；生产部署建议使用 HTTPS，Agent 不绕过 HTTPS 证书校验。
- 下载的包、更新包和 driver 均校验哈希/签名。
- UI 展示的服务错误只含 trace ID，不暴露本地路径和凭据。

## 13. Agent 验收

- 同 Agent 串行流程不并发；串行等待期间后续并行任务不插队。
- 独立流程版本首次安装、缓存复用、安装失败清理均正确。
- 取消能结束整个浏览器进程树。
- 断网恢复后日志 seq 连续，结果只提交一次。
- UI 关闭不影响后台任务；退出前明确处理任务。
- Agent 无 OTP 权限，脚本 `rpa_sdk` 可独立完成 OTP 流程。



## Agent 在线状态与租约恢复（2026-11-04）

Agent 默认每 5 秒在 run_cycle 起始处向中心发送心跳。`agent_device.status` 是最后一次上报状态，不代表实时在线；有效在线以 `last_seen_at` 距服务端 UTC 当前时间不超过 30 秒计算。Agent 列表 API 返回过期 ONLINE 为 OFFLINE，领取接口也必须拒绝过期心跳，避免孤儿 Agent 接新任务。Web Agent 页面每 5 秒刷新机器列表。

Tauri Agent 是当前登录 Windows 用户交互会话中的桌面进程，以支持可见浏览器自动化；不是 Session 0 服务。开启“登录时自动启动”后，当前用户 Run 项启动 watchdog，由 watchdog 在崩溃后重启桌面进程；正常退出时 watchdog 结束。用户登出或关机时进程停止。

Agent claim 成功即进入 `RUNNING`；已领取租约过期转 `FAILED/AGENT_LEASE_EXPIRED`，不重新排队、不自动重领。只有未领取的 `QUEUED` 执行可以再次 claim。claim 和回收写 `PLATFORM` 日志。

Windows 关闭进程后的自动恢复由当前用户 Run 项和 Agent watchdog 实现；服务端租约仍负责检测失联执行，Agent 重启后不得自行重放已 claim 的任务。


## 店铺固定路由与共享Profile实施（2026-12-03）

新增能力按[实施契约](26-shop-profile-implementation.md)及[开发测试任务](../plans/2026-12-03-shop-profile-development-test-tasks.md)逐项交付。originType来自上游店铺目录；Web配置策略，同店跨流程/同机独立RPA共用受管理Profile。GET /api/v1/shops及SHOP_DIRECTORY_NOT_CONFIGURED、SHOP_DIRECTORY_UNAVAILABLE见实施契约。绑定/Profile/账号配置、迁移和浏览器接入仍按测试状态实施，旧流程/计划不自动改写。


## 桌面设备配置与重新绑定（2026-12-03）

设置页的设备信息提供“修改配置 / 重新绑定”，预填当前中心地址与 Agent 名称，提交一次性绑定码。专用重绑码恢复原设备 ID，普通绑定码创建新设备 ID。设备 ID 由中心生成并在成功后自动更新，不作为手工输入字段。Web 解绑设备后，心跳返回 AGENT_TOKEN_INVALID，桌面标记 REVOKED 并提示重新绑定，仍保留旧配置供预填。

中心根据绑定码确定目标记录。专用码可在本地配置丢失后使用，成功后应用中心返回的设备名称和 ID，收到新心跳前为离线，默认暂停领取。仅空闲时允许绑定，CLAIMING、准备和运行阶段拒绝；绑定中阻止领取。绑定失败保留旧凭据与配置，成功后将新凭据写入 Windows Credential Manager，再更新本地状态。应用只启动一个心跳轮询循环，每次读取当前凭据；旧请求返回时核对凭据快照，忽略旧身份响应。


### 应用图标（2026-12-04）

桌面应用统一使用计算机自动化图标：蓝色圆角底、显示器和青绿色齿轮，圆角外透明。规范素材保存到 apps/desktop-agent/assets/branding/，EXE/安装包、窗口、托盘使用其 ICO，桌面左上角使用其 PNG。generate-icon.ps1 同步规范素材，不再绘制深色方形背景；ICO 保留多尺寸及透明通道。

NSIS 安装器和卸载器显式指定相同 ICO，避免使用 NSIS 默认安装器图标。


### 设备信息布局对齐（2026-12-04）

设置页设备信息卡片与启动、缓存、诊断卡片使用一致的内容区宽度和内边距，展示与编辑状态均不单独限制卡片最大宽度。设备 ID、名称和服务地址共用同一详情网格及行间距；配置输入框撑满卡片可用宽度，保留统一标签与字段间距。


### 设置入口图标（2026-12-04）

桌面右上角设置入口使用 Lucide Settings 齿轮图标；进入设置后仍使用返回箭头，按钮尺寸、提示和导航行为保持现有约定。


### 桌面产品名称（2026-12-04）

桌面产品展示名称统一为“健客机器人”，应用左上角、窗口标题、托盘打开菜单、安装产品名称及快捷方式采用该名称。保留现有应用标识、凭据存储和运行数据目录，升级继承原绑定。右上角设置入口使用齿轮图标。


### 设置状态刷新稳定性（2026-12-04）

后台空队列检查会在 IDLE/CLAIMING 之间短暂切换，设置页不为 CLAIMING 插入任务提示区域；配置输入框保持可编辑，确认绑定仍由领取/执行状态保护。实际运行或准备任务时展示持续的忙碌提示并禁用输入，后台刷新保留未保存值。

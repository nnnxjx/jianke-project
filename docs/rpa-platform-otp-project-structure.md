# RPA 平台开发项目结构（OTP 模块基线）

## 1. 结论

需要 Web 和 API。

即使当前只开发 Android 短信验证码模块，也不能只做 Android App：

| 组件 | 是否需要 | 原因 |
|---|---:|---|
| API 服务端 | 必须 | 设备绑定、队列授权、短信上报、Session 锁、验证码消费和审计都在服务端完成 |
| Web 管理端 | 必须 | 管理员需要创建队列、绑定 Android 设备、配置手机号和关键字规则、查看状态和审计 |
| Android 客户端 | 必须 | 读取短信、解析验证码、离线缓存并可靠上报 |
| `rpa_sdk` | 必须 | Python 流程直接等待和消费验证码，不经过 Windows Agent |
| Windows Agent | OTP-only 阶段可选 | OTP 流程不依赖 Agent；完整 RPA 平台需要它调度脚本、准备 venv 和回传日志 |
| Python venv 管理器 | 完整平台必须 | 每个流程版本使用独立 Python 运行环境，不能共用平台根环境 |

OTP-only 的最小闭环是：

```text
Web -> API -> MySQL/Redis
Android -> API -> MySQL
Python 流程 -> rpa_sdk -> API
```

完整平台再增加：

```text
Web -> API -> 任务计划 -> Windows Agent -> 独立 Python venv -> Python 流程
```

## 2. 推荐仓库结构

建议单仓库启动，便于统一 OpenAPI、错误码、数据库迁移和联调。稳定后可以按团队拆成独立仓库，但目录边界不要改变。

```text
rpa-platform/
├─ apps/
│  ├─ api/                              # FastAPI 服务端
│  │  ├─ app/
│  │  │  ├─ main.py                    # 应用入口
│  │  │  ├─ config.py                  # 环境变量和配置
│  │  │  ├─ dependencies.py            # 鉴权、租户、数据库依赖
│  │  │  ├─ modules/
│  │  │  │  ├─ auth/                   # Web、Android、流程执行 Token
│  │  │  │  ├─ tenants/                # 租户和用户
│  │  │  │  ├─ otp_devices/            # Android 设备绑定和撤销
│  │  │  │  ├─ otp_queues/              # 队列授权和队列管理
│  │  │  │  ├─ otp_channels/            # 手机号、发送方、关键字、codeRegex
│  │  │  │  ├─ otp_messages/            # 消息幂等、TTL、状态和消费
│  │  │  │  ├─ otp_sessions/            # 单 channel_id 活动 Session 锁；本期改造增加手机号级占用
│  │  │  │  ├─ audit/                  # 设备、规则、消费和撤销审计
│  │  │  │  └─ health/                 # 健康检查和运行指标
│  │  │  ├─ db/
│  │  │  │  ├─ models/                 # SQLAlchemy 模型
│  │  │  │  ├─ repositories/           # 数据访问
│  │  │  │  └─ migrations/             # Alembic 迁移
│  │  │  ├─ services/
│  │  │  │  ├─ otp_matcher.py          # 发送方/关键字/codeRegex 匹配
│  │  │  │  ├─ otp_session_service.py  # Session 创建、续租、关闭
│  │  │  │  ├─ otp_consume_service.py  # 行锁和一次性消费
│  │  │  │  └─ audit_service.py
│  │  │  ├─ workers/
│  │  │  │  ├─ otp_expiry_worker.py    # 过期消息和 Session 扫描
│  │  │  │  └─ audit_archive_worker.py
│  │  │  └─ api/v1/                    # REST 路由
│  │  ├─ tests/
│  │  │  ├─ unit/
│  │  │  ├─ integration/
│  │  │  └─ contract/
│  │  └─ pyproject.toml
│  │
│  ├─ web/                              # React + TypeScript 管理端
│  │  ├─ src/
│  │  │  ├─ app/                       # 路由、权限、QueryClient
│  │  │  ├─ pages/
│  │  │  │  ├─ dashboard/              # 设备在线、待上报、通道状态
│  │  │  │  ├─ otp-devices/            # Android 设备绑定、撤销、详情
│  │  │  │  ├─ otp-queues/             # 队列创建、授权、禁用
│  │  │  │  ├─ otp-channels/           # 手机号和短信匹配规则
│  │  │  │  └─ audit/                  # 脱敏审计和消息状态
│  │  │  ├─ features/
│  │  │  │  ├─ otp-binding/
│  │  │  │  ├─ channel-rule-editor/
│  │  │  │  └─ otp-monitor/
│  │  │  ├─ api/                       # OpenAPI 生成客户端
│  │  │  ├─ components/                # 表格、状态标签、规则测试框
│  │  │  └─ styles/
│  │  ├─ tests/
│  │  └─ package.json
│  │
│  ├─ android-otp/                      # Kotlin + Jetpack Compose
│  │  ├─ app/src/main/res/drawable-nodpi/app_logo.png # 健客短信接收器应用图标
│  │  ├─ app/src/main/java/com/company/rpa/otp/
│  │  │  ├─ auth/                      # 绑定码、Token、撤销
│  │  │  ├─ capture/                   # SMS Receiver、通知监听适配器
│  │  │  ├─ parser/                    # sender、keywords、codeRegex
│  │  │  ├─ queue/                     # 当前队列和 channel 配置
│  │  │  ├─ outbox/                    # Room 加密消息表
│  │  │  ├─ sync/                      # WorkManager、退避和幂等上报
│  │  │  ├─ permissions/               # 短信、通知、后台、电池权限
│  │  │  ├─ ui/                        # 首页、绑定、通道、权限、事件
│  │  │  └─ security/                  # Keystore 和本地加密
│  │  ├─ app/src/test/
│  │  └─ build.gradle.kts
│  │
│  ├─ desktop-agent/                    # 完整平台需要，Tauri 2 + Rust + React
│  │  ├─ src-tauri/src/
│  │  │  ├─ auth.rs                    # 登录、Token、设备绑定
│  │  │  ├─ api_client.rs              # 心跳、claim、lease、日志上报
│  │  │  ├─ scheduler.rs               # 本机串行/并行闸门
│  │  │  ├─ process_runner.rs          # 启动和监管 Python 子进程
│  │  │  ├─ env_manager.rs             # Python、venv、依赖锁和缓存
│  │  │  ├─ artifact_manager.rs        # COS 制品下载、SHA-256 校验
│  │  │  ├─ browser_manager.rs         # Chrome/Edge 检测和配置
│  │  │  ├─ log_spool.rs               # 断网日志缓存和顺序补报
│  │  │  └─ tray.rs                    # 托盘菜单和状态
│  │  ├─ src/                          # React 登录、任务、日志、设置页面
│  │  └─ tests/
│  │
│  └─ rpa-sdk/                          # Python 包，流程运行时唯一入口
│     ├─ src/rpa_sdk/
│     │  ├─ context.py                 # execution_id、inputs、完成/失败
│     │  ├─ otp.py                     # open_session、wait_code、consume
│     │  ├─ logging.py                 # 结构化日志和脱敏
│     │  ├─ progress.py                # 进度上报
│     │  ├─ artifact.py                # 截图和附件上传
│     │  └─ transport.py               # API 客户端、重试、Token
│     └─ tests/
│
├─ packages/
│  ├─ contracts/                        # OpenAPI、JSON Schema、错误码
│  ├─ generated-clients/                # TypeScript/Kotlin/Python 客户端
│  ├─ process-template/                 # 流程包模板和校验 CLI
│  └─ rpa-modules/                      # 跨流程复用的 Python 模块包
│
├─ tools/
│  ├─ process-cli/                      # 流程打包、manifest 校验、上传
│  ├─ venv-builder/                     # Agent 使用的环境构建测试工具
│  └─ local-stack/                      # 本地 MySQL、Redis、MinIO/COS mock
│
├─ deploy/
│  ├─ docker/                           # API、Worker、Web 镜像
│  ├─ migrations/                       # 部署迁移入口
│  ├─ monitoring/                       # 指标、日志和告警
│  └─ environments/                     # dev、test、prod 配置模板
│
├─ docs/
│  ├─ rpa-platform-otp-project-structure.md
│  ├─ api/
│  ├─ runbooks/
│  └─ decisions/
└─ .github/workflows/                   # 分端构建、契约测试和发布
```

业务流程源码单独放在仓库根目录的 `processes/`，不放进 `apps/`：

```text
processes/
├─ tmall-prescription/                  # 当前 py-rpa 中的 tmall_prescription
│  ├─ src/
│  │  ├─ main.py
│  │  ├─ modules/                       # 天猫处方流程专属模块
│  │  └─ workflows/
│  ├─ schemas/input.json
│  ├─ tests/
│  ├─ rpa.yaml
│  └─ requirements.in
├─ pdd-admin-login/
│  ├─ src/
│  │  ├─ main.py
│  │  ├─ modules/                       # 当前流程专属模块
│  │  └─ workflows/                     # 流程步骤和页面对象
│  ├─ schemas/input.json
│  ├─ tests/
│  ├─ rpa.yaml
│  └─ requirements.in
├─ douyin-prescription/
│  ├─ src/main.py
│  ├─ src/modules/
│  ├─ schemas/
│  ├─ tests/
│  └─ rpa.yaml
└─ README.md
```

迁移关系示例：

```text
当前仓库：src/tmall_prescription/
平台源码：processes/tmall-prescription/
流程编码：tmall-prescription
```

目录名可以使用短横线，Python 包名和模块文件仍按 Python 命名规则使用下划线。迁移时保留原有业务代码，先通过适配层接入 `rpa_sdk`，再逐步拆分页面对象和业务模块。

## 3. OTP-only 开发范围

第一阶段可以不开发 `desktop-agent`，但以下四个项目必须同时进入联调：

```text
apps/api
apps/web
apps/android-otp
apps/rpa-sdk
```

### 3.1 API 最小模块

```text
auth
otp_devices
otp_queues
otp_channels
otp_messages
otp_sessions
audit
```

API 使用 MySQL 8.0 保存消息、Session 和消费状态；Redis 只用于短通道锁、等待通知和过期扫描。MySQL 使用 `otp_active_session.channel_id` 主键保证同一通道只有一个活动 Session。OTP 模块不引入 RabbitMQ。

### 3.2 Web 最小页面

```text
/login
/otp/dashboard
/otp/devices
/otp/queues
/otp/channels
/otp/audit
```

通道配置必须填写手机号。`channel_id` 由服务端生成，页面只显示掩码手机号和内部编号，不允许用户手填 Redis key 或 Session ID。

### 3.3 Android 最小页面

```text
首次绑定 -> 服务地址/绑定码 -> 选择队列 -> 填手机号和匹配规则 -> 权限检测 -> 首页
```

Android 只有队列写入权限，不读取验证码消费结果。短信解析字段为：

```text
phoneNumber
queueId
senderPattern
keywordPatterns
codeRegex
ttlSeconds
matchMode=CHANNEL_SERIAL
```

### 3.4 rpa_sdk 最小接口

```python
from rpa_sdk import otp

session = otp.open_session(
    channel=context.inputs["otpChannel"],
    timeout_seconds=120,
)
page.click_send_code()
code = session.wait_code()
```

`open_session()` 必须先于点击发送验证码。一个 `channel_id` 同时只有一个活动 Session；后启动的流程等待或返回 `CHANNEL_BUSY`。验证码由脚本直接通过 HTTPS 访问 API 获取，Windows Agent 不参与这条链路。

## 4. 完整平台的虚拟环境管理

虚拟环境管理属于 `desktop-agent`，不是 API 或 Web 的运行时职责。API 只保存流程版本的 Python 版本、依赖锁、制品哈希和环境状态。

### 4.1 流程包

```text
process-package.zip
├─ rpa.yaml
├─ requirements.lock
├─ src/
│  ├─ main.py                           # manifest.entrypoint
│  ├─ modules/                          # 只供当前流程使用的模块
│  └─ workflows/                        # 流程步骤或页面对象
├─ schemas/input.json
└─ tests/smoke_test.py
```

### 4.2 模块放置规则

| 模块类型 | 放置位置 | 发布方式 | 示例 |
|---|---|---|---|
| 当前流程专属模块 | `processes/{process}/src/modules/` | 随流程版本 ZIP 一起发布 | 登录页面、订单解析、平台专属 API 适配 |
| 多个流程共用的业务模块 | `packages/rpa-modules/{package}/` | 独立 wheel，版本写入 `requirements.lock` | 日期处理、文件导入、通用页面组件 |
| RPA 运行时能力 | `apps/rpa-sdk/src/rpa_sdk/` | `rpa_sdk` wheel，由平台统一提供 | OTP、日志、进度、附件、执行上下文 |
| Windows 执行能力 | `apps/desktop-agent/src-tauri/src/` | Tauri Agent 安装包 | venv、浏览器、进程、任务租约 |
| 服务端业务模块 | `apps/api/app/modules/` | API 服务部署 | OTP 队列、通道、Session、审计 |
| Web 页面模块 | `apps/web/src/features/` | Web 静态资源部署 | 通道规则编辑、设备管理、审计 |
| Android 功能模块 | `apps/android-otp/app/src/main/java/.../` | APK 发布 | 短信采集、解析、outbox、同步 |

流程代码禁止复制 `rpa_sdk`、API 或 Agent 的内部源码。跨流程模块必须先进入 `packages/rpa-modules`，有独立版本、测试和变更记录，再由流程通过 lock 文件引用。

### 4.3 发布和运行位置

```text
开发机：processes/{process}/
  -> process-cli 校验和打包
  -> API 获取上传授权
  -> 腾讯 COS artifacts/{tenant}/{process}/{version}/{sha256}.zip
  -> 任务计划绑定明确版本
  -> Agent 下载到 %ProgramData%\RPA\processes\{process_id}\{version_id}\package
  -> 在该版本专属 venv 中启动 src/main.py
```

Git 保存流程源码和发布配置，COS 保存不可变流程制品，Agent 本地只保存执行缓存和运行数据。修改流程模块必须生成新版本，不能覆盖已发布 ZIP。

### 4.4 Agent 本地目录

```text
%ProgramData%\RPA\
├─ runtimes\python\3.12.4\             # Python 运行时缓存
├─ processes\{process_id}\{version_id}\
│  ├─ package\                          # 校验后的流程制品
│  ├─ venv\                              # 该流程版本专属 venv
│  ├─ state\                            # 安装状态和最后错误
│  └─ cache\                            # pip wheel 缓存
├─ executions\{execution_id}\
│  ├─ input.json
│  ├─ output.json
│  ├─ logs.ndjson
│  └─ artifacts\
└─ spool\                               # 断网日志和结果补报
```

### 4.5 环境准备流程

```text
领取执行
  -> 下载流程包
  -> 校验 SHA-256 和签名
  -> 检查 Python 运行时
  -> 创建/复用 process_id + version_id 专属 venv
  -> 按 requirements.lock 安装依赖
  -> 执行 smoke_test
  -> 写入环境状态
  -> 启动 src/main.py
```

每个流程版本都拥有自己的 venv。比如 `tmall-prescription` 的 venv 只能运行 `tmall-prescription` 对应版本，不能运行 `pdd-admin-login` 或其他流程。相同流程版本在同一个 Agent 上可以复用已经校验通过的 venv；发布新版本时默认创建新的版本目录，只有依赖锁和制品哈希完全一致时才允许复用环境。依赖安装失败时，执行状态为 `ENVIRONMENT_FAILED`，不启动脚本。

## 5. 关键依赖关系

```mermaid
flowchart LR
    Web[React Web] --> API[FastAPI API]
    Android[Android OTP] --> API
    SDK[rpa_sdk] --> API
    Agent[Tauri Agent] --> API
    API --> DB[(MySQL 8.0)]
    API --> Redis[(Redis)]
    API --> COS[(Tencent COS)]
    Agent --> Venv[Process-version Python venv]
    Venv --> Script[Python RPA script]
    Script --> SDK
```

## 6. 开发顺序

| 阶段 | 代码范围 | 可验收结果 |
|---|---|---|
| M1 | `contracts`、API 鉴权、MySQL、Redis | Web/Android 完成绑定和授权 |
| M2 | OTP API、Web 队列/通道页 | 能配置手机号、关键字和验证码规则 |
| M3 | Android 采集、Room outbox、WorkManager | 断网不丢消息，恢复后幂等上报 |
| M4 | `rpa_sdk` Session/等待/消费 | 脚本先锁通道，再拿到一次性验证码 |
| M5 | OTP 联调和安全验收 | 当前：同一通道多开不串码，第二个执行得到 `CHANNEL_BUSY`；本期改造后（本期已实施，MySQL live 已验证、真机待验证）：同手机号不同 channel 竞争返回 `PHONE_BUSY`，不同手机号并行 |
| M6 | Tauri Agent、COS、venv-builder | 完整平台可领取任务并在独立 venv 执行 |

## 7. 本轮确认项

1. 是否采用上述 monorepo 结构。
2. OTP-only 阶段是否按 `api + web + android-otp + rpa-sdk` 四个项目启动。
3. 完整平台是否由 Tauri Agent 负责 Python 版本缓存、venv 创建和依赖安装。
4. 是否确认 API 保存 OTP 事实状态，Redis 只做锁和通知。
5. 是否确认同一 `channel_id` 固定 `CHANNEL_SERIAL`，不再设计关联字段并发匹配。

## 8. 单手机号多队列改造（本期目标，2026-11-23）

已评审通过、本期已实施（MySQL live 已验证、真机待验证），D01–D09 全部采纳评审稿推荐方案。本期不是把 `queueId` 改成数组，而是增加 App 多规则管理、服务端手机号级互斥和完整 channel 生命周期。

- 目标关系：一个手机号多个 channel，一个 channel 仍单 queue 单套规则；同一规范化手机号在当前平台范围内最多一个活动 Session，不同手机号并行。
- 实施顺序（详见 [06-android-otp-design.md](rpa-platform/06-android-otp-design.md) 第 11 节及各分册改造章节）：先更新正式设计及 API 契约 → 数据库迁移、手机号互斥、Session 超时与 channel 生命周期 → SDK 先申请 Session 再发送 → App 多 profile、配置迁移、唯一命中与错误展示 → 本期 Web 展示与跨端联调 → 升级服务端并处理旧活动 Session 后再开放 App 多 channel 配置。
- 升级约束：多 channel 数据存在后不能直接回退到仅 channel 互斥的旧服务并继续接收新 Session；需验证升级与回退流程并保留旧单 channel 可用性。
- 本期不含：设备—队列授权体系、加密 outbox + WorkManager、Redis 手机号短锁（可选优化，不作唯一正确性保证）、同一短信投递多个队列、codeRegex 参与路由。

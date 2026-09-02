# OTP 平台开发任务清单

执行规则：每个任务先补测试，再实现代码；当前任务测试全部通过后才进入下一个任务。

| Task | 内容 | 状态 | 验收命令 |
|---|---|---|---|
| TASK-001 | OTP 领域模型：手机号、发送方/关键字/codeRegex、`CHANNEL_SERIAL`、单活动 Session | 已完成 | `python -m pytest apps/api/tests/unit/test_otp_domain.py -q -p no:asyncio` |
| TASK-002 | FastAPI OTP API：通道、Session、Android 消息幂等上报、一次性消费 | 已完成 | `python -m pytest apps/api/tests/integration/test_otp_api.py -q -p no:asyncio` |
| TASK-003 | React Web：手机号、发送方、关键字、验证码正则、固定串行模式 | 已完成 | `npm test -- --run`；`npm run build` |
| TASK-004 | Android 核心：规则校验、短信解析、outbox 幂等键 | 已完成 | `javac ... && java com.company.rpa.otp.OtpCoreTest` |
| TASK-005 | `rpa_sdk`：`open_session()`、`wait_code()`、稳定异常 | 已完成 | `python -m pytest apps/rpa-sdk/tests/test_otp.py -q -p no:asyncio` |
| TASK-006 | Agent 环境管理参考实现：流程版本隔离 venv、lock/hash 复用 | 已完成 | `python -m pytest apps/desktop-agent/tests/test_env_manager.py -q -p no:asyncio` |
| TASK-007 | API + Android 上报 + `rpa_sdk` 跨端 OTP 闭环 | 已完成 | `python -m pytest apps/api/tests/integration/test_otp_end_to_end.py -q -p no:asyncio` |
| TASK-016 | 队列配置、失效时间、消息详情分页 API 与 Web 页面 | 已完成 | `PYTHONPATH=. pytest apps/api/tests/integration/test_queue_api.py -q`; `bun run --cwd apps/web test`; `bun run --cwd apps/web build` |

## 已实现目录

```text
apps/
├─ api/                       # FastAPI OTP API 和领域规则
├─ web/                       # Bun + TypeScript + Vite + Ant Design 队列管理页面
├─ android-otp/core/          # Android 可复用的纯 JVM 核心
├─ rpa-sdk/                   # Python OTP SDK
└─ desktop-agent/env_manager/ # Tauri Agent 的环境管理行为基线
```

## 下一阶段

当前已增加 MySQL Repository、MySQL 环境变量配置和 OTP 建表迁移。MySQL 是状态事实源；`otp_active_session.channel_id` 主键负责最终并发约束。下一步接入 Redis 通道短锁和等待通知；接口和测试契约保持不变。Android 核心接入正式 Compose、Receiver、Room 和 WorkManager，Agent 参考实现迁移到 Tauri Rust。

| TASK-008 | MySQL Repository、消息幂等键、活动 Session 锁表、消费事务 | 已完成 | `python -m pytest apps/api/tests/integration/test_otp_repository.py -q -p no:asyncio` |
| TASK-009 | Redis 通道短锁、释放令牌和故障安全 | 已完成 | `python -m pytest apps/api/tests/unit/test_redis_lock.py -q -p no:asyncio` |
| TASK-010 | API 注入 SQL Repository，保持 REST 契约不变 | 已完成 | `python -m pytest apps/api/tests/integration/test_otp_api_repository_backend.py -q -p no:asyncio` |
| TASK-011 | MySQL 开发库迁移、真实闭环和第二阶段回归 | 已完成 | `RPA_RUN_MYSQL_LIVE=1 python -m pytest apps/api/tests/integration/test_mysql_live.py -q -p no:asyncio` |
| TASK-012 | Android Gradle 工程、本地 SDK 和 Debug APK 构建 | 已完成 | `gradle.bat --no-daemon test assembleDebug` |
| TASK-013 | Android SMS Receiver、规则匹配和设备 Token 幂等上报 | 已完成 | `javac -encoding UTF-8 ... && java com.company.rpa.otp.OtpCoreTest`；`gradle.bat app:assembleDebug` |
| TASK-014 | Android AK/SK 设备绑定、服务端队列选择和通道规则页面 | 已完成 | `python -m pytest apps/api/tests/integration/test_access_key_api.py -q -p no:asyncio`；`gradle.bat app:assembleDebug` |
| TASK-015 | Android Release 签名和真机验证 | 待开始 | Release 构建及真机测试 |
| TASK-017 | Android 加密持久化 outbox 与 WorkManager 断网重试 | 待开始 | 断网接收短信，恢复网络后自动且仅上报一次 |
| TASK-018 | 通用 API 直连 AK/SK 的生成、列表、编辑、停启用和 SK 轮换 | 已完成 | `bun run --cwd apps/web test`；`bun run --cwd apps/web build` |

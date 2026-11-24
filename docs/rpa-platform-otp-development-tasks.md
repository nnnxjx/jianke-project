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

## 单手机号多队列改造（本期目标，2026-11-23）

设计评审稿已确认，D01–D09 全部采纳推荐方案。以下任务按仓库“先补测试、再实现、全部通过才进入下一个”的规则执行；详细契约见 [06-android-otp-design.md](rpa-platform/06-android-otp-design.md) 第 11 节及各分册改造章节。

| Task | 内容 | 状态 | 验收要点 |
|---|---|---|---|
| TASK-019 | 设计正式化：术语/契约、总体架构、Android、数据库、API、Web、SDK、任务清单同步 | 已完成（文档） | 各分册改造章节齐全，本期/现有/扩展边界清晰 |
| TASK-020 | 数据库迁移：手机号占用表、Session `expires_at`/`request_id`、当前建库脚本与 ER 图同步 | 已完成 | 迁移 `012_otp_phone_session.sql`、`013_otp_session_request_id.sql` 已新增且接入 `scripts/migrate.py`（ALTER/唯一键幂等）；schema/建库脚本/ER 图/字段说明同步；`test_phone_session_migration.py` 6 项单元测试通过；已在 dev MariaDB 10.2 应用 012 增量 DDL 并通过 live 唯一约束测试 |
| TASK-021 | 服务端手机号级互斥：原子占用、精确释放、到期回收、channel 生命周期、错误码 | 已完成 | 手机号锁/解锁/精确释放已实现；同 channel 与同手机号过期占用在申请事务内回收（崩溃后 channel 不再永久 `CHANNEL_BUSY`）；`PHONE_BUSY`/`CHANNEL_BUSY` 区分；`requestId` 请求级幂等；设备 channel 校验队列存在、退役 channel 拒绝上报/更新；上报重复键内容不一致返回 `IDEMPOTENCY_CONFLICT`；channel 列表/详情/部分更新/幂等退役接口；MySQL live 验证通过：唯一约束、端到端闭环、4 线程同手机号并发仅 1 个成功其余 409/PHONE_BUSY（连跑 3 次稳定） |
| TASK-022 | SDK：识别 `PHONE_BUSY`、先申请 Session 再发送、超时与主动关闭 | 已完成 | `OtpPhoneBusy`/`OtpSessionExpired` 稳定异常并从包根导出；`open_session()` 支持 `execution_id` 与可选 `request_id`，默认读取 `RPA_EXECUTION_ID`；到期停止轮询不重复关闭，兼容 `OtpChannelBusy`；SDK 16 项测试通过（含导出与幂等参数），端到端测试通过 |
| TASK-023 | Android：多 profile 配置与迁移、唯一命中路由、规则级状态、API 客户端 | 已完成 | core 纯路由+`OtpProfile`/`ProfileMutations` 已落地；`SmsReceiver` 按卡槽唯一命中（兼容 AOSP `subscription` 与厂商 `android.telephony.extra.SUBSCRIPTION_INDEX`）、多命中冲突记录并在首页持久展示；保存走 update/upsert 不新建 channel，PATCH 仅提交已编辑字段（不清空 codeRegex/TTL）；编辑规则同步卡槽；损坏配置在规则列表明确提示；删除失败提示服务端错误；profile 保存 `serverUrl`/`deviceId`，重新绑定或切换服务地址后旧归属规则停止路由并提示“需重新绑定”，可一键同步到当前设备重建 channel；core JVM 测试 13 项通过（含迁移幂等、upsert、归属校验），app+core javac 编译通过；双卡真机验证已通过（2026-11-24：卡槽隔离、同卡不同关键字分流、多命中冲突、编辑、停启、删除退役、归属同步） |
| TASK-024 | Web 本期展示与中文错误映射；跨端联调、并发与真机验证 | 已完成 | 统一中文错误码映射模块已建并覆盖 PHONE_BUSY/CHANNEL_RETIRED/OTP_SESSION_EXPIRED 等；队列详情展示关联通道与消息 channelId；Web TS 类型检查与 vite build 通过、error-messages/channel-page 测试通过；MySQL live 并发验证已通过（见 TASK-021）；双卡真机验证已通过（见 TASK-023） |

> 本期验证（2026-11-23）：OTP 单元/集成/SDK 相关 61 项通过；`apps/api/tests/unit`、`apps/api/tests/integration` 与 `apps/rpa-sdk/tests` 合计 153 项通过（`test_local_runtime` 因本机缺 DrissionPage 未通过，与本期无关）；`apps/api/tests/rpa_mvp` 68 passed / 1 skipped；Android core JVM 13 项通过；`gradlew test assembleDebug` 构建成功（修复 `app/build.gradle` 中 `sourceSets` 未位于 `android {}` 导致 core 源码未参与编译的问题），产物 `jk-message-0.3.1.apk`；双卡真机验证 2026-11-24 通过（单卡上报、双卡隔离、同卡不同关键字分流、多命中冲突、编辑、停启、删除退役、归属同步、SDK 并发/消费/过期恢复）。

**本期不含（后续扩展／待确认，不得描述为已实现）**：设备—队列授权关系、加密 outbox + WorkManager 断网重试、Redis 手机号短锁作为唯一正确性保证、同一短信投递多个队列、codeRegex 参与路由、独立 Web channel 管理菜单。

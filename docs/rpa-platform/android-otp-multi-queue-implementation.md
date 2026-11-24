# Android OTP 单手机号多队列改造实施方案

> 本文是实施说明，记录 `apps/android-otp/` 已落地的代码方案与验证状态。
> 目标态契约以 [06-android-otp-design.md](06-android-otp-design.md) 第 11 节为准；两者冲突时以契约为准并回改本文。

## 1. 背景与目标

改造前：每个 SIM 卡槽最多一条规则，规则直接覆盖写入固定偏好；一条短信只能投递一个队列；卡槽识别失败会被归到卡 1。

本期目标：

- 一个手机号可配置多个队列规则，同一卡槽下多条规则互不覆盖。
- App 只负责“规则管理 + 短信路由 + 上报”，手机号级 Session 互斥由服务端保证。
- 短信按实际接收卡槽筛选规则：零命中忽略、单命中上报、多命中记录冲突且不上报（不扇出）。
- 规则保存服务地址与设备身份；重新绑定设备或切换服务地址后，旧归属规则停止路由并可一键同步。
- 配置损坏、卡槽无法识别等异常有明确表现，不静默串到错误卡槽或旧通道。

## 2. 范围

**本期已实现**

- 多 profile 配置模型、持久化、旧配置迁移、损坏提示。
- 纯 JVM 路由逻辑与规则级状态。
- 短信上报（设备 Token + 幂等键）、冲突记录与展示。
- 规则列表：新增、编辑、启用/停用、删除、同步到当前设备。
- 归属校验（`serverUrl` + `deviceId`）与重绑后的同步重建。
- Gradle 构建修复与 Wrapper 补齐。

**本期不含**

- 加密 outbox + WorkManager 断网重试（TASK-017）。
- 设备—队列授权体系。
- 同一短信投递多个队列（扇出）。
- `codeRegex` 参与 App 路由（验证码提取仍在 SDK）。
- 独立 Web channel 管理菜单。
- 旧绑定下服务端 channel 的主动退役（App 已不持有旧设备 Token）。

## 3. 总体结构

```text
SMS_RECEIVED
   │
   ├─ 解析发送方、正文、接收卡槽（subscription / SUBSCRIPTION_INDEX）
   ├─ 卡槽未知 → 忽略（调试模式提示），不归卡 1
   ├─ connection_ok=false 或 deviceToken 为空 → 忽略
   ├─ ProfileStore.load()            # 本地规则
   ├─ ProfileMutations.checkOwnership()  # 过滤旧服务/旧设备规则
   ├─ SmsRouter.route(slot, usable)  # NONE / SINGLE / CONFLICT
   ├─ CONFLICT → 记录 last_route_*，提示，不上报
   └─ SINGLE → 固定 profile 快照 → ApiClient.uploadMessage()
                 └─ 写 last_upload_status/profileId/slot/at
```

代码分层：

| 层 | 位置 | 职责 |
|---|---|---|
| 纯逻辑（可 JVM 测试） | `core/src/main/java/com/company/rpa/otp/` | `OtpProfile`、`SmsRouter`、`ProfileMutations`、`ConnectionConfig` |
| Android 适配 | `app/src/main/java/com/company/rpa/otp/` | `ProfileStore`（SharedPreferences）、`SmsReceiver`、`MainActivity`、`ApiClient` |
| 测试 | `core/src/test/java/com/company/rpa/otp/OtpCoreTest.java` | 13 项纯 JVM 用例 |

`app/build.gradle` 通过 `sourceSets` 把 core 源码并入 app 编译，不引入额外模块依赖。

## 4. 数据模型

### 4.1 OtpProfile

一条规则对应一个 `channelId`（服务端通道），一个通道只对应一个 `queueId`。

| 字段 | 说明 |
|---|---|
| `profileId` | 稳定 ID；新规则 `profile-<uuid>`，旧配置迁移时用 `channelId` |
| `slot` | SIM 卡槽（0 起），不允许负数 |
| `phoneNumber` | E.164 |
| `queueId` / `queueName` | 服务端队列 |
| `senderPattern` | 发送方正则 |
| `keywords` | 逗号/中文逗号/换行分隔，匹配时要求**全部包含**（AND） |
| `channelId` | 服务端通道 ID，空表示未绑定 |
| `enabled` | 本地启用状态 |
| `configVersion` | 保存/启停/同步时递增 |
| `serverUrl` | 创建该规则时的服务地址（规范化、无尾斜杠） |
| `deviceId` | 创建该规则时的设备 ID |

归属字段为空表示“未知归属”（旧版本数据），视为可用，直到规则被重新保存。

### 4.2 持久化键（SharedPreferences `otp_settings`）

| 键 | 用途 |
|---|---|
| `channel_profiles` | 规则 JSON 数组 |
| `channel_profiles_migrated` | 旧单配置迁移标记 |
| `profile_config_error` | 配置损坏的提示文案 |
| `device_token` / `device_id` | 当前设备绑定 |
| `server_url` | 当前服务地址 |
| `connection_ok` | 是否已成功保存过规则（上报总开关） |
| `last_upload_*` | 最近一次上报状态（status/error/profileId/slot/at） |
| `last_route_*` | 最近一次路由冲突（status/detail/at） |
| `debug_enabled` | 输出调试 Toast |

旧版本遗留的 `phone`、`channel_id`、`queue_id`、`queue_name`、`sender_pattern`、`keywords`、`sim_slot` 保留读取，用于迁移。

## 5. 配置迁移与损坏处理

`ProfileStore.load()` 顺序：

1. 解析 `channel_profiles`；缺失 `slot` 记为 -1（该条被跳过并计数），不猜测为卡 1。
2. 旧条目没有 `phone` 时回退到旧的单配置 `phone`。
3. 计算损坏数量，写入 `profile_config_error`（数量为 0 时清空）。
4. 未迁移时执行一次 `ProfileMutations.withLegacyProfile(...)`：
   - 校验手机号/`channelId`/`queueId`，非法值不伪造配置；
   - 按 `channelId` 去重，重复执行不新增；
   - 迁移出的规则继承当前 `serverUrl`/`deviceId`，不会立刻被判定为旧归属。
5. 写回并置 `channel_profiles_migrated=true`。

规则列表读取到 `profile_config_error` 时红字提示，例如“有 N 条规则配置损坏已跳过，请重新添加”。

## 6. 短信路由

`SmsRouter.route(slot, profiles, sender, body)`：

- 只考虑 `enabled`、`slot` 匹配、`isReady()`（关键字非空且 `channelId` 非空）的规则。
- 发送方用 `Pattern.CASE_INSENSITIVE` 的 `find()`；关键字必须全部出现在正文。
- 单条规则正则非法只记录 `profileId:INVALID_PATTERN`，不影响其他规则。
- 结果：`NONE`（含原因）、`SINGLE`、`CONFLICT`（带命中列表）。命中判断与数组顺序无关。

`SmsReceiver` 额外规则：

- 卡槽来源同时读取 AOSP 的 `subscription` 和厂商的 `android.telephony.extra.SUBSCRIPTION_INDEX`；仍取不到时忽略该短信（调试模式提示），不归卡 1。
- 上报前用 `ProfileMutations.checkOwnership()` 过滤旧归属规则，避免用旧 `channelId` 触发 `403 / DEVICE_CHANNEL_FORBIDDEN`。
- 多命中：写 `last_route_status=CONFLICT`、`last_route_detail`（含队列名），提示后直接返回，不扇出。
- 单命中：固定 `OtpProfile` 与 `channelId` 快照再上传，上传期间编辑规则不影响本次目标。
- 幂等键：`sms-<短信时间戳>-<发送方+正文的 hash>`；服务端按 `(deviceId, idempotencyKey)` 去重。

## 7. 归属校验与重绑同步

判定（`ProfileMutations.needsRebind`）：

- 保存的 `serverUrl` 非空且与当前服务地址（规范化后）不同 → 失效。
- 保存的 `deviceId` 非空且与当前设备不同 → 失效。
- 两者为空 → 未知归属，可用。

表现：

- `SmsReceiver` 不把失效规则交给路由器。
- 规则列表顶部提示“有 N 条规则属于旧服务或旧设备，已停止上报”；单条标红“需重新绑定”。
- 「同步到当前设备」：在当前绑定下重新 `POST /otp/device/channels` 创建通道，更新规则的 `channelId`、`serverUrl`、`deviceId`、`configVersion`。
- 编辑一条失效规则保存时同样走“新建通道”，而不是 PATCH 旧通道。

限制：旧绑定下的服务端通道不会被 App 退役（App 已不持有旧设备 Token），只是不再被使用。

## 8. 规则管理 UI

| 操作 | 实现 |
|---|---|
| 新增 | 清空编辑态，选卡槽/队列/手机号/发送方/关键字 → `POST` 建通道 → 本地 upsert |
| 编辑 | 记录 `editingProfileId` 与 `editingProfileSlot`，卡槽自动定位；保存走 `PATCH`，只提交 `senderPattern`、`keywordPatterns` |
| 启用/停用 | 只改本地 `enabled` 并递增 `configVersion`，不调用服务端 |
| 删除 | 本地移除后调用 `POST .../retire`；失败提示服务端错误（`CHANNEL_NOT_FOUND` 视为已退役） |
| 同步到当前设备 | 仅失效规则展示；重建通道并更新归属 |

编辑保存的 PATCH 语义是“部分更新”：未提交的 `codeRegex`、`ttlSeconds` 保持服务端原值，避免编辑关键字时顺手清掉验证码正则或重置 TTL。

规则级状态：`last_upload_*` 记录最近一次上传的规则与结果，匹配 `profileId` 时显示在对应规则下；冲突展示在首页上报状态区，重启后仍可见。

## 9. 上报与错误处理

- 上报请求：`Authorization: Bearer <deviceToken>`，body 包含 `idempotencyKey`、`channelId`、`sender`、`body`。
- 成功/失败都写 `last_upload_*`，`connection_ok` 不因单次失败被关闭。
- `ApiClient.ApiException` 保留服务端 `code` 与 `status`；UI 统一翻译：

| 返回 | 提示 |
|---|---|
| `HTTP_404` | 接口不存在，服务端可能未部署最新版本 |
| `HTTP_401` / `DEVICE_TOKEN_INVALID` | 设备凭证无效，请重新绑定 |
| `DEVICE_CHANNEL_FORBIDDEN` | 通道属于其他设备，请点「同步到当前设备」 |
| `CHANNEL_NOT_FOUND` | 通道不存在，请重新新增规则或同步 |
| `CHANNEL_RETIRED` | 通道已退役，请重新新增规则 |
| `QUEUE_NOT_FOUND` | 目标服务上不存在该队列，请先在 Web 创建 |
| `IDEMPOTENCY_CONFLICT` | 重复短信内容不一致 |

## 10. 与服务端的接口依赖

| 接口 | 用途 | 备注 |
|---|---|---|
| `POST /api/v1/otp/devices/bind` | AK/SK 换设备 Token | 已有 |
| `GET /api/v1/otp/device/queues` | 加载队列 | 已有 |
| `POST /api/v1/otp/device/channels` | 新增规则 / 同步重建 | 创建设备通道时**校验队列存在** |
| `PATCH /api/v1/otp/device/channels/{id}` | 编辑规则 | 本期新增；部分更新语义 |
| `POST /api/v1/otp/device/channels/{id}/retire` | 删除规则 | 本期新增；重复退役幂等 |
| `POST /api/v1/otp/device/messages` | 上报短信 | 同键不同内容返回 `409 IDEMPOTENCY_CONFLICT` |

`ApiClient.listChannels()`（`GET /api/v1/otp/device/channels`）已实现但当前 App 未调用；重装或换机后仍以本地缓存为准，后续可接入启动时对账，自动发现服务端已退役或已不属于当前设备的通道。

## 11. 工程与构建

- `app/build.gradle`：`sourceSets { main.java.srcDirs = ['src/main/java', rootProject.file('core/src/main/java')] }` 必须位于 `android {}` 内，否则 core 不参与编译（曾导致 `找不到符号 OtpProfile/ConnectionConfig`）。
- Gradle 8.7 + AGP 8.5.2，`compileSdk 35`、`minSdk 26`、Java 17；AGP 8.5.2 对 compileSdk 35 仅告警。
- 已补 Gradle Wrapper（`gradlew`、`gradlew.bat`、`gradle-wrapper.jar`），发行版指向腾讯云镜像。
- Debug 产物：`app/build/outputs/apk/debug/jk-message-0.3.1.apk`。

构建命令：

```powershell
cd apps/android-otp
$env:JAVA_HOME="D:\java"
.\gradlew.bat --no-daemon test assembleDebug
```

## 12. 测试与验证状态

已通过：

- core 纯 JVM 13 项：规则校验、路由零/单/多命中、卡槽与停用隔离、非法正则/空值容错、迁移幂等、upsert、归属校验。
- `app + core` 全量源码 `javac` 编译通过。
- `gradlew test assembleDebug` 构建成功。

真机验证（2026-11-24，双卡真机 + 本机最新 API + dev MySQL）：

- 单卡单规则上报、Web 队列可见：**已通过**。
- 双卡隔离：卡 1 / 卡 2 短信分别进各自队列，无串卡：**已通过**。
- 同卡多队列分流：同一手机号“测试”与“业务B”两条规则分别进各自队列与通道：**已通过**。
- 多命中冲突：短信同时包含两个关键字时冲突、不扇出、两个队列均无新增：**已通过**。
- 规则编辑（PATCH）、停用/启用、删除并退役通道：**已通过**。
- 切换服务地址后的“需重新绑定”与「同步到当前设备」重建通道：**已通过**。
- SDK：`PHONE_BUSY`、`CHANNEL_BUSY`、`wait_code` 消费、崩溃后过期回收、`OTP_SESSION_EXPIRED`：**已通过**。

仍待执行：

- Android Release 签名与 Release 包真机验证（TASK-015）。
- 加密 outbox + WorkManager 断网重试（TASK-017）。

## 13. 已知限制与后续

1. 无断网重试：上传失败只记录状态，恢复网络后需重新触发（TASK-017 加密 outbox + WorkManager）。
2. 规则级上报状态只保留“最近一次上传”的规则，其余规则不展示历史状态。
3. 旧归属通道：仅在“同一设备、只切换服务地址”时由 App 尽力退役旧通道；重新绑定到另一台设备时 App 已不持有旧设备 Token，旧通道无法退役，只会停止使用。
4. 重绑/换服务后必须手动点「同步到当前设备」，没有自动批量迁移。
5. 旧配置迁移的卡槽取自旧版 `sim_slot`（缺省 0），历史数据可能需要人工修正。
6. 卡槽 extra 两种 key 都缺失的 ROM 会忽略短信，需要按机型补 `SubscriptionManager` 兜底。
7. App 不参与 `codeRegex` 提取；通道上的正则只由服务端保存、由 SDK 使用。

## 14. 变更文件清单

新增：

- `core/src/main/java/com/company/rpa/otp/OtpProfile.java`
- `core/src/main/java/com/company/rpa/otp/SmsRouter.java`
- `core/src/main/java/com/company/rpa/otp/ProfileMutations.java`
- `app/src/main/java/com/company/rpa/otp/ProfileStore.java`
- `gradlew`、`gradlew.bat`、`gradle/wrapper/gradle-wrapper.jar`

修改：

- `app/src/main/java/com/company/rpa/otp/SmsReceiver.java`
- `app/src/main/java/com/company/rpa/otp/MainActivity.java`
- `app/src/main/java/com/company/rpa/otp/ApiClient.java`
- `app/build.gradle`
- `core/src/test/java/com/company/rpa/otp/OtpCoreTest.java`

删除：

- `app/src/main/java/com/company/rpa/otp/ConnectionConfig.java`（统一使用 core 中的实现）

## 15. 部署提醒

新代码依赖数据库迁移 `013_otp_session_request_id.sql`（`otp_session.request_id` + 唯一索引）。

当前 `apps/api/Dockerfile` 只启动 uvicorn，不执行迁移。发布新镜像前/后必须执行：

```bash
kubectl -n dev exec deploy/rpa-platform-api -- python scripts/migrate.py
```

否则新代码创建 Session 会报 `Unknown column 'request_id'`。dev 环境截至 2026-11-24 尚未应用该迁移。

# 06. Android OTP Agent 详细设计

## 1. 定位

Android OTP Agent 只负责短信/通知采集、规则解析、队列选择和可靠上报。它不执行 RPA、不领取 Windows 任务、不连接 Windows Agent，也不负责验证码消费。消费由脚本进程内的 `rpa_sdk` 完成。

队列配置以服务端 `queueId` 为准。App 使用 Web 生成的 AK/SK 完成首次设备绑定，绑定成功后保存设备 Token，并使用该 Token 加载服务端队列、注册通道和上报短信。上报请求携带通道、发送方和短信全文，以便 Web 队列详情展示消息内容和生命周期。队列不会失效，服务端依据队列 `messageTtlMinutes` 计算消息失效时间。

## 2. 技术栈

- Java 17、原生 Android Activity、BroadcastReceiver、HttpURLConnection。
- SharedPreferences 保存连接配置、设备 ID、设备 Token、队列 ID、通道 ID 和匹配规则；SK 不落盘。
- 短信广播在后台按发送方、关键字和验证码正则匹配，通过设备 Token 直接上报。
- 企业分发优先；短信读取、通知监听能力按发行渠道和合规要求配置。

## 2.1 App Logo

应用名称为“健客短信接收器”，统一使用短信机器人图标：

![健客短信接收器 Logo](../../apps/android-otp/app/src/main/res/drawable-nodpi/app_logo.png)

- 源文件：`apps/android-otp/app/src/main/res/drawable-nodpi/app_logo.png`
- Android 配置：`android:icon` 和 `android:roundIcon` 均指向 `@drawable/app_logo`
- 原始资源：2048×2048 PNG，保留原图比例和蓝色圆角背景
- 使用范围：桌面启动图标、系统应用列表和应用信息页
- 不在短信内容、验证码列表或状态卡片中重复使用，避免干扰信息层级

## 3. 页面和交互

### 3.1 首次启动

```text
配置服务地址 -> 输入 AK/SK 并绑定设备 -> 加载并选择队列 -> 配置采集规则 -> 权限检测 -> 完成
```

生产服务地址必须 HTTPS。SK 只用于设备绑定且不落盘；绑定成功后保存设备 ID 和设备 Token，页面加载服务端队列供用户选择。

### 3.2 首页

显示：连接状态、最后上报时间、当前队列、今日上报数、待重试数、权限状态。主要按钮：立即同步、测试上报、切换队列、暂停采集。

```text
┌──────────────────────────────┐
│ OTP Agent          已连接    │
├──────────────────────────────┤
│ 当前队列  广州处方-A         │
│ 最后同步  10:32:15           │
│ 今日上报  28   待重试  0     │
├──────────────────────────────┤
│ 权限                       > │
│ 短信读取 已授权              │
│ 后台运行 已授权              │
├──────────────────────────────┤
│ [立即同步]     [暂停采集]     │
│ 最近事件                    > │
└──────────────────────────────┘
```

状态颜色必须配合图标和文字；断网时顶部改为“离线，消息将稍后上报”，不弹出持续打断用户的对话框。

### 3.3 队列配置

只能选择设备 Token 可访问的服务端队列；不可手输队列名称或 Redis key。保存规则时使用 `queueId` 注册通道。

### 3.4 规则配置

字段：手机号、发送方匹配、关键字、验证码正则、有效期。匹配模式固定为 `CHANNEL_SERIAL`。提供本地测试输入，结果只显示掩码验证码。保存后生成规则版本，历史消息使用接收时规则快照。

### 3.5 权限引导

分别引导短信读取/通知监听、后台运行、电池优化、网络权限。每项显示“已授权/待授权/被系统限制”和去设置按钮。

### 3.6 最近事件与诊断

事件列表仅展示时间、来源掩码、规则名称、队列、上报状态和错误码，不展示验证码。点击失败事件可以重试、查看脱敏诊断或删除；已成功事件不可重复上报。

### 3.7 关键交互状态

| 场景 | 页面反馈 | 用户动作 |
|---|---|---|
| 首次绑定成功 | 展示设备和队列摘要 | 进入权限检测 |
| 收到并匹配短信 | 今日上报数增加，事件显示待发送 | 无需操作 |
| 上报成功 | 事件变为已上报 | 可查看脱敏详情 |
| 网络失败 | outbox 数量增加，顶部离线 | 可立即重试，默认自动恢复 |
| 授权失效 | 页面阻断条 | 重新绑定，不丢弃 outbox |
| 队列禁用 | 停止采集并展示原因 | 选择新队列或联系管理员 |

## 4. 数据流

```mermaid
sequenceDiagram
    participant SMS as 短信/通知
    participant App as Android App
    participant DB as Room Outbox
    participant API as RPA Server
    participant SDK as rpa_sdk
    SMS->>App: 新消息
    App->>App: 规则匹配与验证码提取
    App->>DB: 加密写入 outbox
    App->>API: WorkManager 上报
    API-->>App: 幂等确认
    SDK->>API: 等待并匹配
    API-->>SDK: 一次性验证码
```

## 5. 本地数据

```text
OtpDevice(deviceId, deviceName, serverUrl, accessKey, deviceToken, status)
CaptureRule(id, version, phoneNumber, senderPattern, keywordPattern, codeRegex, ttl)
SyncEvent(id, type, result, createdAt)
```

验证码和短信正文只在广播处理与 HTTP 上报期间存在内存；日志和 SharedPreferences 不保存短信正文或验证码。

## 6. 上报协议

请求包含：`idempotencyKey`、`channelId`、发送方和短信正文，设备身份来自 Bearer Token。App 只上报发送方、关键字和验证码正则全部匹配的短信，不能上传 Android 联系人、通知列表或无关短信。

重复幂等键视为成功。设备 Token 返回 401 时停止上报并要求重新绑定；服务端校验通道所属设备，跨设备写入返回 `DEVICE_CHANNEL_FORBIDDEN`。当前版本即时网络失败记录失败状态，持久化离线重试由后续加密 outbox 与 WorkManager 任务完成。

## 7. 隐私和安全

- SK 不落盘；设备 Token 当前保存在应用私有 SharedPreferences，生产加固时迁移到 Android Keystore。
- 日志不打印验证码、短信全文或完整手机号。
- 设备撤销后立即停止上报并清理长期 Token。
- 队列和通道权限由服务端控制，Android 只能向当前设备注册的通道写入。
- 消息默认 5 分钟有效，服务端消费/过期后不可恢复。

## 8. 异常交互

| 异常 | UI | 自动行为 |
|---|---|---|
| 无网络 | 顶部离线条、显示 outbox | WorkManager 等待网络 |
| 权限被撤销 | 红色权限卡片 | 停止采集，保留未发消息 |
| 队列被禁用 | 队列错误页 | 停止上报，要求重新选择 |
| 规则解析失败 | 消息诊断详情 | 不上报该消息，保留掩码样本 |
| Token 失效 | 重新绑定页 | 不反复重试 |

## 9. Android 验收

- 断网期间消息不丢，恢复后按幂等键上报。
- 同一短信不会重复生成有效消息。
- 队列切换和设备撤销立即生效。
- Android 端无法读取验证码消费结果。
- 与 `rpa_sdk` 并发测试中同一 channel_id 只允许一个活动 Session，第二个执行返回 `CHANNEL_BUSY`。

## 10. APK 命名规范

Android APK 统一命名为：

```text
jk-message-{version}.apk
```

其中 `{version}` 必须取自 `apps/android-otp/app/build.gradle` 中的 `versionName`。例如 `versionName` 为 `0.3.0` 时，构建产物必须为 `jk-message-0.3.0.apk`。

Gradle 构建配置必须保留 `outputFileName = "jk-message-${variant.versionName}.apk"`，Debug 和 Release 交付时均不得使用 `app-debug.apk`、`app-release.apk` 或手工命名的文件。

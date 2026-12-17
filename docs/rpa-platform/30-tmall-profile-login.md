# 天猫多店铺如何切换 Profile 和复用登录态

假设同一台云电脑、同一 Windows 用户使用 Sincerely 浏览器，依次执行店铺 A、店铺 B、店铺 A 的任务。本文按 [tmall-sale 1.0.5](../../processes/tmall_sale/rpa.yaml) 和 rpa_sdk 0.3.0 的实现，说明每次启动怎样选中店铺、何时需要密码，以及如何确认实际登录的账号所属店铺。

**切换店铺发生在启动浏览器时。** 后端按店铺标识分配 Profile，SDK 将 Profile 解析为本机用户数据目录，天猫脚本用该目录启动浏览器。浏览器加载目录中保存的登录数据，天猫决定会话是否仍然有效。进入千牛后，脚本还要核对实际店铺名称，核对通过才处理商品。

## 1. 连续运行 A → B → A 会发生什么

假设两家店的 `originType` 不同，都配置了密码登录，首次运行前都没有本地登录数据。下表中的 Profile-A、Profile-B 是便于阅读的代称。

| 执行顺序 | 目标店铺 | 打开的用户数据目录 | 打开千牛后的行为 |
| --- | --- | --- | --- |
| 第一次 | A | `Profile-A/g1-e1` | 首次登录 A，浏览器将可持久化的会话数据写入 A 的目录 |
| 第二次 | B | `Profile-B/g1-e1` | 从 B 的目录启动，登录 B，A 的目录保持原样 |
| 第三次 | A | `Profile-A/g1-e1` | 会话有效就直接进入工作台，已失效就重新登录 A |

同一家店的其他流程也可以共享这个目录，前提是接入同一托管 Profile，使用相同的本地环境和版本，并且上一个浏览器已退出。**隔离单位是店铺，目录不会随登录账号变化自动切换。** 如果只修改 A 店的登录账号，旧会话仍有效时，脚本可能继续使用旧会话。当前页面校验只比较店铺名，无法区分同一店铺下的不同操作员账号。

## 2. 客户端把哪些信息交给脚本

```mermaid
flowchart TD
    A[任务绑定的店铺] --> B[browser.json 店铺身份和 Profile ID]
    A --> C[按执行租约请求登录配置]
    C --> D[已配置时生成 shop-login.json]
    B --> E[SDK 解析并锁定用户数据目录]
    D --> F[读取一次登录凭据]
    E --> G[启动浏览器访问千牛]
    G --> H{工作台已就绪}
    H -->|是| I[核对实际店铺名称]
    H -->|否| J[按配置尝试密码登录或等待人工登录]
    F --> J
    J -->|登录完成| I
    I -->|一致| K[处理商品]
    I -->|不一致| L[终止任务]
```

Agent 将领取响应中的浏览器配置写入 `browser.json`。对于托管店铺，另带租约调用 `POST /api/v1/executions/{executionId}/shop-login-context`。只有返回已配置且店铺身份一致时才写入临时登录文件。服务器明确返回未配置时可以继续，接口请求失败时 Agent 会终止准备并上报失败。

浏览器配置路径由 `RPA_BROWSER_SPEC_FILE` 传入，登录文件路径由 `RPA_SHOP_LOGIN_FILE` 传入。两份文件只服务于本次执行。跨任务保留登录态的是本机浏览器用户数据目录。客户端准备任务的完整过程见[桌面客户端如何领取和执行任务](29-desktop-agent-task-execution.md)。

## 3. 店铺如何对应到浏览器目录

### 后端确定店铺身份

后端按 `originType` 的哈希查询 `shop_agent_binding` 和 `shop_browser_profile`，分别确定执行机器和浏览器 Profile。首次建立绑定时生成 Profile ID。任务携带店铺名称、平台、Profile ID、浏览器类型、代次及环境版本。两个不同的店铺标识即使选中同一机器和浏览器类型，也会对应不同的 Profile 记录。

### SDK 解析并锁定目录

天猫脚本先通过 `LoginSettings.from_runtime()` 读取身份和登录配置，再由 `TmallShelve` 调用 `profiles.start_selenium()` 启动浏览器。

| SDK 方法 | 行为 |
| --- | --- |
| `profiles.managed()` | 读取浏览器配置，只有 `managedProfile=true` 才返回配置字典。可以重复读取 |
| `current_account(required=False)` | 校验 Profile 身份及登录文件中的 `originType`，将账号信息读入内存。未提供登录文件环境变量时返回空，文件损坏或身份不符时抛错 |
| `profiles.start_selenium()` | 解析目录、取得独占锁、检查占用，再把目录绝对路径交给脚本的启动函数。包装浏览器的 `quit()` 以便退出时释放锁 |

登录文件读取后会被删除，环境变量仍可能指向原路径。**同一次执行只读取一次账号**，之后在内存中传递登录配置。不要再次调用会消费该文件的 `apply_login_config()`，也不要将密码、Cookie 或 Token 写入日志。

默认本地目录示意如下。SDK 按中心服务地址划分范围，并通过 `profiles.json` 记录实际目录。若维护时显式注册过已有目录，以注册记录为准。

```text
%LOCALAPPDATA%\RpaAgent\profile-scopes\{服务地址的SHA256}\
├── profiles.json
└── browser-profiles\
    ├── {店铺A的profileId}\g1-e1\Default\
    └── {店铺B的profileId}\g1-e1\Default\
```

`g1-e1` 表示 `generation=1`、`environmentRevision=1`。任一版本变化，默认都会解析到新目录。换机器、Windows 用户或中心服务地址后，也不能假定原登录态仍可用。

### 浏览器加载会话

天猫脚本把 SDK 提供的绝对路径传给 `uc.Chrome(user_data_dir=...)`。以简化路径为例，效果相当于以下两次启动。

```text
chrome.exe --user-data-dir="D:\BrowserData\Profile-A\g1-e1" --profile-directory=Default
chrome.exe --user-data-dir="D:\BrowserData\Profile-B\g1-e1" --profile-directory=Default
```

`chrome.exe` 是同一个浏览器程序。`--user-data-dir` 选择用户数据根目录，`--profile-directory=Default` 选择该根目录下的子目录。两个名为 `Default` 的文件夹位于不同位置，各自保存 Cookie、LocalStorage 等数据。浏览器自行加载这些数据，脚本无需手工复制 Token。

## 4. 首次登录、会话失效和串店防护

平台运行时必须绑定有效的天猫店铺。脚本从托管配置取店铺名称与账号，任务参数不能覆盖这些信息。**即使上一次已经登录，脚本也会先读取本次登录配置，再打开千牛判断是否需要填写凭据。**

| 打开工作台后的情况 | 当前脚本如何处理 |
| --- | --- |
| 已进入工作台 | 直接复用会话，随后核对实际店铺名 |
| 首次登录或会话过期，配置为 `PASSWORD` | 在登录页填写账号密码并提交。遇到短信二次验证时，尝试通过 OTP 通道取码 |
| 没有账号、配置为 `MANUAL` 或单独的 `SMS` | 工作台未就绪时等待人工登录。当前天猫脚本只为 `PASSWORD` 自动填入凭据 |
| 找不到密码表单或需要人工安全验证 | 部分场景转人工处理。等待工作台超时会报 `LOGIN_TIMEOUT`，默认等待参数为 300 秒。OTP 服务异常也可能直接报错 |
| 已登录但店铺名称不符 | 报 `SHOP_MISMATCH` 并停止，不自动退出后换账号 |
| 无法读取实际店铺名称 | 停止上架，避免向未经确认的店铺发布 |

脚本根据工作台标志、登录页和登录 iframe 判断会话是否有效，不直接检查 Token 到期时间。重新登录成功后，浏览器可将新的持久化会话数据保留在当前店铺目录中。

**执行中途过期需要单独处理。** 当前主循环在处理 Excel 前统一登录并核对店铺，未见逐行自动重登和断点恢复机制。若中途跳回登录页，先核对已发布商品、逐行结果和日志，再决定哪些行需要重跑，避免重复上架。

## 5. 现场如何确认切换生效

在已授权的测试环境观察 A → B → A 三次执行。每次等前一次退出，再检查下一次启动的浏览器。

1. 在浏览器新标签页打开 `chrome://version`，查看“个人资料路径”。也可在流程日志查找 `chromium profile=`。前者通常比后者多一层 `Default`。
2. 对比三次路径。正常情况下第一次与第三次相同，第二次不同。若两家店路径相同，先暂停上架，核对两次执行的 `originType`、`profileId` 和本机注册目录。
3. 对照日志中的“登录店铺已确认”和实际店铺名称。路径相同但要求重新登录，可能是会话已过期。路径正确却进入其他店铺，应检查该目录是否曾被人工切换账号。
4. 遇到 `BROWSER_PROFILE_BUSY`，先检查上一次浏览器是否已经退出。遇到 `SHOP_LOGIN_CONTEXT_INVALID`，检查身份匹配和是否重复读取临时登录文件。读取后文件消失属于正常行为。

## 6. 源码阅读顺序

| 环节 | 入口 |
| --- | --- |
| 后端分配店铺和 Profile | [shop_routing.py](../../apps/api/app/rpa_platform/shop_routing.py#L126) |
| 客户端下发店铺配置 | [浏览器配置和登录文件](../../apps/desktop-agent/src-tauri/src/execution.rs#L598) |
| 读取店铺和账号 | [LoginSettings.from_runtime](../../processes/tmall_sale/src/modules/login.py#L82) · [profiles.managed](../../apps/rpa-sdk/src/rpa_sdk/profiles.py#L172) · [current_account](../../apps/rpa-sdk/src/rpa_sdk/shop.py#L30) |
| 选择目录和启动浏览器 | [TmallShelve 初始化](../../processes/tmall_sale/src/main.py#L149) · [解析目录](../../apps/rpa-sdk/src/rpa_sdk/profiles.py#L104) · [start_selenium](../../apps/rpa-sdk/src/rpa_sdk/profiles.py#L177) · [driver.py](../../processes/tmall_sale/src/common/utils/driver.py#L778) |
| 千牛登录、店铺核对和上架 | [ensure_logged_in](../../processes/tmall_sale/src/modules/login.py#L534) · [login 和 start](../../processes/tmall_sale/src/main.py#L207) · [Runtime.complete](../../processes/tmall_sale/src/modules/runtime.py#L16) |

相关文档可查阅[店铺 Profile 实现](26-shop-profile-implementation.md)和[店铺固定路由与共享 Profile 运行说明](27-shop-profile-operations.md)。

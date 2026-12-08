# 抖音商品上架 Selenium 独立流程

本流程将 `src/douyin_sale/main.py` 的 Selenium 上架逻辑迁入独立 Python 3.12 环境。`main_tagui.py` 不属于此包，保持原样。运行时使用 Agent 当前用户会话中的 Sincerely Chromium。

## 输入与结果

入口优先读取 `--input` 指定的 JSON，其次读取 `RPA_INPUT_FILE`；均未设置时回退到 `input.example.json`。必填 `excelPath`，可选 `workDir`、`shopName`、`waitLoginSeconds`。`shopName` 用于隔离浏览器登录态：传入shopName时目录为 `%LOCALAPPDATA%\Chromium\douyin_sale\<店铺名哈希>`，同名店铺复用登录态、不同店铺相互隔离；不传时沿用当前默认 `User Data`，行为与原来一致。日志会区分「复用登录态」与「等待人工登录」，结果 JSON 的 `shopName`、`profileDir`、`pageShopName` 分别记录平台传入店铺名、缓存目录和页面实际店铺名。逐行结果同时写回输入 Excel 原件与工作目录中的结果副本 `<原文件名>-result.xlsx`，并**逐行原子写入结果 JSON**，路径优先取 `--output`，其次 `RPA_OUTPUT_FILE`，缺省为工作目录下的 `<原文件名>-result.json`。结果 JSON 结构见 `schemas/result.json`，与京东/快手流程对齐（`status`/`items`/`errorCode`/`logOutput`/`executionId`），并附带 `shopName`、`profileDir`、`pageShopName`；每条含 `productId`、`row`、`status`、`errorCode`、`message`、`durationMs`；禁售/控价拦截记 `BLOCKED`，其余失败记 `FAILED`。中断时已处理行仍会保留在 JSON。已有非空“结果”会跳过。默认工作目录为参数 JSON 同目录下的 `douyin-work`。

未登录时，如果平台传入 `loginPhone`，流程会填写手机号并点击“发送验证码”，然后从代码写死的 OTP 队列读取最近 5 分钟内最新一条 `AVAILABLE` 短信消息，提取验证码并自动登录。流程不申请 OTP session、不消费消息、不按手机号匹配通道、不记录短信内容和验证码；固定队列 ID 写在代码中。手机号只用于本次登录，不写入结果 JSON。平台传入的 `shopName` 会与页面实际店铺名强校验，不一致时返回 `SHOP_MISMATCH`，禁止继续上架。

## 本地运行

需要 Windows、Python 3.12.4 和 `uv`。将 `input.example.json` 中的 `excelPath` 改为实际文件。在包根目录可用 `.env.local` 配置本地账号，变量由 `run-local.ps1` 读取，且不覆盖当前会话中已存在的环境变量。使用 PowerShell 启动：

```powershell
.\run-local.ps1
```

可通过 `-InputPath` 指定其他参数文件。`.env.local` 不进入发布 ZIP；Agent 上的凭据必须由 Secret 注入。

## 凭据与依赖服务

运行环境须注入 `BANNED_CHANNEL_USERNAME`、`BANNED_CHANNEL_PASSWORD`、`PDD_PRICE_PRECHECK_USERNAME`、`PDD_PRICE_PRECHECK_PASSWORD`。可选配置 `BANNED_CHANNEL_BASE_URL`、`BANNED_CHANNEL_TIMEOUT`、`PDD_PRICE_PRECHECK_URL`。不得将凭据写入参数 JSON 或源码。禁售与控价账号变量均须提供有效值。Agent 还需能访问商品详情、禁售和控价服务。

## 构建

```powershell
python build_package.py
```

ZIP 不包含 Excel、凭据、虚拟环境和运行结果。成功退出码为 0；输入、登录、服务预检或流程异常返回非零。真实上架需先在目标 Agent 小批量验收。


## 店铺共享Profile接入（2026-12-03）

受管理模式以Agent下发的originType/profileId为身份，使用rpa_sdk.profiles公共目录与锁；不以流程名/账号/手机号重新生成目录。Selenium通过start_selenium持锁至quit，DrissionPage由browser.open持锁。平台临时登录配置只在本次运行内合并，不写日志/结果；旧本地模式保留。共享缓存损坏进入维护，不自动清Cookie。真实店铺登录及旧目录登记需独立验收。

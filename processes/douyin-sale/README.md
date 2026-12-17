# 抖音商品上架 Selenium 独立流程

本流程将 `src/douyin_sale/main.py` 的 Selenium 上架逻辑迁入独立 Python 3.12 环境。`main_tagui.py` 不属于此包，保持原样。运行时使用 Agent 当前用户会话中的 Sincerely Chromium。

## 店铺管理账号登录

店铺亲和执行使用 Agent 下发的共享 Profile 和本次租约的店铺登录上下文。进入抖店首页时优先复用已有登录态。需要重登时，`PASSWORD` 使用店铺管理配置的邮箱和密码，`MANUAL` 等待人工登录，历史 `SMS` 使用原有验证码分支。缺少管理配置时兼容原有运行参数。凭据只在进程内使用，不写入任务参数、日志或结果。

邮箱密码流程只在抖店官方登录页填写凭据。出现额外安全验证时，在可见浏览器中等待人工完成。出现店铺选择页时，只点击唯一匹配目标名称的店铺。进入后台后继续核对实际店铺名，核对成功才开始上架。登录超时、凭据拒绝、表单不可用或店铺不匹配均终止本次上架。

## 输入与结果

创建平台任务时，在「店铺固定分配」的店铺选择器选店。流程参数区只要求上传商品 Excel，店铺名称由平台下发。旧版或本地调用仍可通过既有参数提供店铺名和登录手机号。

入口优先读取 `--input` 指定的 JSON，其次读取 `RPA_INPUT_FILE`；均未设置时回退到 `input.example.json`。必填 `excelPath`，可选 `workDir`、`shopName`、`waitLoginSeconds`。`shopName` 用于隔离浏览器登录态：传入shopName时目录为 `%LOCALAPPDATA%\Chromium\douyin_sale\<店铺名哈希>`，同名店铺复用登录态、不同店铺相互隔离；不传时沿用当前默认 `User Data`，行为与原来一致。日志会区分「复用登录态」与「等待人工登录」，结果 JSON 的 `shopName`、`profileDir`、`pageShopName` 分别记录平台传入店铺名、缓存目录和页面实际店铺名。逐行结果同时写回输入 Excel 原件与工作目录中的结果副本 `<原文件名>-result.xlsx`，并**逐行原子写入结果 JSON**，路径优先取 `--output`，其次 `RPA_OUTPUT_FILE`，缺省为工作目录下的 `<原文件名>-result.json`。结果 JSON 结构见 `schemas/result.json`，与京东/快手流程对齐（`status`/`items`/`errorCode`/`logOutput`/`executionId`），并附带 `shopName`、`profileDir`、`pageShopName`；每条含 `productId`、`row`、`status`、`errorCode`、`message`、`durationMs`；禁售/控价拦截记 `BLOCKED`，其余失败记 `FAILED`。中断时已处理行仍会保留在 JSON。已有非空“结果”会跳过。默认工作目录为参数 JSON 同目录下的 `douyin-work`。

旧式短信登录使用 `loginPhone`。受管理执行通过 SDK 和运行配置的短信通道请求验证码，本地非管理模式继续从固定队列读取最近 5 分钟的可用短信。手机号、短信内容和验证码只用于登录。若提供了目标店铺名，页面实际店铺名必须一致，否则返回 `SHOP_MISMATCH` 并停止上架。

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

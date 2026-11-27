# 快手商品上架 Selenium 独立流程

本流程将 `src/kuaishou_sale/main_selenium.py` 迁入独立 Python 3.11 环境。运行时使用 Agent 当前 Windows 用户会话中的 Sincerely Chromium；`src/kuaishou_sale/drivers/chromedriver134.exe` 未打入包，驱动由 `common.utils.driver` 按实际 Chromium 版本查找或下载。

## 输入与结果

入口优先读取 `--input` 指定的 JSON，其次读取 `RPA_INPUT_FILE`；打包态还可读取 EXE 同级 `input.json`；均未设置时不读示例文件，改为依次在脚本/EXE 同级、流程包根、仓库根、cwd 下探测 `data/kuaishou.xlsx`。`input.example.json` 仅作模板。必填 `excelPath`，可选 `workDir`、`waitLoginSeconds`。逐行结果同时写回输入 Excel 原件与工作目录中的结果副本 `<原文件名>-result.xlsx`，并**逐行原子写入结果 JSON**，路径优先取 `--output`，其次 `RPA_OUTPUT_FILE`，缺省为工作目录下的 `<原文件名>-result.json`。结果 JSON 结构见 `schemas/result.json`，与京东建品流程对齐（`status`/`items`/`errorCode`/`executionId`），每条含 `productId`、`row`、`status`、`errorCode`、`message`、`durationMs`；禁售/控价拦截记 `BLOCKED`，其余失败记 `FAILED`。中断时已处理行仍会保留在 JSON。已有非空“结果”会跳过。默认工作目录为参数 JSON 同目录下的 `kuaishou-work`，无参数文件时为 cwd 下的 `kuaishou-work`。

## 本地运行

需要 Windows、Python 3.11.9 和 `uv`。将 `input.example.json` 复制为 `input.json` 并修改 `excelPath`，或用 `-InputPath` 指定其它参数文件；在 `.env.local` 配置本地服务账号后运行：

```powershell
.\run-local.ps1
```

可使用 `-InputPath` 指定其他参数文件。`.env.local` 已被 Git 忽略且不会进入发布 ZIP。

## 凭据与依赖服务

运行环境须注入 `BANNED_CHANNEL_USERNAME`、`BANNED_CHANNEL_PASSWORD`、`PDD_PRICE_PRECHECK_USERNAME`、`PDD_PRICE_PRECHECK_PASSWORD`。可选配置 `BANNED_CHANNEL_BASE_URL`、`BANNED_CHANNEL_TIMEOUT`、`PDD_PRICE_PRECHECK_URL`。不得将凭据写入参数 JSON 或源码。Agent 还需能访问商品详情、禁售和控价服务。

## 登录（短信验证码）

流程启动后先完成快手登录：打开开店引导页 `s.kwaixiaodian.com/zone/store/create/guide?source=bing_sem`，选择「我是员工」（默认，商家子账号）→「短信登录」，填手机号 → 点「发送验证码」→ 从配置的接口取码并填码 → 点登录；登录成功后回到商家首页做禁售前置校验，再进入商品管理页上架。

| 环境变量 | 说明 |
|---|---|
| `KS_LOGIN_PHONE` | 登录手机号；未设置时退回人工登录窗口（`waitLoginSeconds` 内登录即可） |
| `KS_LOGIN_ROLE` | 可选，`staff`（默认，我是员工/子账号）或 `owner`（我是店主） |
| `KS_SMS_CODE_URL` | 验证码接口，GET 带 `phone` 参数；返回 JSON 或文本均可（取 4~8 位数字）。未收到短信时返回 404 或不含验证码即可，流程会轮询 |
| `KS_SMS_CODE_METHOD` | 可选，`GET`（默认）/`POST`（POST body 为 `{"phone": "..."}`） |
| `KS_SMS_CODE_TOKEN` | 可选，作为 `Authorization` 请求头 |
| `KS_SMS_CODE_TIMEOUT` | 可选，取码超时秒数，默认 120 |
| `KS_OTP_BASE_URL` | 可选，改用平台 OTP 会话取码（安卓短信接收器）；配合手机号自动查找关键字含「快手」的通道 |
| `KS_OTP_CHANNEL_ID` | 可选，显式指定通道；不填时按 `KS_LOGIN_PHONE` 自动查找 |
| `KS_SMS_CODE` | 仅本地联调：直接指定验证码 |

登录触发**二次验证（语音验证码）**时不自动处理：流程写入 `LOGIN_SECOND_VERIFICATION` 错误码并退出，可在结果 JSON 的 `errorCode` 与执行日志中直接定位。

## 构建

```powershell
python build_package.py
```

ZIP 不包含 Excel、凭据、虚拟环境和运行结果。成功退出码为 0；登录、服务预检或商品处理异常会在工作簿“结果”列留下状态。发布前应在目标 Agent 小批量验收。

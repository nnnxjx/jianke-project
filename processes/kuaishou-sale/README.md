# 快手商品上架 Selenium 独立流程

本流程将 `src/kuaishou_sale/main_selenium.py` 迁入独立 Python 3.11 环境。运行时使用 Agent 当前 Windows 用户会话中的 Sincerely Chromium；`src/kuaishou_sale/drivers/chromedriver134.exe` 未打入包，驱动由 `common.utils.driver` 按实际 Chromium 版本查找或下载。

## 输入与结果

入口优先读取 `--input` 指定的 JSON，其次读取 `RPA_INPUT_FILE`；均未设置时回退到 `input.example.json`。必填 `excelPath`，可选 `workDir`、`waitLoginSeconds`。逐行结果同时写回输入 Excel 原件与工作目录中的结果副本 `<原文件名>-result.xlsx`，并**逐行原子写入结果 JSON**，路径优先取 `--output`，其次 `RPA_OUTPUT_FILE`，缺省为工作目录下的 `<原文件名>-result.json`。结果 JSON 结构见 `schemas/result.json`，与京东建品流程对齐（`status`/`items`/`errorCode`/`executionId`），每条含 `productId`、`row`、`status`、`errorCode`、`message`、`durationMs`；禁售/控价拦截记 `BLOCKED`，其余失败记 `FAILED`。中断时已处理行仍会保留在 JSON。已有非空“结果”会跳过。默认工作目录为参数 JSON 同目录下的 `kuaishou-work`。

## 本地运行

需要 Windows、Python 3.11.9 和 `uv`。将 `input.example.json` 中的 `excelPath` 改为实际文件，在 `.env.local` 配置本地服务账号后运行：

```powershell
.\run-local.ps1
```

可使用 `-InputPath` 指定其他参数文件。`.env.local` 已被 Git 忽略且不会进入发布 ZIP。

## 凭据与依赖服务

运行环境须注入 `BANNED_CHANNEL_USERNAME`、`BANNED_CHANNEL_PASSWORD`、`PDD_PRICE_PRECHECK_USERNAME`、`PDD_PRICE_PRECHECK_PASSWORD`。可选配置 `BANNED_CHANNEL_BASE_URL`、`BANNED_CHANNEL_TIMEOUT`、`PDD_PRICE_PRECHECK_URL`。不得将凭据写入参数 JSON 或源码。Agent 还需能访问商品详情、禁售和控价服务。

## 构建

```powershell
python build_package.py
```

ZIP 不包含 Excel、凭据、虚拟环境和运行结果。成功退出码为 0；登录、服务预检或商品处理异常会在工作簿“结果”列留下状态。发布前应在目标 Agent 小批量验收。

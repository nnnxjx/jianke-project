# 拼多多药品旧流程迁移版

此流程包将旧版 `src/pdd_sale` 的业务页面逻辑复制到独立目录，源目录保持不变。运行环境为 Windows + Python 3.11，浏览器使用 Agent 当前用户会话中的 Sincerely Chromium。

## 输入与结果

入口优先读取 `--input` 指定的 JSON，其次读取 `RPA_INPUT_FILE`；两者均未设置时回退到包内 `input.example.json`。必填 `excelPath`，可选 `workDir`、`waitLoginSeconds`。逐行结果同时写回输入工作簿原件与工作目录中的结果副本 `<原文件名>-result.xlsx`，并**逐行原子写入结果 JSON**，路径优先取 `--output`，其次 `RPA_OUTPUT_FILE`，缺省为工作目录下的 `<原文件名>-result.json`。结果 JSON 结构见 `schemas/result.json`，与京东/快手/抖音流程对齐（`status`/`items`/`errorCode`/`logOutput`/`executionId`），每条含 `productId`、`row`、`status`、`errorCode`、`message`、`durationMs`；禁售/控价拦截记 `BLOCKED`，其余失败记 `FAILED`。中断时已处理行仍会保留在 JSON。默认工作目录为参数 JSON 同目录下的 `pdd-work`。已有非空结果的商品会跳过。

## 本地运行与打包

需要 Python 3.11.9 和 `uv`。编辑 `input.example.json` 中的 Excel 路径；本机可在包根目录创建 `.env.local`，每行填写一个 `KEY=VALUE`（如控价与禁售服务账号变量），启动脚本会加载文件且不覆盖当前会话已设置的变量。该文件已忽略且不会进入 ZIP。部署到 Agent 时仍应由 Agent Secret 注入凭据。然后在 PowerShell 中运行：

```powershell
.\\run-local.ps1
```

也可传入其他参数文件：`./run-local.ps1 -InputPath ./my-input.json`。脚本通过 `uv run --locked` 使用包内 `.venv` 和 `uv.lock`。构建仅含流程源码、测试和运行契约的 ZIP：

```powershell
python build_package.py
```

生成的 `package.zip` 不包含 Excel 输入文件、凭据、虚拟环境或运行结果。构建后可运行 `python -m pytest tests` 验证包结构。

## 运行前置条件

- Agent 用户已安装 Sincerely Chromium，并已在该用户配置中登录拼多多商家后台。
- Agent 网络可访问商品详情、禁售和控价服务。
- 通过受控 Agent 环境注入 `BANNED_CHANNEL_USERNAME`、`BANNED_CHANNEL_PASSWORD`、`PDD_PRICE_PRECHECK_USERNAME`、`PDD_PRICE_PRECHECK_PASSWORD`。不得写入参数 JSON 或流程包。
- 可选 `BANNED_CHANNEL_BASE_URL`、`BANNED_CHANNEL_TIMEOUT`、`PDD_PRICE_PRECHECK_URL` 用于环境配置。

运行成功退出码为 0；输入、登录、预检或任一商品处理失败返回非零。浏览器行为及真实上架必须在目标 Agent 小批量验收。

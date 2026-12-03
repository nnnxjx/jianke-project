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

## 商家后台登录

- 创建任务可同时填写 `loginAccount`（商家账号名或手机号）和 `loginPassword`。Agent 也可成对配置 `PDD_LOGIN_ACCOUNT` 、`PDD_LOGIN_PASSWORD`，供任务未填写账号密码时使用。已有预登录流程可继续用默认浏览器配置。按账号登录时，按账号和可选店铺名隔离持久浏览器配置。
- 从拼多多商家后台首页进入。已有登录会话时，页面需显示店铺信息。需要登录时，点击「账号登录」，填写账号密码，只提交一次。填写了 `shopName` 时，进入后台后校验店铺名，校验通过才执行上架。
- 登录框输入时逐字发送并稍作间隔。切换到账号框后先清空已有内容，只输入一次，再确认输入值与任务参数完全一致；密码框也按同样方式处理。任一输入不一致即停止提交。
- 提交密码后，页面确实要求短信验证才处理。`loginPhone` 或 Agent 环境变量 `PDD_LOGIN_PHONE` 指定该账号绑定的收信手机号，支持中国大陆 11 位号码及 `+86` 前缀。验证码页面使用平台已显示的手机号，不会再填写；如果页面显示脱敏手机号，仅核对前三位和后四位。完整手机号用于按「拼多多」收信规则匹配唯一启用的短信通道。平台地址优先读取 `PDD_OTP_BASE_URL`、`RPA_CENTER_URL`、`RPA_PLATFORM_API`，缺省回退到 `http://rpa-platform-api.dev.jianke.com`。生产 Agent 应设置可访问的 `RPA_CENTER_URL` 或 `PDD_OTP_BASE_URL`。
- 识别到短信表单后即申请 OTP 会话并开始轮询。会话未返回验证码时，检查同一通道内本次密码提交后收到的未过期短信。页面自动发码或没有发送按钮时持续取码。还未取到验证码且页面出现可用的「获取验证码」或「发送验证码」按钮时，在已申请会话的情况下点击一次。
- `waitLoginSeconds` 控制登录总等待，默认 120 秒。遇到需要人工操作的安全验证、短信页面无法识别或缺少短信通道配置时，在等待时间内由浏览器操作员完成页面验证。任务参数由平台按现有规则保留，需要避免密码进入任务参数快照时使用 Agent 环境变量。

## 运行前置条件

- Agent 用户已安装 Sincerely Chromium，并具备商家账号环境变量、任务登录参数或已有商家后台会话。
- Agent 网络可访问商品详情、禁售和控价服务。
- 通过受控 Agent 环境注入 `BANNED_CHANNEL_USERNAME`、`BANNED_CHANNEL_PASSWORD`、`PDD_PRICE_PRECHECK_USERNAME`、`PDD_PRICE_PRECHECK_PASSWORD`。不得写入参数 JSON 或流程包。
- 可选 `BANNED_CHANNEL_BASE_URL`、`BANNED_CHANNEL_TIMEOUT`、`PDD_PRICE_PRECHECK_URL` 用于环境配置。

运行成功退出码为 0；输入、登录、预检或任一商品处理失败返回非零。浏览器行为及真实上架必须在目标 Agent 小批量验收。

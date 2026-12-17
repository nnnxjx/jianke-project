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

## 店铺与短信验证码登录

0.2.14 从快手小店 `https://s.kwaixiaodian.com/zone/home` 检查缓存。未登录时进入 `biz=zone`，确认「我是员工」后选择「短信登录」，登录完成后回到小店首页核对店铺。

小店工作台子账号页头可能仅显示员工昵称。检测到工作台时，在同一浏览器临时标签页打开店铺信息设置，读取「店铺名称」行唯一可见的使用中名称。关闭临时页并返回原页。首次检查与商品管理页复核都必须确认店铺。无权限或读不到名称时停止，不清理共享目录。

登录跳转后保留当前页面，等待选店弹窗和店名加载。登录页回跳报 LOGIN_REDIRECTED，店名始终无法确认报 SHOP_NAME_UNAVAILABLE，只有识别到不同店名才报 SHOP_MISMATCH。未确认目标店铺时停止上架。

使用 ks 和 Sincerely 固定分配时，共享模式只使用当前租约的登录配置。

- 手动收码时保留「账号密码」，将「登录账号」填为快手员工的 11 位手机号。单独的「手机号」仅供查看。流程不填写密码。请保持机器人桌面可见，在浏览器里点击「发送验证码」，输入手机收到的验证码并点击登录。默认等候 300 秒（waitLoginSeconds），期间可自行处理验证提示。
- 流程仍兼容已有的 SMS 自动收码配置，店铺管理页面不提供短信通道选择。

普通策略填写 loginPhone 和可选 otpChannelId，本地可用 KS_LOGIN_PHONE、KS_OTP_CHANNEL_ID 和 KS_OTP_BASE_URL。平台使用 Agent 的 RPA_CENTER_URL。

有效缓存直接复用。自动收码模式下，失效时核对号码与通道关键字，只有唯一匹配时才允许自动选择。在 SDK 取得手机号和通道使用权后发送一次，等待本次验证码，不读取历史消息。二次验证需人工处理。登录后仍核对目标店名。

## 构建

```powershell
python build_package.py
```

ZIP 不包含 Excel、凭据、虚拟环境和运行结果。成功退出码为 0；登录、服务预检或商品处理异常会在工作簿“结果”列留下状态。发布前应在目标 Agent 小批量验收。

### 商品处理日志

每行商品在禁售检查前更新日志中的商品 ID、品牌、规格和批准文号。若标品不能唯一匹配，该行记录为失败。若商品命中店铺禁售名单，该行记录为拦截。可按输出结果中的 productId 和 row 核对。

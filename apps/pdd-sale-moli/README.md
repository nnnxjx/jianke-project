# 拼多多药品上架 · Moli 版（0.2.0）

此包复制 `processes/pdd-legacy-sale` 的业务流程，改用
[Moli](https://github.com/lexmount/moli) WebDriver Classic。原 `src/pdd_sale` 和
`processes/pdd-legacy-sale` 均未修改。环境为 Windows + Python 3.11.9，支持本地
执行与平台流程包。禁售、控价、分类、规格、商品提交及 Excel 回写保持旧包语义。

## 安装和本地运行

在仓库根目录执行：

```powershell
# 下载固定版本 Moli 到本包 .runtime/，不安装 Chromium/ChromeDriver
powershell -ExecutionPolicy Bypass -File apps/pdd-sale-moli/install-moli.ps1

# 填写 input.example.json 中的 Excel 和工作目录，或复制为自己的 input.json
# 使用 Moli 支持的 Cookie 文件或独立持久化目录保存登录状态
$env:MOLI_COOKIE_FILE = 'D:\RPA\secrets\pdd-cookies.txt'
$env:MOLI_PROFILE_DIR = 'D:\RPA\profiles\pdd-moli'

# 以下账号由运行环境或本包未入库的 .env.local 提供
$env:BANNED_CHANNEL_USERNAME = '<用户名>'
$env:BANNED_CHANNEL_PASSWORD = '<密码>'
$env:PDD_PRICE_PRECHECK_USERNAME = '<用户名>'
$env:PDD_PRICE_PRECHECK_PASSWORD = '<密码>'
# 其他商品/归一化服务环境配置与旧迁移包一致
powershell -ExecutionPolicy Bypass -File apps/pdd-sale-moli/run-local.ps1 -InputPath D:\RPA\input.json
```

安装脚本默认固定 `v1.1.26`（本次实际验证版本），可通过 `-Version vX.Y.Z` 更改。
也可使用官方安装位置 `%LOCALAPPDATA%\Moli\bin\moli.exe`、PATH 中的 `moli`，或
通过 `MOLI_BINARY` 指定可执行文件完整路径。显式错误路径直接报错。
`.runtime/`、Cookie、profile、`.env.local` 和结果工作簿不随包发布。平台执行时
需在 Agent 运行账户可访问的位置安装 Moli，并配置对应环境变量。

Moli 是**无可见窗口的浏览器**。需要人工登录时，可在支持 CDP 的 DevTools 客户端
连接日志输出的 `http://127.0.0.1:端口`，完成商家登录后再继续。`MOLI_COOKIE_FILE`
接受 Moli 支持的 Cookie 文件（例如 Netscape 格式）；`MOLI_PROFILE_DIR` 保存该
Moli 环境的持久化存储，不复用 Chromium 的目录。同一个 profile 不应并发使用。
登录等待默认 120 秒，可设置 30～3600 秒；页面须进入商家域名且出现商品导航链接。

## 运行及结果

支持 `--input` 或 `RPA_INPUT_FILE`；必填 `excelPath` 为上传文件下载后的本地路径，
可选 `workDir` 默认位于输入 JSON 同级的 `pdd-work/`，可选 `waitLoginSeconds`。
与旧包一样，逐行结果同时写回输入 Excel 和 `<原文件名>-result.xlsx`；运行前留存
需要的业务原始表。已有结果行跳过，任一处理失败返回退出码 1，否则返回 0。
图片直接送入 HTML 文件 input，预览图不调用桌面文件选择框或系统剪贴板。
浏览器服务诊断位于工作目录的 `moli-server.log`；业务日志写 stdout/stderr。
平台店铺固定任务可通过 `rpa_sdk.shop.current_account()` 读取本次租约下的店铺账号；SDK校验任务店铺身份后立即删除Agent临时登录文件。PDD流程在业务处理前比对浏览器识别的店铺名称，和店铺登录配置不一致时拒绝继续；密码只留在当前进程内存，不打印或写入Excel。

本包自行启动本机 Moli，不依赖 Agent BrowserManager。普通任务 API 的 `browser`
传 `{}`，任务参数仅包含 Excel 等业务参数。现有 Web/网关默认 Sincerely 托管配置
会额外启动 Sincerely；本次不修改平台的统一浏览器配置。

## 验证、打包

```powershell
uv run --locked --project apps/pdd-sale-moli python apps/pdd-sale-moli/smoke_browser.py
# 仓库测试环境需安装 pytest 和 PyYAML
.venv\Scripts\python.exe -m pytest apps/pdd-sale-moli/tests -q
python apps/pdd-sale-moli/build_package.py
# 当 apps/rpa-sdk 源码更新时，先重建流程内固定 SDK wheel
python apps/pdd-sale-moli/build_package.py --rebuild-sdk
python apps/process-cli/rpa-process.py validate apps/pdd-sale-moli/package.zip
# 也可以直接向 CLI 提交目录，由 CLI 自动临时打包
python apps/process-cli/rpa-process.py validate apps/pdd-sale-moli
```

冒烟运行本机测试网页，校验真实 Moli 的 XPath、JavaScript、输入、点击、multipart
文件内容传输与结束清理，不访问拼多多或提交商品。真实登录、店铺页面兼容及完整
上架需使用店铺进行验收。

首版发布命令（API 地址和用户名按实际填写）：

```powershell
python apps/process-cli/rpa-process.py create --api https://rpa.example.com --package apps/pdd-sale-moli --username '<发布用户名>'
```

退出新包并继续运行旧包即可恢复旧浏览器流程；不需要覆盖旧流程的版本或配置。

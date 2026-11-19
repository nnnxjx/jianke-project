# 抖音处方审核独立流程

本流程使用包内锁定的 Python 3.11 依赖运行，不依赖仓库根目录源码。Agent 需要安装 Sincerely Chromium，并在运行环境配置登录密码。

## 输入与凭据

输入 JSON 结构参考 `input.example.json`，通过 `input` 参数传入文件路径。每个账号优先使用 JSON 中自己的非空 `password`（去除首尾空白），缺失或为空时使用 `DOUYIN_PRESCRIPTION_PASSWORD` 环境变量兜底；两者均为空时报告账号下标并在启动浏览器前失败。本地与平台使用相同规则，支持多店铺不同密码。服务地址可通过输入中的 `serviceUrl` 或环境变量 `DOUYIN_PRESCRIPTION_SERVICE_URL` 设置。

本地运行时复制 `input.example.json` 为 `input.local.json` 并填写店铺邮箱等信息，在 `.env.local` 中填写密码，然后执行：

```powershell
.\run-local.ps1
```

指定输入文件：

```powershell
.\run-local.ps1 -InputFile .\input.local.json
```

Agent 通过 `RPA_INPUT_FILE` 或 CLI `--input` 提供输入 JSON 路径。浏览器会在当前 Windows 用户交互会话中启动，并使用持久化的 Chromium profile。

## 开发与发布

```powershell
uv run --locked pytest -q tests
python build_package.py
```

生成的 `package.zip` 可通过仓库 `apps/process-cli/rpa-process.py` 校验并发布。含真实密码的运行配置仅用于本地或 Agent，不得提交仓库或放进发布 ZIP；代码和样例不得包含真实密码、Cookie 或凭据。

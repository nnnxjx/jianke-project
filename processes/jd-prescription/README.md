# 京东处方独立流程

本流程将京东处方逻辑及运行依赖封装在本目录，可独立创建 Python 3.11 环境运行，不依赖仓库根目录源码。运行需要 Windows、Chrome 和可交互桌面会话。

输入 JSON 结构参考 `input.example.json`。平台通过 `--input` 或 `RPA_INPUT_FILE` 指定输入；本地直接运行时默认读取流程目录下的 `input.local.json`。每个账号优先使用自己的非空 `password`（去除首尾空白），未填写或为空时使用环境变量 `JD_PRESCRIPTION_PASSWORD`；两者均为空时报告缺少密码的账号下标。本地与平台使用相同规则，支持多店铺不同密码。真实凭据不得提交源码或包含在发布包中。首次调试请复制样例为 `input.local.json`，也可在 `.env.local` 设置兜底密码后运行：

```powershell
.\run-local.ps1
```

指定输入文件：

```powershell
.\run-local.ps1 -InputFile .\input.local.json
```

首次创建/同步锁文件：

```powershell
uv lock
```

后续锁定安装和测试：

```powershell
uv sync --locked --group dev
uv run --locked --group dev pytest -q tests
```

平台执行入口为 `src/main.py --input <JSON路径>`。发布包需包含 `rpa.yaml`、`requirements.lock`（由 `uv.lock` 复制生成，供 Agent 环境安装）、`src/` 和 `resources/stealth.min.js`。不要将真实密码、Cookie 或凭据放入流程包。

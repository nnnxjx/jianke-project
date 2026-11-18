# 抖音处方审核独立流程

本流程使用包内锁定的 Python 3.11 依赖运行，不依赖仓库根目录源码。Agent 需要安装 Sincerely Chromium，并在运行环境配置登录密码。

## 输入与凭据

输入 JSON 结构参考 `input.example.json`，通过 `input` 参数传入文件路径。登录邮箱和店铺信息保存在输入 JSON；密码从 `DOUYIN_PRESCRIPTION_PASSWORD` 环境变量读取，不写入流程包。服务地址可通过输入中的 `serviceUrl` 或环境变量 `DOUYIN_PRESCRIPTION_SERVICE_URL` 设置。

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

生成的 `package.zip` 可通过仓库 `apps/process-cli/rpa-process.py` 校验并发布。不要把真实密码、Cookie 或凭据放进 JSON、代码或 ZIP。

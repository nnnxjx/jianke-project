# 天猫处方审核独立流程

流程使用包内锁定的 Python 3.11 依赖运行，不依赖仓库根目录源码。Agent 在当前 Windows 交互会话启动 Chrome，并使用独立的 Chromium profile 保存登录状态。

输入结构参考 `input.example.json`，通过 `input` 参数传入。账号用户名和店铺信息保存在输入 JSON；密码通过 `TMALL_PRESCRIPTION_PASSWORD` 环境变量读取，也可按账号序号设置 `TMALL_PRESCRIPTION_PASSWORD_1`、`TMALL_PRESCRIPTION_PASSWORD_2`。服务地址可在输入中的 `serviceUrl` 或 `TMALL_PRESCRIPTION_SERVICE_URL` 环境变量指定。

本地运行前将 `input.example.json` 复制为 `input.local.json` 并填写店铺账号，在 `.env.local` 中设置密码，然后执行 `run-local.ps1`。

开发与发布：

```powershell
uv lock --check
uv sync --locked
uv run --locked pytest -q tests
python build_package.py
```

生成的 `package.zip` 可通过仓库的 `apps/process-cli/rpa-process.py` 校验并发布。不要把真实密码、Cookie 或凭据写入输入文件、源码或发布包。

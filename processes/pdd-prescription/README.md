# 拼多多处方历史补导独立流程

流程依赖、浏览器驱动辅助代码及资源均封装在本目录中，可在 Windows、Python 3.11 和 Chrome 环境独立运行。输入配置结构见 `input.example.json`。

本地运行时先复制样例为 `input.local.json`，并在 `.env.local` 设置 `PDD_PRESCRIPTION_PASSWORD`；多店铺可按顺序用 `PDD_PRESCRIPTION_PASSWORD_1`、`PDD_PRESCRIPTION_PASSWORD_2` 等变量分别设置。环境变量优先于输入 JSON 中的密码。运行：

```powershell
.\run-local.ps1
```

补导日期和店铺可通过命令行参数或相应环境变量设置。日期参数为 `--start`、`--end`、`--max-days`；并发数为 `--max-workers`；店铺过滤使用 `--shops`。例如：

```powershell
uv run --locked --project . python .\src\main.py --input .\input.local.json --start 2026-01-01 --end 2026-01-31
```

依赖锁定与测试：

```powershell
uv lock
uv sync --locked --group dev
uv run --locked --group dev pytest -q tests
```

平台入口为 `src/main.py --input <JSON路径>`。发布包需包含 `rpa.yaml`、`requirements.lock`、`src/` 和 `resources/stealth.min.js`。不要将真实密码、Cookie 或凭据放入流程包。

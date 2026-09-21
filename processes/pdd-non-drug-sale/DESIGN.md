# PDD 流程独立 uv 环境（2026-09-21）

本次仅迁移此流程，既有上架语义、SDK、Agent、Web/API 和数据库不变。开发环境位于本目录 `.venv/`，由 uv 创建，不使用根目录环境、Conda 当前环境或 system-site-packages。

依赖事实来源为 pyproject.toml，uv.lock 锁定完整依赖图；.python-version 选择 Python 3.12。项目不安装自身（package=false），src/main.py 为脚本入口。rpa-sdk==0.2.0 使用包内固定 wheel，入口不再注入 apps/rpa-sdk/src。SDK 源码变更需显式重建 wheel、更新锁再同步；日常构建不重新解析或升级依赖。

`uv sync --locked` 同步开发依赖；`uv sync --locked --no-dev` 仅安装运行依赖。执行 `uv run --locked python src/main.py ...`。PowerShell 启动器通过绝对 --project/入口路径支持任意工作目录，完整传递 --input/--output/--login-only，并显式设置 UV_PROJECT_ENVIRONMENT 为本流程 .venv，执行后恢复调用者环境变量。uv 忽略不同的 VIRTUAL_ENV；不要使用 --active。

发布流程保留 rpa.yaml.runtime.lockfile=requirements.lock 兼容既有平台；requirements.lock 由 `uv export --locked --no-dev --no-emit-project` 从 uv.lock 自动生成，不手工维护。ZIP 包含 pyproject.toml、uv.lock、.python-version、requirements.lock、SDK wheel、源码、Schema、测试、启动器和说明，不含 .venv、输入表格、运行数据。解压后 `uv sync --locked --no-dev` 可独立使用，无仓库路径依赖。

构建脚本默认使用现有 wheel，检查 uv.lock 并导出兼容文件。--rebuild-sdk 是源码开发的显式操作：使用 uv build 构建 SDK wheel 后刷新锁，不改动共享 wheel 目录。更新后的 uv.lock/requirements.lock/wheel 应一起发布。Python manifest 固定 3.12.4 为平台运行时要求，本地 .python-version=3.12 允许同 minor 的可用 patch。

验证：过程解释器/SDK 导入路径、无系统包继承、启动器完整参数转发、更新锁强制校验、ZIP 无环境文件、脱离仓库解压同步和 validate 执行。全量平台测试只用于记录回归，不扩展此次修改范围。

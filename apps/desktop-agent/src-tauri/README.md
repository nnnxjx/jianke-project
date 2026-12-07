# Tauri/Rust Agent

The Tauri 2 application is the target desktop shell and Agent management core. Python remains the workflow runtime only. This migration slice provides the React status/bind/settings UI, Rust status DTO, credential persistence through the Windows credential store, center bind request, five-second heartbeat, tray menu, close-to-tray behavior, current-user logon startup with an in-process watchdog restart, guarded idle-cache cleanup, and log-directory opening.

The Rust poll loop now heartbeats and claims one execution while idle/receiving. It verifies and safely extracts the package, prepares a version-isolated Python environment through `uv`, materializes and hashes Excel references, starts the workflow subprocess, renews the lease, polls cancellation, streams logs, validates enabled result schemas, and reports completion. Python remains the workflow runtime.

Workflow dependencies use the Tsinghua PyPI mirror by default (`https://pypi.tuna.tsinghua.edu.cn/simple`). Set `RPA_PYPI_INDEX_URL` before launching the Agent to use a different HTTP(S) package index. `uv` output is captured into execution platform logs. Python child processes use UTF-8 stdout/stderr, and the reader replaces malformed bytes rather than dropping the rest of the stream.

The Agent uses a SQLite WAL outbox at `%LOCALAPPDATA%/RpaAgent/spool/agent.sqlite3` for logs and completion records. It replays pending records with their original event IDs and lease metadata after restart/network recovery, and removes only server-acknowledged events. On Windows each workflow process is assigned to a Job Object configured with `KILL_ON_JOB_CLOSE`; timeout, cancellation, lease loss, Agent shutdown, or crash cleans up its child process tree.

The desktop app's **运行历史** page shows a full-width execution table for the bound Agent. Selecting a row opens a right-side detail drawer with execution snapshots, failure information, and paginated platform/process logs. History includes queued executions assigned through their plans as well as claimed executions.

## Build and publish Windows installers

Build the signed/unsigned local bundles from the repository root:

```powershell
Set-Location apps/desktop-agent
bun run tauri build
```

This produces NSIS EXE and MSI installers under `apps/desktop-agent/src-tauri/target/release/bundle/`. Configure the same Nacos bootstrap variables used by the API (`NACOS_SERVER_ADDRESSES`, `NACOS_NAMESPACE`, `NACOS_GROUP`, `NACOS_DATA_ID`, plus optional Nacos credentials), then publish both installers:

```powershell
python apps/desktop-agent/scripts/publish-cos.py
```

The script reads the API's Nacos COS settings and uploads to `<artifact_prefix>/desktop-agent/<version>/<sha256>/`. By default it publishes NSIS and MSI and writes `desktop-agent/latest.json` only after every selected format uploads successfully. Use `--formats nsis` to publish only the EXE; the latest manifest lists only the formats available for that release. `--version` and `--bundle-dir` can override the Cargo version and bundle directory. Never put COS credentials in the command line or source tree.

Remaining execution hardening includes native browser discovery/spec generation, richer JSON Schema result validation, and release updater/signing. Workflow start requires `uv` to be installed or supplied via `RPA_AGENT_UV`; `uv` downloads the manifest's Python runtime into its managed cache.

## Prerequisites

- Rust stable with the MSVC Windows target and Visual Studio C++ build tools.
- Node.js 20+ and Bun.
- Microsoft Edge WebView2 Runtime.

## Development

From `apps/desktop-agent`:

```powershell
bun install
bun run tauri dev
```

The Tauri window hides to the system tray when closed. The Vite development UI is served on `http://127.0.0.1:1420/`.

## Validation

```powershell
bun run build
cargo check --manifest-path src-tauri/Cargo.toml
cargo test --manifest-path src-tauri/Cargo.toml
```

The release bundle targets NSIS and MSI. Production signing and updater endpoint/public-key configuration remain release prerequisites.


## 修改设备配置与重新绑定

在设置 → 设备信息点击“修改配置 / 重新绑定”，修改中心地址或 Agent 名称并输入 Web 机器人管理生成的新绑定码。Web 撤销旧机器人后，桌面显示已撤销并直接提供重新绑定表单；成功后 ID 自动更新。领取或执行任务期间禁止重新绑定，失败保留原配置。旧机器人历史记录和计划仍绑定原 ID，需在 Web 核对新设备的任务安排。


## 同步应用图标

计算机自动化图标的规范 PNG/ICO/SVG 保存在 `../assets/branding/`。从仓库根目录执行 `powershell -NoProfile -File apps/desktop-agent/scripts/generate-icon.ps1`，同步桌面、Windows 图标和 Web 公共素材；执行 `powershell -NoProfile -File apps/desktop-agent/scripts/verify-icon.ps1` 检查素材一致性、全部 ICO 尺寸的透明边角和页面引用。外部自定义素材可通过 `-SourceDirectory` 指定。修改素材后重新运行 Tauri 构建，以更新 EXE、窗口、托盘及安装包。

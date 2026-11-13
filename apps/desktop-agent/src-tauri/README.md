# Tauri/Rust Agent

The Tauri 2 application is the target desktop shell and Agent management core. Python remains the workflow runtime only. This migration slice provides the React status/bind/settings UI, Rust status DTO, credential persistence through the Windows credential store, center bind request, five-second heartbeat, tray menu, close-to-tray behavior, current-user logon startup with an in-process watchdog restart, guarded idle-cache cleanup, and log-directory opening.

Task claim and execution, lease renewal/cancellation, package and Excel input handling, uv/runtime installation, process Job Objects, durable log/completion spool, and signed updater are not yet migrated. The Rust heartbeat intentionally does not claim jobs before the executor is available.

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

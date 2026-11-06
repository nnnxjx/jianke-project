# UI-less RPA local execution service

The local service runs in the logged-in Windows user's interactive session. It uses the center platform for machine binding, heartbeats, task claims, logs and results. Its diagnostic HTTP API binds only to `127.0.0.1:8765`.

Process exit code determines normal execution status (0 succeeds, nonzero fails); cancellation/lease/infra failures take precedence. Logs are always captured. Business output is opt-in via manifest outputs.enabled:true; absent/false requires neither Schema nor result file and leaves outputSnapshot null. Enabled collection requires a valid object result; valid output from a failed process is retained for diagnostics while the execution remains failed.

## Install

Install the service in the dedicated Windows execution user's Python environment:

```powershell
python -m pip install .\apps\desktop-agent
```

For development from the repository root:

```powershell
python -m pip install -e apps/desktop-agent
```

The editable-install command was verified in this checkout and creates the `rpa-agent` command.

## Bind and run

Generate a one-time bind code in the center platform's Agent page, then run:

```powershell
rpa-agent bind --url https://rpa.example.com --code <one-time-code> --name <machine-name>
rpa-agent run
```

The returned machine token is stored using Windows DPAPI for the current user. The bind command prints the machine ID and name, never the token.

The service exposes local read-only health/status endpoints:

```text
http://127.0.0.1:8765/health
http://127.0.0.1:8765/status
```

Status and current-user logon startup:

```powershell
rpa-agent status
rpa-agent install-autostart
rpa-agent remove-autostart
```

`status` distinguishes stored binding from a running local service and the center-reported agent status. Logon startup uses the current Windows user Run key so visible browser automation remains in that user's interactive session; it is not registered as a Session 0 Windows service.

When using the editable install from the monorepo root, `rpa-agent run` prioritizes the Agent's own module directory so a root-level runtime data folder named `spool/` cannot shadow the Agent's `spool.py` module.

## Verified integration

On 2026-11-02 the opt-in API test `apps/api/tests/integration/test_agent_cos_live.py` passed using Nacos-configured MySQL and COS, real DPAPI credential storage, real uv venv preparation and the normal local-service runner. It verified the package and runtime-file COS round trips, streamed stdout/stderr in MySQL, execution output and completion retry. The center HTTP API ran locally from this checkout; deployed ingress and actual browser automation were not part of that test. See the Nacos runbook for repeatable commands and the machine-readable report under `artifacts/live-agent-20261102/`.



## Agent 在线状态与租约恢复（2026-11-04）

Agent 默认每 5 秒在 run_cycle 起始处向中心发送心跳。`agent_device.status` 是最后一次上报状态，不代表实时在线；有效在线以 `last_seen_at` 距服务端 UTC 当前时间不超过 30 秒计算。Agent 列表 API 返回过期 ONLINE 为 OFFLINE，领取接口也必须拒绝过期心跳，避免孤儿 Agent 接新任务。Web Agent 页面每 5 秒刷新机器列表。

`rpa-agent run` 是当前登录 Windows 用户交互会话中的前台常驻进程，以支持可见浏览器自动化；不是 Session 0 服务。`rpa-agent install-autostart` 注册当前用户登录时启动，需用户登录才能启动可见浏览器；它不是进程崩溃即重启的 watchdog。用户登出、关机或进程退出后停止心跳。

Agent claim 成功即进入 `RUNNING`；已领取租约过期转 `FAILED/AGENT_LEASE_EXPIRED`，不重新排队、不自动重领。只有未领取的 `QUEUED` 执行可以再次 claim。claim 和回收写 `PLATFORM` 日志。

Windows 关闭进程后的自动恢复当前通过用户登录自启和中心租约安全回收实现；进程崩溃且用户仍登录时的即时重启需 Windows Task Scheduler 监控任务或后续 supervisor/watchdog 能力。

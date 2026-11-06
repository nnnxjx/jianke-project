"""Command-line interface for the UI-less per-machine RPA service."""
from __future__ import annotations

import argparse
import hashlib
import os
import json
import platform
import subprocess
import sys
import threading
import uuid


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='rpa-agent')
    commands = parser.add_subparsers(dest='command', required=True)

    bind = commands.add_parser('bind', help='exchange a one-time center bind code')
    bind.add_argument('--url', required=True)
    bind.add_argument('--code', required=True)
    bind.add_argument('--name', required=True)
    bind.add_argument('--home')

    run = commands.add_parser('run', help='run the local API and task supervisor')
    run.add_argument('--home')

    status = commands.add_parser('status', help='show local binding and execution status')
    status.add_argument('--home')

    install = commands.add_parser('install-autostart', help='start the service when the current user logs in')
    install.add_argument('--home')
    install.add_argument('--python', default=sys.executable)

    remove = commands.add_parser('remove-autostart', help='remove current-user logon startup')
    remove.add_argument('--home')
    return parser


def quote_autostart_command(python_path: str, home: str) -> str:
    return subprocess.list2cmdline([python_path, '-m', 'agent_service_cli', 'run', '--home', home])


def resolve_autostart_python(python_path: str) -> str:
    executable = os.path.abspath(python_path.strip())
    if os.name == 'nt' and os.path.basename(executable).lower() == 'python.exe':
        windowless = os.path.join(os.path.dirname(executable), 'pythonw.exe')
        if os.path.isfile(windowless):
            return windowless
    return executable


_RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
_RUN_VALUE = 'RpaAgent'


def _prioritize_agent_module_directory() -> None:
    # The repository root may contain a runtime-data directory named `spool`;
    # keep it from shadowing the agent's sibling spool.py under editable installs.
    module_directory = os.path.dirname(os.path.abspath(__file__))
    if not sys.path or os.path.normcase(os.path.abspath(sys.path[0])) != os.path.normcase(module_directory):
        sys.path.insert(0, module_directory)


def _registry(registry=None):
    if registry is not None:
        return registry
    if os.name != 'nt':
        raise RuntimeError('WINDOWS_AUTOSTART_UNAVAILABLE')
    import winreg
    return winreg


def install_autostart(python_path: str, home: str, *, registry=None) -> str:
    registry = _registry(registry)
    command = quote_autostart_command(resolve_autostart_python(python_path), home)
    key = registry.CreateKeyEx(registry.HKEY_CURRENT_USER, _RUN_KEY, 0, registry.KEY_SET_VALUE)
    try:
        registry.SetValueEx(key, _RUN_VALUE, 0, registry.REG_SZ, command)
    finally:
        registry.CloseKey(key)
    return command


def remove_autostart(*, registry=None) -> None:
    registry = _registry(registry)
    try:
        key = registry.OpenKey(registry.HKEY_CURRENT_USER, _RUN_KEY, 0, registry.KEY_SET_VALUE)
    except FileNotFoundError:
        return
    try:
        try:
            registry.DeleteValue(key, _RUN_VALUE)
        except FileNotFoundError:
            pass
    finally:
        registry.CloseKey(key)


def machine_fingerprint(paths) -> str:
    path = paths.config / 'machine.fingerprint'
    if path.exists():
        return path.read_text(encoding='ascii').strip()
    value = hashlib.sha256(f"{platform.node()}:{uuid.uuid4().hex}".encode()).hexdigest()
    paths.config.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding='ascii')
    return value


def _machine_capabilities():
    from browser_manager import discover_browsers
    interactive = True
    if os.name == 'nt':
        import ctypes
        session_id = ctypes.c_ulong()
        interactive = bool(ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session_id)) and session_id.value != 0)
    browsers = {
        item.type: {'version': item.version, 'path': str(item.executable_path), 'protocols': list(item.protocols)}
        for item in discover_browsers()
    }
    return {'interactiveSession': interactive}, browsers


def run_service(paths, *, credential_store_factory=None, center_factory=None, runner_factory=None, stop_event=None, local_api_port=None, poll_seconds=5.0) -> None:
    _prioritize_agent_module_directory()
    import uvicorn
    from agent_client import AgentHttpClient, AgentHttpConfig
    from agent_runtime import LocalAgentRunner
    from agent_service import InstanceAlreadyRunning, SingleInstanceLock
    from agent_supervisor import AgentSupervisor, SupervisorConfig
    from browser_manager import BrowserManager
    from credential_store import CredentialStore
    from env_manager import EnvironmentManager
    from local_api import LOCAL_API_HOST, LOCAL_API_PORT, create_local_app

    paths.ensure()
    store = (credential_store_factory or CredentialStore)(paths.config / 'credentials.bin')
    credentials = store.load()
    if credentials is None:
        raise RuntimeError('AGENT_NOT_BOUND')
    center = center_factory(credentials) if center_factory else AgentHttpClient(AgentHttpConfig(credentials.base_url))
    capabilities, browsers = _machine_capabilities()
    supervisor_config = SupervisorConfig.from_credentials(
        credentials,
        interactive_session=capabilities['interactiveSession'],
        browsers=browsers,
        work_root=paths.work,
        spool_root=paths.spool,
    )
    runner = runner_factory(center, paths) if runner_factory else LocalAgentRunner(center, EnvironmentManager(paths.root / 'runtime'), BrowserManager())
    supervisor = AgentSupervisor(center, runner, supervisor_config)

    def bind_handler(_payload):
        raise ValueError('AGENT_ALREADY_BOUND')

    app = create_local_app(lambda: supervisor.status, bind_handler)
    server = uvicorn.Server(uvicorn.Config(app, host=LOCAL_API_HOST, port=local_api_port or LOCAL_API_PORT, log_level='warning'))
    server_thread = threading.Thread(target=server.run, name='rpa-local-api', daemon=True)
    supervisor_thread = None
    lock = SingleInstanceLock(paths.lock_file)
    try:
        lock.acquire()
    except InstanceAlreadyRunning:
        raise
    try:
        server_thread.start()
        deadline = __import__('time').monotonic() + 5
        while not server.started and server_thread.is_alive() and __import__('time').monotonic() < deadline:
            __import__('time').sleep(0.02)
        if not server.started:
            raise RuntimeError('LOCAL_API_START_FAILED')
        supervisor_thread = threading.Thread(target=supervisor.run_forever, kwargs={'poll_seconds': poll_seconds}, name='rpa-supervisor', daemon=True)
        supervisor_thread.start()
        if stop_event is not None:
            while not stop_event.wait(0.1) and server_thread.is_alive():
                pass
            supervisor.stop()
        else:
            try:
                supervisor_thread.join()
            except KeyboardInterrupt:
                supervisor.stop()
    finally:
        supervisor.stop()
        if supervisor_thread and supervisor_thread.is_alive():
            supervisor_thread.join(timeout=3)
        server.should_exit = True
        if server_thread.is_alive():
            server_thread.join(timeout=5)
        lock.release()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _dispatch(args)
    except Exception as exc:
        value = str(exc)
        code = value if value and value.replace('_', '').isalnum() and value.upper() == value else 'AGENT_SERVICE_FAILED'
        print(json.dumps({'code': code}, ensure_ascii=False), file=sys.stderr)
        return 2


def _dispatch(args) -> int:
    from agent_service import AgentServicePaths
    from credential_store import CredentialStore

    paths = AgentServicePaths.from_root(args.home) if args.home else AgentServicePaths.default()
    store = CredentialStore(paths.config / 'credentials.bin')
    if args.command == 'status':
        credentials = store.load()
        result = {'bindingStatus': 'UNBOUND', 'serviceStatus': 'STOPPED', 'agentStatus': 'UNBOUND', 'executionStatus': 'IDLE', 'agentId': None}
        if credentials:
            result.update({'bindingStatus': 'BOUND', 'agentStatus': 'OFFLINE', 'agentId': credentials.agent_id, 'name': credentials.name, 'centerUrl': credentials.base_url})
            from urllib.request import urlopen
            try:
                with urlopen('http://127.0.0.1:8765/status', timeout=0.5) as response:
                    local_status = json.loads(response.read().decode('utf-8'))
                result.update(local_status)
                result['serviceStatus'] = 'RUNNING'
            except Exception:
                pass
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.command == 'bind':
        from agent_client import AgentHttpClient, AgentHttpConfig
        from agent_service import bind_machine
        paths.ensure()
        capabilities, browsers = _machine_capabilities()
        result = bind_machine(
            AgentHttpClient(AgentHttpConfig(args.url)), store,
            base_url=args.url.rstrip('/'), code=args.code, name=args.name,
            fingerprint=machine_fingerprint(paths),
            capabilities=capabilities, browsers=browsers,
        )
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.command == 'run':
        run_service(paths)
        return 0
    if args.command == 'install-autostart':
        paths.ensure()
        command = install_autostart(args.python, str(paths.root))
        print(json.dumps({'installed': True, 'command': command}, ensure_ascii=False))
        return 0
    if args.command == 'remove-autostart':
        remove_autostart()
        print(json.dumps({'installed': False}, ensure_ascii=False))
        return 0
    return 2


if __name__ == '__main__':
    raise SystemExit(main())

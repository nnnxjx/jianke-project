import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
from urllib.request import urlopen

from agent_service_cli import build_parser, install_autostart, main, quote_autostart_command, remove_autostart, resolve_autostart_python, run_service


def test_service_cli_exposes_bind_run_and_status_commands():
    parser = build_parser()
    assert parser.parse_args(['bind', '--url', 'https://platform.test', '--code', 'ABC', '--name', 'worker']).command == 'bind'
    assert parser.parse_args(['run']).command == 'run'
    assert parser.parse_args(['status']).command == 'status'
    assert parser.parse_args(['install-autostart', '--python', 'python.exe']).command == 'install-autostart'
    assert parser.parse_args(['remove-autostart']).command == 'remove-autostart'


def test_agent_modules_win_over_repository_spool_data_directory(tmp_path):
    repository_spool = tmp_path / 'spool'
    repository_spool.mkdir()
    (repository_spool / 'runtime-data.txt').write_text('data', encoding='utf-8')
    agent_directory = Path(__file__).resolve().parents[1]
    probe = "from agent_service_cli import _prioritize_agent_module_directory; _prioritize_agent_module_directory(); import spool; print(spool.__file__); from spool import DurableLogQueue; print(DurableLogQueue.__name__)"
    result = subprocess.run([sys.executable, '-c', probe], cwd=tmp_path,
        env={**os.environ, 'PYTHONPATH': str(agent_directory), 'PYTHONIOENCODING': 'utf-8'},
        capture_output=True, text=True, encoding='utf-8', timeout=10)
    assert result.returncode == 0, result.stderr
    assert str(agent_directory / 'spool.py') in result.stdout
    assert 'DurableLogQueue' in result.stdout


def test_autostart_command_quotes_python_and_module_paths():
    value = quote_autostart_command(r'C:\Program Files\Python\python.exe', r'D:\RPA Agent\apps\desktop-agent')
    assert value == '"C:\\Program Files\\Python\\python.exe" -m agent_service_cli run --home "D:\\RPA Agent\\apps\\desktop-agent"'


def test_autostart_prefers_pythonw_when_the_sibling_launcher_exists(tmp_path):
    python = tmp_path / 'python.exe'
    python.write_text('', encoding='utf-8')
    pythonw = tmp_path / 'pythonw.exe'
    pythonw.write_text('', encoding='utf-8')
    assert resolve_autostart_python(str(python)) == str(pythonw)


def test_current_user_autostart_can_be_installed_and_removed_with_registry_adapter():
    class Registry:
        HKEY_CURRENT_USER = 'HKCU'
        KEY_SET_VALUE = 2
        KEY_QUERY_VALUE = 1
        REG_SZ = 1
        def __init__(self): self.values = {}
        def CreateKeyEx(self, root, path, reserved, access): return (root, path)
        def OpenKey(self, root, path, reserved, access): return (root, path)
        def SetValueEx(self, key, name, reserved, kind, value): self.values[(key, name)] = (kind, value)
        def DeleteValue(self, key, name): self.values.pop((key, name), None)
        def CloseKey(self, key): pass

    registry = Registry()
    command = install_autostart(r' C:\Program Files\Python\python.exe ', r'D:\RPA Agent', registry=registry)
    key = ('HKCU', r'Software\Microsoft\Windows\CurrentVersion\Run')
    assert registry.values[(key, 'RpaAgent')][1] == command
    remove_autostart(registry=registry)
    assert (key, 'RpaAgent') not in registry.values


def test_status_command_reports_unbound_without_exposing_credentials(tmp_path, capsys):
    assert main(['status', '--home', str(tmp_path)]) == 0
    output = capsys.readouterr().out
    assert '"bindingStatus": "UNBOUND"' in output
    assert '"serviceStatus": "STOPPED"' in output


def test_status_distinguishes_saved_binding_from_stopped_service(tmp_path, monkeypatch, capsys):
    import credential_store
    from credential_store import AgentCredentials

    class BoundStore:
        def __init__(self, path): pass
        def load(self): return AgentCredentials('https://center', 'agent-4', 'secret', 'worker-4', 'fp-4')

    monkeypatch.setattr(credential_store, 'CredentialStore', BoundStore)
    assert main(['status', '--home', str(tmp_path)]) == 0
    output = capsys.readouterr().out
    assert '"bindingStatus": "BOUND"' in output
    assert '"serviceStatus": "STOPPED"' in output
    assert '"agentStatus": "OFFLINE"' in output
    assert 'secret' not in output


def test_run_command_reports_unbound_machine_without_starting_server(tmp_path, capsys):
    assert main(['run', '--home', str(tmp_path)]) == 2
    assert 'AGENT_NOT_BOUND' in capsys.readouterr().err


def test_bind_command_exchanges_code_saves_credentials_and_never_prints_token(tmp_path, monkeypatch, capsys):
    import agent_client
    import credential_store

    saved = {}

    class FakeStore:
        def __init__(self, path): self.path = path
        def save(self, value): saved['credentials'] = value

    class FakeClient:
        def __init__(self, config): saved['url'] = config.base_url
        def bind(self, **kwargs): saved['request'] = kwargs; return {'agentId': 'agent-3', 'token': 'do-not-print'}

    monkeypatch.setattr(credential_store, 'CredentialStore', FakeStore)
    monkeypatch.setattr(agent_client, 'AgentHttpClient', FakeClient)
    monkeypatch.setattr('agent_service_cli._machine_capabilities', lambda: ({'interactiveSession': True}, {'chrome': {'version': 'stable'}}))
    monkeypatch.setattr('agent_service_cli.machine_fingerprint', lambda paths: 'fingerprint-3')
    assert main(['bind', '--url', 'https://center.test/', '--code', 'ONCE', '--name', 'worker-3', '--home', str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert 'agent-3' in out
    assert 'do-not-print' not in out
    assert saved['url'] == 'https://center.test/'
    assert saved['credentials'].token == 'do-not-print'


def test_run_service_hosts_loopback_api_and_continues_center_heartbeat(tmp_path):
    from agent_service import AgentServicePaths
    from credential_store import AgentCredentials

    class Store:
        def __init__(self, path): pass
        def load(self): return AgentCredentials('https://center.test', 'agent-live', 'token', 'worker-live', 'fp')

    class Center:
        def __init__(self): self.heartbeats = 0
        def heartbeat(self, *args, **kwargs): self.heartbeats += 1
        def claim(self, agent_id): return None

    class Runner:
        pass

    center = Center()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    stop = threading.Event()
    errors = []

    def serve():
        try:
            run_service(paths=AgentServicePaths.from_root(tmp_path), credential_store_factory=Store, center_factory=lambda credentials: center, runner_factory=lambda center, paths: Runner(), stop_event=stop, local_api_port=port, poll_seconds=0.05)
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    health = None
    while time.monotonic() < deadline:
        try:
            with urlopen(f'http://127.0.0.1:{port}/health', timeout=0.2) as response:
                health = json.loads(response.read().decode())
            if health.get('agentStatus') == 'ONLINE':
                break
        except Exception:
            time.sleep(0.05)
    assert health == {'status': 'ok', 'agentStatus': 'ONLINE', 'executionStatus': 'IDLE'}
    assert center.heartbeats >= 1
    stop.set()
    thread.join(timeout=3)
    assert not thread.is_alive()
    assert errors == []

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
from urllib.request import urlopen
from zipfile import ZipFile

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

AGENT_ROOT = Path(__file__).resolve().parents[3] / 'desktop-agent'
sys.path.insert(0, str(AGENT_ROOT))

from agent_client import AgentHttpClient, AgentHttpConfig
from agent_runtime import LocalAgentRunner
from agent_service import AgentServicePaths
from agent_service_cli import run_service
from agent_supervisor import AgentSupervisor
from env_manager import EnvironmentManager
from credential_store import AgentCredentials
from app.main import create_app
from app.otp.repository import OtpRepository
from app.otp.schema import metadata as otp_metadata
from app.rpa_platform.repository import RpaPlatformRepository
from app.rpa_platform.schema import metadata as rpa_metadata


class StubCredentialStore:
    def __init__(self, path): pass
    def load(self): return self.credentials


class InlineEnvironmentManager:
    def __init__(self, root): self.root = Path(root)
    def paths(self, spec):
        base = self.root / spec.process_id / spec.version_id
        return base / 'package', base / 'venv'
    def prepare(self, spec, package_dir=None):
        Path(package_dir).mkdir(parents=True, exist_ok=True)
        return self.root / 'python', True
    def python_path(self, venv): return Path(sys.executable)


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def wait_json(url, predicate, timeout=10):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=0.3) as response:
                last = json.loads(response.read().decode())
            if predicate(last): return last
        except Exception:
            pass
        time.sleep(0.05)
    raise AssertionError(f'timed out waiting for {url}; last response={last}')


def test_web_plan_runs_through_local_service_and_returns_logs_and_result(tmp_path, monkeypatch):
    monkeypatch.setenv('RPA_OBJECT_STORAGE_ROOT', str(tmp_path / 'objects'))
    engine = create_engine('sqlite+pysqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    otp_metadata.create_all(engine)
    rpa_metadata.create_all(engine)
    repository = RpaPlatformRepository(engine)
    app = create_app(OtpRepository(engine), rpa_repository=repository)
    client = TestClient(app)

    archive = io.BytesIO()
    with ZipFile(archive, 'w') as package:
        package.writestr('rpa.yaml', 'code: e2e-smoke\nversion: 1.0.0\nname: E2E\nruntime:\n  python: "3.12"\n  entrypoint: src/main.py\n  lockfile: requirements.lock\noutputs:\n  enabled: true\n  resultSchema: schemas/result.json\n')
        package.writestr('requirements.lock', '')
        package.writestr('src/main.py', "import json,os; print('e2e-log', flush=True); json.dump({'ok': json.load(open(os.environ['RPA_INPUT_FILE']))['value']}, open(os.environ['RPA_OUTPUT_FILE'],'w'))")
        package.writestr('schemas/result.json', '{"type":"object","required":["ok"]}')
    created = client.post('/api/v1/processes/with-version', params={'username': 'e2e'}, files={'package': ('e2e.zip', archive.getvalue(), 'application/zip')})
    assert created.status_code == 201
    process_id = created.json()['process']['id']
    bind_code = client.post('/api/v1/agents/bind-codes', params={'username': 'e2e'}).json()['code']
    bound = client.post('/api/v1/agents/bind/complete', json={'code': bind_code, 'name': 'e2e-worker', 'fingerprint': 'e2e-fingerprint'}).json()
    plan = client.post('/api/v1/task-plans', params={'username': 'e2e'}, json={'processId': process_id, 'agentId': bound['agentId'], 'name': 'run e2e', 'triggerType': 'IMMEDIATE', 'parameters': {'value': 42}}).json()

    center_port = free_port()
    import uvicorn
    center_server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=center_port, log_level='error'))
    center_thread = threading.Thread(target=center_server.run, daemon=True)
    center_thread.start()
    assert wait_json(f'http://127.0.0.1:{center_port}/health', lambda row: row.get('status') == 'ok')

    StubCredentialStore.credentials = AgentCredentials(f'http://127.0.0.1:{center_port}', bound['agentId'], bound['token'], 'e2e-worker', 'e2e-fingerprint')
    local_port = free_port()
    stop = threading.Event()
    failures = []
    center_factory = lambda credentials: AgentHttpClient(AgentHttpConfig(credentials.base_url))
    runner_factory = lambda remote, paths: LocalAgentRunner(remote, InlineEnvironmentManager(paths.root / 'runtime'))
    service_thread = threading.Thread(target=lambda: _run_service(AgentServicePaths.from_root(tmp_path / 'agent'), StubCredentialStore, center_factory, runner_factory, stop, local_port, failures), daemon=True)
    service_thread.start()
    try:
        status = wait_json(f'http://127.0.0.1:{local_port}/status', lambda row: row.get('agentStatus') == 'ONLINE' and row.get('executionStatus') == 'IDLE')
        assert status['agentId'] == bound['agentId']
        execution_id = plan['executionId']
        wait_json(f'http://127.0.0.1:{center_port}/api/v1/executions/{execution_id}', lambda row: row.get('status') == 'SUCCEEDED')
        logs = wait_json(f'http://127.0.0.1:{center_port}/api/v1/executions/{execution_id}/logs?logSource=PROCESS', lambda row: any(item['message'] == 'e2e-log' for item in row['items']))
        assert any(item['message'] == 'e2e-log' for item in logs['items'])
        assert client.get(f'/api/v1/executions/{execution_id}').json()['outputSnapshot'] == {'ok': 42}
        assert failures == []
    finally:
        stop.set()
        service_thread.join(timeout=5)
        center_server.should_exit = True
        center_thread.join(timeout=5)
        engine.dispose()


def _run_service(paths, store_factory, center_factory, runner_factory, stop, port, failures):
    try:
        run_service(paths, credential_store_factory=store_factory, center_factory=center_factory, runner_factory=runner_factory, stop_event=stop, local_api_port=port, poll_seconds=0.05)
    except Exception as exc:
        failures.append(exc)

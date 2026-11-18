"""Opt-in real Nacos/MySQL/COS + local service execution round trip."""
from dataclasses import replace
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
from uuid import uuid4
from zipfile import ZipFile

import pytest
import requests
from sqlalchemy import create_engine, delete, select, text
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'desktop-agent'))
from agent_client import AgentHttpClient, AgentHttpConfig
from agent_service import AgentServicePaths, bind_machine
from agent_service_cli import run_service
from credential_store import CredentialStore
from spool import DurableLogQueue
from app.db import runtime_settings
from app.main import create_app
from app.otp.repository import OtpRepository
from app.rpa_platform.repository import RpaPlatformRepository
from app.rpa_platform.schema import (
    agent_bind_code, agent_device, audit_event, execution_artifact, execution_log,
    process, process_version, task_execution, task_plan,
)
from app.rpa_platform.storage import CosObjectStorage

LIVE = (os.getenv('RPA_CONFIG_SOURCE') == 'nacos'
        and os.getenv('RPA_RUN_MYSQL_LIVE') == '1'
        and os.getenv('RPA_RUN_AGENT_COS_LIVE') == '1')
pytestmark = pytest.mark.skipif(not LIVE, reason='explicit Nacos/MySQL/COS live flags required')


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def wait_for(url, predicate, timeout=90):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        response = requests.get(url, timeout=5)
        response.raise_for_status()
        last = response.json()
        if predicate(last):
            return last
        if last.get('status') == 'FAILED':
            raise AssertionError('LIVE_EXECUTION_FAILED:' + str(last.get('errorCode')))
        time.sleep(0.2)
    raise AssertionError('LIVE_WAIT_TIMEOUT: ' + str(last.get('status', last.get('lastError'))))


@pytest.mark.parametrize('results_enabled', [False, True])
def test_nacos_mysql_cos_local_service_round_trip(tmp_path, results_enabled):
    if os.name != 'nt':
        pytest.skip('Windows DPAPI/interactive service acceptance requires Windows')
    settings = runtime_settings()
    assert settings.storage_provider == 'cos'
    assert not settings.storage_secret_id.startswith('MOCK')
    engine = create_engine(settings.database_url, pool_pre_ping=True, connect_args={'connect_timeout': 8})
    with engine.connect() as conn:
        assert conn.execute(text('SELECT DATABASE()')).scalar() == settings.mysql_database
        # The current claim compatibility path may accept legacy/unassigned tasks.
        # Do not let this live smoke test claim an unrelated queued task.
        assert conn.execute(select(task_execution.c.id).where(task_execution.c.status == 'QUEUED')).first() is None, 'LIVE_QUEUE_NOT_EMPTY'
    store = CosObjectStorage(secret_id=settings.storage_secret_id, secret_key=settings.storage_secret_key,
                             region=settings.storage_region, bucket=settings.storage_bucket, endpoint=settings.storage_endpoint)
    repo = OtpRepository(engine)
    repo.runtime_settings = replace(settings, scheduler_enabled=False)
    app = create_app(repo, rpa_repository=RpaPlatformRepository(engine))
    center_port, local_port = free_port(), free_port()
    base = f'http://127.0.0.1:{center_port}'
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=center_port, log_level='error', ws='none'))
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()
    deadline = time.monotonic() + 10
    while not server.started and server_thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert server.started
    run_id = 'live-' + uuid4().hex[:16]
    headers = {'username': run_id}
    process_id = plan_id = execution_id = agent_id = bind_id = None
    artifact_key = None
    object_keys = []
    failures = []
    stop = threading.Event()
    service_thread = None
    report = {'runId': run_id, 'mysqlDatabase': settings.mysql_database, 'cosBucket': settings.storage_bucket,
              'center': 'local HTTP process using current checkout', 'scheduler': 'disabled only for test API instance',
              'browserAutomation': 'not exercised'}

    def post(path, **kwargs):
        response = requests.post(base + path, timeout=30, **kwargs)
        assert response.ok, f'{path}: HTTP {response.status_code}: {response.text[:300]}'
        return response.json()

    def serve():
        try:
            run_service(paths, stop_event=stop, local_api_port=local_port, poll_seconds=0.5)
        except Exception as exc:
            failures.append(type(exc).__name__)

    try:
        package_stream = io.BytesIO()
        manifest = f'code: {run_id}\nname: Live smoke\nversion: 1.0.0\nruntime:\n  python: "{sys.version_info.major}.{sys.version_info.minor}"\n  entrypoint: src/main.py\n  lockfile: requirements.lock\noutputs:\n  enabled: true\n  resultSchema: schemas/result.json\n'
        script = "import json,os,sys,time\nprint('live-start', flush=True)\ntime.sleep(2)\nprint('live-stderr', file=sys.stderr, flush=True)\ndata=json.load(open(os.environ['RPA_INPUT_FILE'],encoding='utf-8'))\njson.dump({'ok':True,'value':data['value'],'isolatedVenv':sys.prefix!=sys.base_prefix},open(os.environ['RPA_OUTPUT_FILE'],'w',encoding='utf-8'))\nprint('live-end', flush=True)\n"
        if not results_enabled:
            # Default mode intentionally has no Schema and no output file.
            manifest = manifest[:manifest.index('outputs:')]
            script = "import sys,time\nprint('live-start',flush=True)\ntime.sleep(2)\nprint('live-stderr',file=sys.stderr,flush=True)\nprint('live-end',flush=True)\n"
        with ZipFile(package_stream, 'w') as package:
            package.writestr('rpa.yaml', manifest)
            package.writestr('requirements.lock', '')
            if results_enabled:
                package.writestr('schemas/result.json', '{"type":"object","required":["ok","value","isolatedVenv"]}')
            package.writestr('src/main.py', script)
        raw = package_stream.getvalue()
        created = post('/api/v1/processes/with-version', params=headers, files={'package': ('live.zip', raw, 'application/zip')})
        process_id = created['process']['id']
        artifact_key = created['version']['artifactKey']
        object_keys.append(artifact_key)
        assert store.get(artifact_key) == raw
        report['packageCosRoundTrip'] = True
        report['packageSha256'] = hashlib.sha256(raw).hexdigest()
        bind = post('/api/v1/agents/bind-codes', params=headers)
        bind_id = bind['id']
        paths = AgentServicePaths.from_root(tmp_path / 'machine')
        paths.ensure()
        credentials = CredentialStore(paths.config / 'credentials.bin')
        bound = bind_machine(AgentHttpClient(AgentHttpConfig(base)), credentials, base_url=base, code=bind['code'],
                             name=run_id, fingerprint=run_id, capabilities={'interactiveSession': True})
        agent_id = bound['agentId']
        saved = credentials.load()
        assert saved.token.encode() not in credentials.path.read_bytes()
        report['dpapiBinding'] = True
        plan = post('/api/v1/task-plans', params=headers, json={'processId': process_id, 'agentId': agent_id,
                    'name': run_id, 'triggerType': 'IMMEDIATE', 'parameters': {'value': 42}})
        plan_id, execution_id = plan['id'], plan['executionId']
        service_thread = threading.Thread(target=serve, daemon=True)
        service_thread.start()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                health = requests.get(f'http://127.0.0.1:{local_port}/health', timeout=1)
                if health.ok and health.json()['agentStatus'] == 'ONLINE':
                    break
            except requests.RequestException:
                pass
            time.sleep(0.1)
        execution_url = base + f'/api/v1/executions/{execution_id}'
        # Collect evidence that first stdout arrives before execution ends.
        logs_url = execution_url + '/logs?logSource=PROCESS'
        wait_for(logs_url, lambda data: any(x['message'] == 'live-start' for x in data['items']))
        running = requests.get(execution_url, timeout=5).json()
        report['firstLogExecutionStatus'] = running['status']
        result = wait_for(execution_url, lambda row: row['status'] == 'SUCCEEDED')
        expected_output = {'ok': True, 'value': 42, 'isolatedVenv': True} if results_enabled else None
        assert result['outputSnapshot'] == expected_output
        logs = requests.get(logs_url, timeout=5).json()['items']
        assert {r['message'] for r in logs} >= {'live-start', 'live-stderr', 'live-end'}
        assert not failures
        report.update(executionId=execution_id, agentId=agent_id, status=result['status'], output=result['outputSnapshot'],
                      processMessages=[r['message'] for r in logs], realUvVenv=True, resultEnabled=results_enabled)
        with engine.connect() as conn:
            assert conn.execute(select(task_execution.c.status).where(task_execution.c.id == execution_id)).scalar() == 'SUCCEEDED'
            assert conn.execute(select(execution_log.c.seq).where(execution_log.c.execution_id == execution_id)).first()
        local_queue = DurableLogQueue(paths.spool / 'logs.sqlite3')
        deadline = time.monotonic() + 5
        while local_queue.pending_completions() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert local_queue.pending(execution_id) == []
        assert local_queue.pending_completions() == []
        report['outboxDrained'] = True
        # Separate manual execution gives a live lease for attachment APIs, no RPA side effects.
        stop.set()
        service_thread.join(timeout=10)
        assert not service_thread.is_alive()
        second = post('/api/v1/task-plans', params=headers, json={'processId': process_id, 'agentId': agent_id,
                      'name': run_id + '-attachment', 'triggerType': 'IMMEDIATE', 'parameters': {}})
        report['attachmentPlanId'] = second['id']
        report['attachmentExecutionId'] = second['executionId']
        remote = AgentHttpClient(AgentHttpConfig(base))
        claim = remote.claim(agent_id)
        assert claim and claim['execution']['id'] == second['executionId']
        payload_file = tmp_path / 'result.json'
        payload_file.write_text('{"liveArtifact":true}', encoding='utf-8')
        uploaded = remote.upload_artifact(second['executionId'], agent_id, claim['lease'], 'RESULT_FILE', str(payload_file))
        with engine.connect() as conn:
            key = conn.execute(select(execution_artifact.c.object_key).where(execution_artifact.c.id == uploaded['id'])).scalar_one()
        object_keys.append(key)
        assert store.get(key) == payload_file.read_bytes()
        remote.complete(second['executionId'], claim['lease'], {'status': 'SUCCEEDED', 'exitCode': 0, 'output': {}}, agent_id)
        remote.complete(second['executionId'], claim['lease'], {'status': 'SUCCEEDED', 'exitCode': 0, 'output': {}}, agent_id)
        report['executionArtifactCosRoundTrip'] = True
        report['completionRetry'] = True
    finally:
        stop.set()
        if service_thread:
            service_thread.join(timeout=15)
        server.should_exit = True
        server_thread.join(timeout=10)
        # Exact IDs and unique run name only. Preserve all unrelated data.
        for key in object_keys:
            store.delete(key)
            try:
                store.client.head_object(Bucket=store.bucket, Key=key)
            except Exception as exc:
                assert getattr(exc, 'get_status_code', lambda: None)() == 404, 'COS_CLEANUP_VERIFY_FAILED'
            else:
                raise AssertionError('COS_OBJECT_STILL_EXISTS')
        with engine.begin() as conn:
            if process_id:
                pids = list(conn.execute(select(task_plan.c.id).where(task_plan.c.process_id == process_id)).scalars())
                eids = list(conn.execute(select(task_execution.c.id).where(task_execution.c.plan_id.in_(pids))).scalars()) if pids else []
                if eids:
                    conn.execute(delete(execution_artifact).where(execution_artifact.c.execution_id.in_(eids)))
                    conn.execute(delete(execution_log).where(execution_log.c.execution_id.in_(eids)))
                    conn.execute(delete(task_execution).where(task_execution.c.id.in_(eids)))
                conn.execute(delete(task_plan).where(task_plan.c.id.in_(pids)))
                conn.execute(delete(process_version).where(process_version.c.process_id == process_id))
                conn.execute(delete(process).where(process.c.id == process_id))
            if agent_id:
                conn.execute(delete(agent_device).where(agent_device.c.id == agent_id))
            if bind_id:
                conn.execute(delete(agent_bind_code).where(agent_bind_code.c.id == bind_id))
            conn.execute(delete(audit_event).where(audit_event.c.actor_id == run_id))
            if agent_id:
                conn.execute(delete(audit_event).where(audit_event.c.resource_id == agent_id))
            if process_id:
                assert conn.execute(select(process.c.id).where(process.c.id == process_id)).first() is None
            if agent_id:
                assert conn.execute(select(agent_device.c.id).where(agent_device.c.id == agent_id)).first() is None
        report['cleanup'] = 'test rows and exact COS object keys removed'
        output = os.getenv('RPA_LIVE_REPORT')
        if output:
            path = Path(output)
            path = path.with_name(path.stem + ('-enabled' if results_enabled else '-disabled') + path.suffix)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        engine.dispose()

"""Real HTTP upload → claim → local subprocess reading XLSX → execution/log readback."""
from dataclasses import replace
import io
import os
from pathlib import Path
import sys
import threading
import time
from uuid import uuid4
from zipfile import ZipFile

import pytest
import requests
from sqlalchemy import create_engine, select, delete
import uvicorn

from test_excel_inputs import excel_bytes
from test_rpa_api import make_client
from test_local_agent_e2e import free_port, wait_json, InlineEnvironmentManager
from app.db import runtime_settings
from app.main import create_app
from app.otp.repository import OtpRepository
from app.rpa_platform.repository import RpaPlatformRepository
from app.rpa_platform.storage import CosObjectStorage
from app.rpa_platform.schema import process, process_version, task_plan, task_execution, execution_log, execution_artifact, audit_event, agent_device, agent_bind_code, task_input_file

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'desktop-agent'))
from agent_client import AgentHttpClient, AgentHttpConfig
from agent_runtime import LocalAgentRunner
from agent_supervisor import AgentSupervisor, SupervisorConfig

LIVE = os.getenv('RPA_CONFIG_SOURCE') == 'nacos' and os.getenv('RPA_RUN_EXCEL_LIVE') == '1'


@pytest.mark.parametrize('backend', ['sqlite', pytest.param('live', marks=pytest.mark.skipif(not LIVE, reason='explicit Nacos/Excel live flags required'))])
def test_excel_upload_runs_through_real_http_and_a_real_process(tmp_path, monkeypatch, backend):
    monkeypatch.setenv('RPA_OBJECT_STORAGE_ROOT', str(tmp_path / 'objects'))
    store = engine = None
    if backend == 'live':
        settings = runtime_settings()
        assert settings.storage_provider == 'cos'
        engine = create_engine(settings.database_url, pool_pre_ping=True)
        with engine.connect() as conn:
            if conn.execute(select(task_execution.c.id).where(task_execution.c.status == 'QUEUED')).first():
                engine.dispose()
                pytest.skip('existing queued tasks; preserve their routing')
        otp = OtpRepository(engine)
        otp.runtime_settings = replace(settings, scheduler_enabled=False)
        app = create_app(otp, rpa_repository=RpaPlatformRepository(engine))
        store = CosObjectStorage(secret_id=settings.storage_secret_id, secret_key=settings.storage_secret_key,
                                 region=settings.storage_region, bucket=settings.storage_bucket, endpoint=settings.storage_endpoint)
    else:
        app = make_client().app
    base = f'http://127.0.0.1:{free_port()}'
    port = int(base.rsplit(':', 1)[1])
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error', ws='none'))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    run = 'excel-' + uuid4().hex[:16]
    headers = {'username': run}
    pid = aid = bid = None
    keys = []
    supervisor = None
    try:
        wait_json(base + '/health', lambda item: item.get('status') == 'ok')
        package = io.BytesIO()
        with ZipFile(package, 'w') as z:
            z.writestr('rpa.yaml', f'code: {run}\nversion: 1.0.0\nruntime:\n  python: "3.12"\n  entrypoint: main.py\n  lockfile: requirements.lock\nparameters:\n  type: object\n  required: [excelPath]\n  properties:\n    excelPath:\n      type: string\n      format: excel\n')
            z.writestr('requirements.lock', '')
            z.writestr('main.py', "import json,os\nfrom pathlib import Path\nfrom zipfile import ZipFile\nimport xml.etree.ElementTree as ET\np=Path(json.load(open(os.environ['RPA_INPUT_FILE'],encoding='utf-8'))['excelPath'])\nassert p.is_absolute() and p.suffix=='.xlsx'\nwith ZipFile(p) as z: rows=ET.fromstring(z.read('xl/worksheets/sheet1.xml')).findall('.//{*}row')\nassert len(rows)==2\nprint('Excel rows=2',flush=True)\n")
        created = requests.post(base + '/api/v1/processes/with-version', params=headers,
                                files={'package': ('flow.zip', package.getvalue(), 'application/zip')}, timeout=20)
        assert created.status_code == 201, created.text
        flow = created.json(); pid = flow['process']['id']; keys.append(flow['version']['artifactKey'])
        uploaded = requests.post(base + '/api/v1/task-input-files', params=headers, data={
            'processId': pid, 'expectedVersionId': flow['version']['id'], 'parameterName': 'excelPath'},
            files={'file': ('商品.xlsx', excel_bytes(), 'application/octet-stream')}, timeout=20)
        assert uploaded.status_code == 201, uploaded.text
        file = uploaded.json()
        if engine:
            with engine.connect() as conn:
                key = conn.execute(select(task_input_file.c.object_key).where(task_input_file.c.id == file['id'])).scalar_one()
                keys.append(key)
                assert store.get(key)
        bind = requests.post(base + '/api/v1/agents/bind-codes', params=headers, timeout=5).json(); bid = bind['id']
        agent = requests.post(base + '/api/v1/agents/bind/complete', json={'code': bind['code'], 'name': run, 'fingerprint': run}, timeout=5).json(); aid = agent['agentId']
        plan = requests.post(base + '/api/v1/task-plans', params=headers, json={
            'processId': pid, 'expectedVersionId': flow['version']['id'], 'agentId': aid,
            'name': run, 'triggerType': 'IMMEDIATE', 'parameters': {'excelPath': file['reference']}}, timeout=5)
        assert plan.status_code == 201, plan.text
        execution = plan.json()['executionId']
        remote = AgentHttpClient(AgentHttpConfig(base))
        runner = LocalAgentRunner(remote, InlineEnvironmentManager(tmp_path / 'runtime'))
        supervisor = AgentSupervisor(remote, runner, SupervisorConfig(agent_id=aid, token=agent['token'], base_url=base,
                                    work_root=tmp_path / 'work', spool_root=tmp_path / 'spool'))
        assert supervisor.run_cycle()['executionId'] == execution
        result = wait_json(base + f'/api/v1/executions/{execution}', lambda item: item.get('status') in {'SUCCEEDED', 'FAILED'})
        assert result['status'] == 'SUCCEEDED', result
        assert result['inputSnapshot']['excelPath'] == file['reference']
        logs = requests.get(base + f'/api/v1/executions/{execution}/logs', timeout=5).json()['items']
        assert any(item['message'] == 'Excel rows=2' for item in logs)
        print(f'EXCEL_E2E backend={backend} status=SUCCEEDED rows=2 snapshot=reference')
    finally:
        if supervisor:
            supervisor.stop()
            deadline = time.monotonic() + 5
            while supervisor.status['executionStatus'] != 'IDLE' and time.monotonic() < deadline:
                time.sleep(0.02)
        server.should_exit = True
        thread.join(timeout=10)
        assert not thread.is_alive()
        if engine:
            with engine.begin() as conn:
                pids = [pid] if pid else []
                plans = list(conn.execute(select(task_plan.c.id).where(task_plan.c.process_id.in_(pids))).scalars())
                versions = list(conn.execute(select(process_version.c.id).where(process_version.c.process_id.in_(pids))).scalars())
                executions = list(conn.execute(select(task_execution.c.id).where(task_execution.c.plan_id.in_(plans))).scalars())
                files = list(conn.execute(select(task_input_file.c.id).where(task_input_file.c.process_version_id.in_(versions))).scalars())
                conn.execute(delete(execution_log).where(execution_log.c.execution_id.in_(executions)))
                conn.execute(delete(execution_artifact).where(execution_artifact.c.execution_id.in_(executions)))
                conn.execute(delete(task_execution).where(task_execution.c.id.in_(executions)))
                conn.execute(delete(task_plan).where(task_plan.c.id.in_(plans)))
                conn.execute(delete(task_input_file).where(task_input_file.c.id.in_(files)))
                conn.execute(delete(process_version).where(process_version.c.id.in_(versions)))
                conn.execute(delete(process).where(process.c.id.in_(pids)))
                if aid: conn.execute(delete(agent_device).where(agent_device.c.id == aid))
                if bid: conn.execute(delete(agent_bind_code).where(agent_bind_code.c.id == bid))
                conn.execute(delete(audit_event).where(audit_event.c.resource_id.in_(pids + plans + versions + executions + files + ([aid] if aid else []) + ([bid] if bid else []))))
            for key in keys:
                store.delete(key)
            engine.dispose()

import json
from pathlib import Path
import subprocess
import sys

import pytest

from test_rpa_api import make_client, make_package


@pytest.mark.parametrize(('username', 'expected'), [
    ('陶森', '陶森'),
    ('陶+森% 甲', '陶+森% 甲'),
    ('%20', '%20'),
    ('alice', 'alice'),
])
def test_username_query_is_preserved_in_uploaded_version_and_plan(username, expected, tmp_path, monkeypatch):
    monkeypatch.setenv('RPA_OBJECT_STORAGE_ROOT', str(tmp_path))
    client = make_client()
    created = client.post('/api/v1/processes/with-version', params={'username': username},
                          files={'package': ('flow.zip', make_package(), 'application/zip')})
    assert created.status_code == 201, created.text
    process_id = created.json()['process']['id']
    assert created.json()['version']['createdBy'] == expected
    assert client.get(f'/api/v1/processes/{process_id}/versions').json()['items'][0]['createdBy'] == expected
    plan = client.post('/api/v1/task-plans', params={'username': username}, json={
        'processId': process_id, 'agentId': 'A' * 26, 'name': '中文计划', 'triggerType': 'IMMEDIATE'})
    assert plan.status_code == 201, plan.text
    assert client.get(f"/api/v1/task-plans/{plan.json()['id']}").json()['createdBy'] == expected


@pytest.mark.parametrize('path', [
    '/api/v1/agents/bind-codes',
    '/api/v1/task-plans',
])
def test_missing_username_query_returns_stable_error(path):
    client = make_client()
    response = client.post(path, json={} if path.endswith('task-plans') else None)
    assert response.status_code == 422
    assert response.json() == {'code': 'USERNAME_REQUIRED'}


def test_username_header_is_not_used_as_operator_identity():
    client = make_client()
    response = client.post('/api/v1/agents/bind-codes', headers={'X-Username-UTF8': '%E9%99%B6%E6%A3%AE'})
    assert response.status_code == 422
    assert response.json() == {'code': 'USERNAME_REQUIRED'}


def test_real_cli_http_roundtrip_saves_chinese_username(tmp_path, monkeypatch):
    monkeypatch.setenv('RPA_OBJECT_STORAGE_ROOT', str(tmp_path / 'objects'))
    app = make_client().app
    import socket
    import threading
    import time
    import uvicorn
    import requests

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    base_url = f'http://127.0.0.1:{port}'
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error'))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started
        package = tmp_path / 'flow.zip'
        package.write_bytes(make_package())
        root = Path(__file__).resolve().parents[4]
        result = subprocess.run([sys.executable, str(root / 'apps/process-cli/rpa-process.py'),
                                 'create', '--api', base_url, '--package', str(package), '--username', '陶森'],
                                env={**__import__('os').environ, 'PYTHONIOENCODING': 'utf-8'},
                                capture_output=True, text=True, encoding='utf-8', timeout=20)
        assert result.returncode == 0, result.stderr
        created = json.loads(result.stdout)
        assert created['version']['createdBy'] == '陶森'
        fetched = requests.get(f"{base_url}/api/v1/processes/{created['process']['id']}/versions", timeout=5)
        assert fetched.json()['items'][0]['createdBy'] == '陶森'
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        assert not thread.is_alive()

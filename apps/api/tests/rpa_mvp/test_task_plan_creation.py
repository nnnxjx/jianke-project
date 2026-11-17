import io
from zipfile import ZipFile

import pytest

from test_rpa_api import make_client


def publish_required_flow(client, version='1.0.0', process_id=None):
    data = io.BytesIO()
    with ZipFile(data, 'w') as archive:
        archive.writestr('rpa.yaml', f'''code: parameters-demo
version: {version}
runtime:
  entrypoint: main.py
  lockfile: requirements.lock
parameters:
  type: object
  required: [excelPath]
  properties:
    excelPath:
      type: string
      minLength: 1
    limit:
      type: integer
      minimum: 1
    mode:
      type: string
      enum: [validate, publish]
''')
        archive.writestr('main.py', 'print("test")')
        archive.writestr('requirements.lock', '')
    route = '/api/v1/processes/with-version' if process_id is None else f'/api/v1/processes/{process_id}/versions/upload'
    params = {'username': 'alice'} if process_id is None else {'username': 'alice', 'version': version}
    response = client.post(route, params=params, files={'package': ('flow.zip', data.getvalue(), 'application/zip')})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize('parameters', [{}, {'excelPath': ''}, {'excelPath': 1}, {'excelPath': 'a.xlsx', 'limit': 0}, {'excelPath': 'a.xlsx', 'mode': 'bad'}])
def test_task_creation_rejects_invalid_parameters_without_writing_plan_or_execution(tmp_path, monkeypatch, parameters):
    monkeypatch.setenv('RPA_OBJECT_STORAGE_ROOT', str(tmp_path))
    client = make_client()
    created = publish_required_flow(client)
    result = client.post('/api/v1/task-plans', params={'username': 'alice'}, json={
        'processId': created['process']['id'], 'agentId': 'A' * 26,
        'name': '参数校验', 'triggerType': 'IMMEDIATE', 'parameters': parameters})
    assert result.status_code == 422
    assert result.json()['code'] == 'PARAMETERS_INVALID'
    assert result.json()['details'][0]['path'] in {'excelPath', 'limit', 'mode'}
    assert client.get('/api/v1/task-plans').json()['items'] == []
    assert client.get('/api/v1/executions').json()['items'] == []


def test_stale_preview_is_rejected_and_valid_latest_version_remains_bound(tmp_path, monkeypatch):
    monkeypatch.setenv('RPA_OBJECT_STORAGE_ROOT', str(tmp_path))
    client = make_client()
    initial = publish_required_flow(client)
    pid = initial['process']['id']
    body = {'processId': pid, 'expectedVersionId': initial['version']['id'],
            'agentId': 'A' * 26, 'name': '一次性任务', 'triggerType': 'IMMEDIATE', 'parameters': {'excelPath': 'D:/data.xlsx'}}
    newer = publish_required_flow(client, '2.0.0', pid)
    response = client.post('/api/v1/task-plans', params={'username': 'alice'}, json=body)
    assert response.status_code == 409
    assert response.json()['code'] == 'TASK_PLAN_VERSION_CHANGED'
    assert client.get('/api/v1/task-plans').json()['items'] == []
    body['expectedVersionId'] = newer['id']
    response = client.post('/api/v1/task-plans', params={'username': 'alice'}, json=body)
    assert response.status_code == 201
    assert response.json()['executionId']
    assert response.json()['processVersionId'] == newer['id']
    publish_required_flow(client, '3.0.0', pid)
    assert client.get(f"/api/v1/task-plans/{response.json()['id']}").json()['processVersionId'] == newer['id']


def test_scheduled_one_time_task_waits_and_fires_only_once(tmp_path, monkeypatch):
    from datetime import datetime
    from app.rpa_platform.scheduler import Scheduler

    monkeypatch.setenv('RPA_OBJECT_STORAGE_ROOT', str(tmp_path))
    monkeypatch.setattr('app.rpa_platform.repository.utc_now', lambda: datetime(2026, 11, 3, 0, 0))
    client = make_client()
    initial = publish_required_flow(client)
    created = client.post('/api/v1/task-plans', params={'username': 'alice'}, json={
        'processId': initial['process']['id'], 'agentId': 'A' * 26, 'name': '明天9点',
        'triggerType': 'SCHEDULED', 'scheduledAt': '2026-11-04T09:00:00+08:00', 'parameters': {'excelPath': 'D:/a.xlsx'}})
    assert created.status_code == 201, created.text
    row = created.json()
    assert row['scheduledAt'] == '2026-11-04T01:00:00Z'
    assert row['nextFireAt'] == '2026-11-04T01:00:00Z'
    assert row['executionTime'] == row['scheduledAt']
    assert client.get('/api/v1/executions').json()['items'] == []
    scheduler = Scheduler(client.app.state.rpa_repository)
    assert scheduler.tick(datetime(2026, 11, 4, 0, 59)) == 0
    assert scheduler.tick(datetime(2026, 11, 4, 1, 0)) == 1
    assert scheduler.tick(datetime(2026, 11, 5, 1, 0)) == 0
    updated = client.get(f"/api/v1/task-plans/{row['id']}").json()
    assert updated['scheduledAt'] == row['scheduledAt']
    assert updated['nextFireAt'] is None and updated['enabled'] is False
    assert client.post(f"/api/v1/task-plans/{row['id']}/resume", params={'username': 'alice'}).json()['code'] == 'TASK_PLAN_ALREADY_TRIGGERED'
    executions = client.get('/api/v1/executions').json()['items']
    assert len(executions) == 1
    assert executions[0]['inputSnapshot'] == {'excelPath': 'D:/a.xlsx'}


@pytest.mark.parametrize(('trigger', 'scheduled', 'cron', 'code'), [
    ('SCHEDULED', None, None, 'SCHEDULED_TIME_INVALID'),
    ('SCHEDULED', '2026-11-02T09:00:00+08:00', None, 'SCHEDULED_TIME_INVALID'),
    ('SCHEDULED', '2026-11-04T09:00:00', None, 'SCHEDULED_TIME_INVALID'),
    ('IMMEDIATE', '2026-11-04T09:00:00+08:00', None, 'SCHEDULED_TIME_FORBIDDEN'),
    ('CRON', None, None, 'CRON_EXPRESSION_REQUIRED_OR_FORBIDDEN'),
    ('CRON', None, '99 9 * * *', 'CRON_EXPRESSION_INVALID'),
    ('CRON', None, '0 0 9 * * *', 'CRON_EXPRESSION_INVALID'),
])
def test_invalid_schedule_is_rejected_without_side_effects(tmp_path, monkeypatch, trigger, scheduled, cron, code):
    from datetime import datetime
    monkeypatch.setenv('RPA_OBJECT_STORAGE_ROOT', str(tmp_path))
    monkeypatch.setattr('app.rpa_platform.repository.utc_now', lambda: datetime(2026, 11, 3))
    client = make_client()
    flow = publish_required_flow(client)
    response = client.post('/api/v1/task-plans', params={'username': 'alice'}, json={
        'processId': flow['process']['id'], 'agentId': 'A' * 26, 'name': 'invalid',
        'triggerType': trigger, 'scheduledAt': scheduled, 'cronExpression': cron, 'parameters': {'excelPath': 'a.xlsx'}})
    assert response.status_code == 422
    assert response.json()['code'] == code
    assert client.get('/api/v1/task-plans').json()['items'] == []


def test_paused_scheduled_task_resumes_at_original_time_and_cron_keeps_recurring(tmp_path, monkeypatch):
    from datetime import datetime
    from app.rpa_platform.scheduler import Scheduler
    monkeypatch.setenv('RPA_OBJECT_STORAGE_ROOT', str(tmp_path))
    monkeypatch.setattr('app.rpa_platform.repository.utc_now', lambda: datetime(2026, 11, 3))
    client = make_client()
    flow = publish_required_flow(client)
    body = {'processId': flow['process']['id'], 'agentId': 'A' * 26, 'name': 'once',
            'triggerType': 'SCHEDULED', 'scheduledAt': '2026-11-04T09:00:00+08:00', 'parameters': {'excelPath': 'a.xlsx'}}
    headers = {'username': 'alice'}
    once = client.post('/api/v1/task-plans', params=headers, json=body).json()
    assert client.post(f"/api/v1/task-plans/{once['id']}/pause", params=headers).status_code == 200
    scheduler = Scheduler(client.app.state.rpa_repository)
    assert scheduler.tick(datetime(2026, 11, 4, 2)) == 0
    assert client.post(f"/api/v1/task-plans/{once['id']}/resume", params=headers).status_code == 200
    assert scheduler.tick(datetime(2026, 11, 4, 2)) == 1
    cron = client.post('/api/v1/task-plans', params=headers, json={**body, 'triggerType': 'CRON', 'scheduledAt': None, 'cronExpression': '0 9 * * *'}).json()
    assert cron['nextFireAt'] == '2026-11-03T01:00:00Z'
    assert cron['executionTime'] == cron['nextFireAt']
    assert scheduler.tick(datetime(2026, 11, 4, 3)) == 1
    updated = client.get(f"/api/v1/task-plans/{cron['id']}").json()
    assert updated['enabled'] is True
    assert updated['nextFireAt'] == '2026-11-05T01:00:00Z'

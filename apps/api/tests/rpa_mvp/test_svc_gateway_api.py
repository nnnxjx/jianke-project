from test_rpa_api import create_process_with_package, make_client


def test_svc_process_list_exposes_only_enabled_flow_and_latest_schema():
    client = make_client()
    process_id = create_process_with_package(client, 'svc-list')
    response = client.get('/svc/processes')

    assert response.status_code == 200
    item = next(row for row in response.json()['items'] if row['id'] == process_id)
    assert item['code'] == 'svc-list'
    assert item['latestVersion'] == '1.0.0'
    assert item['parameterSchema'] == {'type': 'object'}


def test_svc_create_task_uses_latest_version_and_requires_no_auth_header():
    client = make_client()
    process_id = create_process_with_package(client, 'svc-create')
    code = client.post('/api/v1/agents/bind-codes?username=gateway-operator').json()['code']
    agent = client.post('/api/v1/agents/bind/complete', json={
        'code': code, 'name': 'gateway-agent', 'fingerprint': 'svc-gateway-fingerprint',
    }).json()

    response = client.post(f'/svc/processes/{process_id}/tasks', json={
        'agentId': agent['agentId'], 'username': '网关操作员',
        'requestId': 'gateway-request-001', 'parameters': {},
    })

    assert response.status_code == 201, response.text
    body = response.json()
    assert body['processId'] == process_id
    assert body['processVersionId']
    assert body['taskPlanId']
    assert body['executionId']
    execution = client.get(f"/api/v1/executions/{body['executionId']}").json()
    plan = client.get(f"/api/v1/task-plans/{body['taskPlanId']}").json()
    assert execution['status'] == 'QUEUED'
    assert plan['agentId'] == agent['agentId']
    assert plan['createdBy'] == '网关操作员'


def test_svc_create_task_rejects_invalid_parameters_without_creating_plan():
    client = make_client()
    process_id = create_process_with_package(client, 'svc-invalid')
    code = client.post('/api/v1/agents/bind-codes?username=operator').json()['code']
    agent = client.post('/api/v1/agents/bind/complete', json={
        'code': code, 'name': 'gateway-agent', 'fingerprint': 'svc-invalid-fingerprint',
    }).json()

    response = client.post(f'/svc/processes/{process_id}/tasks', json={
        'agentId': agent['agentId'], 'username': 'operator',
        'expectedVersionId': 'stale-version', 'parameters': {},
    })

    assert response.status_code == 409
    assert response.json()['code'] == 'TASK_PLAN_VERSION_CHANGED'
    assert client.get('/api/v1/task-plans').json()['items'] == []


def test_svc_create_task_request_id_is_idempotent():
    client = make_client()
    process_id = create_process_with_package(client, 'svc-idempotent')
    code = client.post('/api/v1/agents/bind-codes?username=operator').json()['code']
    agent = client.post('/api/v1/agents/bind/complete', json={
        'code': code, 'name': 'gateway-agent', 'fingerprint': 'svc-idempotent-fingerprint',
    }).json()
    url = f'/svc/processes/{process_id}/tasks'
    request = {'agentId': agent['agentId'], 'username': 'operator',
               'requestId': 'gateway-idempotent-request', 'parameters': {}}

    first = client.post(url, json=request)
    second = client.post(url, json=request)

    assert first.status_code == second.status_code == 201
    assert first.json()['executionId'] == second.json()['executionId']
    assert len(client.get('/api/v1/task-plans').json()['items']) == 1
    assert len(client.get('/api/v1/executions').json()['items']) == 1


def test_svc_create_task_defaults_username_to_system():
    client = make_client()
    process_id = create_process_with_package(client, 'svc-system-user')
    code = client.post('/api/v1/agents/bind-codes?username=operator').json()['code']
    agent = client.post('/api/v1/agents/bind/complete', json={
        'code': code, 'name': 'gateway-agent', 'fingerprint': 'svc-system-user-fingerprint',
    }).json()

    response = client.post(f'/svc/processes/{process_id}/tasks', json={
        'agentId': agent['agentId'], 'parameters': {},
    })

    assert response.status_code == 201, response.text
    plan = client.get(f"/api/v1/task-plans/{response.json()['taskPlanId']}").json()
    assert plan['createdBy'] == 'system'

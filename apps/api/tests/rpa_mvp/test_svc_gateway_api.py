from test_rpa_api import create_process_with_package, make_client
from test_excel_inputs import create_excel_flow, excel_bytes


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
        'browsers': {'sincerely': {'version': '1.0'}},
    }).json()

    response = client.post(f'/svc/processes/{process_id}/tasks', json={
        'username': '网关操作员',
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
    assert execution['status'] == 'PENDING_ASSIGNMENT'
    assert execution['agentId'] is None
    assert body['agentId'] is None
    assert plan['agentId'] is None
    from app.rpa_platform.scheduler import Scheduler
    Scheduler(client.app.state.rpa_repository).tick()
    execution = client.get(f"/api/v1/executions/{body['executionId']}").json()
    assert execution['status'] == 'QUEUED'
    assert execution['agentId'] == agent['agentId']
    assert execution['agentName'] == 'gateway-agent'
    assert body['taskName'].startswith('svc-create-')
    assert plan['createdBy'] == '网关操作员'
    assert plan['browser'] == {
        'type': 'sincerely', 'headless': False, 'profileMode': 'named',
        'profileName': 'default', 'downloadPolicy': 'task_directory',
    }


def test_svc_create_task_rejects_invalid_parameters_without_creating_plan():
    client = make_client()
    process_id = create_process_with_package(client, 'svc-invalid')
    code = client.post('/api/v1/agents/bind-codes?username=operator').json()['code']
    agent = client.post('/api/v1/agents/bind/complete', json={
        'code': code, 'name': 'gateway-agent', 'fingerprint': 'svc-invalid-fingerprint',
        'browsers': {'sincerely': {'version': '1.0'}},
    }).json()

    response = client.post(f'/svc/processes/{process_id}/tasks', json={
        'username': 'operator',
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
        'browsers': {'sincerely': {'version': '1.0'}},
    }).json()
    url = f'/svc/processes/{process_id}/tasks'
    request = {'username': 'operator',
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
        'browsers': {'sincerely': {'version': '1.0'}},
    }).json()

    response = client.post(f'/svc/processes/{process_id}/tasks', json={
        'parameters': {},
    })

    assert response.status_code == 201, response.text
    plan = client.get(f"/api/v1/task-plans/{response.json()['taskPlanId']}").json()
    assert plan['createdBy'] == 'system'


def test_svc_task_multipart_is_a_sanitized_422_not_a_binary_serialization_500():
    client = make_client()
    process_id = create_process_with_package(client, 'svc-multipart-rejected')
    workbook = b'PK\x03\x04\x94private-workbook-bytes'

    response = client.post(
        f'/svc/processes/{process_id}/tasks',
        files={'excelPath': ('pdd.xlsx', workbook, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')},
    )

    assert response.status_code == 422
    assert response.json()['code'] == 'REQUEST_VALIDATION_FAILED'
    assert response.json()['details'][0]['path'] == 'body'
    assert workbook.decode('latin1') not in response.text


def test_svc_task_accepts_uploaded_excel_reference_in_json_parameters():
    client = make_client()
    flow = create_excel_flow(client, code='svc-excel-upload')
    uploaded = client.post('/svc/task-input-files', data={
        'processId': flow['process']['id'],
        'expectedVersionId': flow['version']['id'],
        'parameterName': 'excelPath',
        'username': 'gateway-operator',
    }, files={'file': ('pdd.xlsx', excel_bytes(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')})
    assert uploaded.status_code == 201, uploaded.text
    code = client.post('/api/v1/agents/bind-codes?username=gateway-operator').json()['code']
    client.post('/api/v1/agents/bind/complete', json={
        'code': code, 'name': 'gateway-excel-agent', 'fingerprint': 'svc-excel-upload-fingerprint',
        'browsers': {'sincerely': {'version': '1.0'}},
    })

    response = client.post(f"/svc/processes/{flow['process']['id']}/tasks", json={
        'username': 'gateway-operator',
        'expectedVersionId': flow['version']['id'],
        'parameters': {'excelPath': uploaded.json()['reference']},
    })

    assert response.status_code == 201, response.text
    execution = client.get(f"/api/v1/executions/{response.json()['executionId']}").json()
    assert execution['inputSnapshot']['excelPath'] == uploaded.json()['reference']


def test_execution_history_can_be_filtered_for_one_agent():
    client = make_client()
    process_id = create_process_with_package(client, 'agent-history-filter')
    agent_ids = []
    execution_ids = []
    for index in range(2):
        code = client.post('/api/v1/agents/bind-codes?username=operator').json()['code']
        agent = client.post('/api/v1/agents/bind/complete', json={
            'code': code, 'name': f'history-agent-{index}', 'fingerprint': f'history-agent-fingerprint-{index}',
            'browsers': {'sincerely': {'version': '1.0'}},
        }).json()
        agent_ids.append(agent['agentId'])
        plan = client.post('/api/v1/task-plans?username=operator', json={
            'processId': process_id, 'agentId': agent['agentId'], 'name': f'history-plan-{index}',
            'triggerType': 'IMMEDIATE', 'parameters': {},
        }).json()
        claim = client.post('/api/v1/executions/claim', json={'agentId': agent['agentId']}).json()
        execution_ids.append(claim['execution']['id'])

    response = client.get('/api/v1/executions', params={'agentId': agent_ids[0], 'limit': 100})

    assert response.status_code == 200
    assert [item['id'] for item in response.json()['items']] == [execution_ids[0]]


def test_execution_history_includes_queued_work_bound_through_its_plan():
    client = make_client()
    process_id = create_process_with_package(client, 'agent-history-queued')
    code = client.post('/api/v1/agents/bind-codes?username=operator').json()['code']
    agent = client.post('/api/v1/agents/bind/complete', json={
        'code': code, 'name': 'history-queued-agent', 'fingerprint': 'history-queued-agent-fingerprint',
        'browsers': {'sincerely': {'version': '1.0'}},
    }).json()
    created = client.post('/svc/processes/' + process_id + '/tasks', json={'parameters': {}})
    assert created.status_code == 201, created.text
    assert created.json()['agentId'] is None
    from app.rpa_platform.scheduler import Scheduler
    Scheduler(client.app.state.rpa_repository).tick()

    response = client.get('/api/v1/executions', params={'agentId': agent['agentId'], 'limit': 100})

    assert response.status_code == 200
    assert [item['id'] for item in response.json()['items']] == [created.json()['executionId']]
    assert response.json()['items'][0]['status'] == 'QUEUED'


def test_svc_assigns_task_to_agent_with_lowest_queued_and_running_load():
    client = make_client()
    process_id = create_process_with_package(client, 'svc-agent-balance')
    params = {'username': 'operator'}

    def bind(name, fingerprint):
        code = client.post('/api/v1/agents/bind-codes', params=params).json()['code']
        return client.post('/api/v1/agents/bind/complete', json={
            'code': code, 'name': name, 'fingerprint': fingerprint,
            'browsers': {'sincerely': {'version': '1.0'}},
        }).json()['agentId']

    busy_agent = bind('busy', 'svc-busy-agent')
    least_loaded_agent = bind('least-loaded', 'svc-least-agent')
    queued_agent = bind('queued-agent', 'svc-queued-agent')
    repo = client.app.state.rpa_repository
    plan_id, version_id = repo.create_task_plan(
        process_id=process_id, agent_id=busy_agent, name='running-plan',
        trigger_type='IMMEDIATE', created_by='operator')
    version = repo.get_version(version_id)
    running, _ = repo.create_execution(
        plan_id=plan_id, request_id='svc-balance-running', process_version_id=version_id,
        artifact_sha256=version['artifact_sha256'], input_snapshot={}, actor_id='operator')
    claimed = repo.claim_execution(agent_id=busy_agent)
    assert claimed[0]['id'] == running['id']
    plan_id, version_id = repo.create_task_plan(
        process_id=process_id, agent_id=queued_agent, name='queued-plan',
        trigger_type='IMMEDIATE', created_by='operator')
    version = repo.get_version(version_id)
    repo.create_execution(
        plan_id=plan_id, request_id='svc-balance-queued', process_version_id=version_id,
        artifact_sha256=version['artifact_sha256'], input_snapshot={}, actor_id='operator')

    response = client.post(f'/svc/processes/{process_id}/tasks', json={'parameters': {}})

    assert response.status_code == 201, response.text
    assert response.json()['agentId'] is None
    from app.rpa_platform.scheduler import Scheduler
    Scheduler(repo).tick()
    assigned = client.get(f"/api/v1/executions/{response.json()['executionId']}").json()
    assert assigned['agentId'] == least_loaded_agent


def test_svc_assigns_to_least_loaded_agent_even_when_its_existing_task_is_running():
    client = make_client()
    process_id = create_process_with_package(client, 'svc-no-idle')
    code = client.post('/api/v1/agents/bind-codes?username=operator').json()['code']
    agent = client.post('/api/v1/agents/bind/complete', json={
        'code': code, 'name': 'busy-gateway-agent', 'fingerprint': 'svc-only-busy-fingerprint',
        'browsers': {'sincerely': {'version': '1.0'}},
    }).json()
    repo = client.app.state.rpa_repository
    plan_id, version_id = repo.create_task_plan(
        process_id=process_id, agent_id=agent['agentId'], name='already-running',
        trigger_type='IMMEDIATE', created_by='operator')
    version = repo.get_version(version_id)
    current, _ = repo.create_execution(
        plan_id=plan_id, request_id='svc-busy-current', process_version_id=version_id,
        artifact_sha256=version['artifact_sha256'], input_snapshot={}, actor_id='operator')
    assert repo.claim_execution(agent_id=agent['agentId'])[0]['id'] == current['id']

    response = client.post(f'/svc/processes/{process_id}/tasks', json={'parameters': {}})

    assert response.status_code == 201, response.text
    assert response.json()['agentId'] is None
    from app.rpa_platform.scheduler import Scheduler
    Scheduler(repo).tick()
    assert repo.get_execution(response.json()['executionId'])['status'] == 'PENDING_ASSIGNMENT'


def test_svc_assignment_ignores_agent_state_and_uses_agent_id_only_for_load_ties():
    client = make_client()
    process_id = create_process_with_package(client, 'svc-offline-idle')
    code = client.post('/api/v1/agents/bind-codes?username=operator').json()['code']
    first = client.post('/api/v1/agents/bind/complete', json={
        'code': code, 'name': 'first-id-agent', 'fingerprint': 'svc-first-id-fingerprint',
        'browsers': {},
    }).json()
    code = client.post('/api/v1/agents/bind-codes?username=operator').json()['code']
    second = client.post('/api/v1/agents/bind/complete', json={
        'code': code, 'name': 'second-id-agent', 'fingerprint': 'svc-second-id-fingerprint',
        'browsers': {'sincerely': {'version': '1.0'}},
    }).json()
    repo = client.app.state.rpa_repository
    from sqlalchemy import update
    from app.rpa_platform.schema import agent_device
    with repo.engine.begin() as conn:
        conn.execute(update(agent_device).where(agent_device.c.id == first['agentId']).values(status='OFFLINE', receive_enabled=False))
        conn.execute(update(agent_device).where(agent_device.c.id == second['agentId']).values(status='ONLINE', receive_enabled=True))
    response = client.post(f'/svc/processes/{process_id}/tasks', json={'parameters': {}})

    assert response.status_code == 201, response.text
    assert response.json()['agentId'] is None
    from app.rpa_platform.scheduler import Scheduler
    Scheduler(repo).tick()
    execution = repo.get_execution(response.json()['executionId'])
    assert execution['status'] == 'QUEUED'
    assert execution['agent_id'] == second['agentId']


def test_svc_keeps_task_pending_when_no_eligible_agent_exists():
    client = make_client()
    process_id = create_process_with_package(client, 'svc-no-agent')

    response = client.post(f'/svc/processes/{process_id}/tasks', json={'parameters': {}})

    assert response.status_code == 201
    execution = client.get(f"/api/v1/executions/{response.json()['executionId']}").json()
    assert execution['status'] == 'PENDING_ASSIGNMENT'
    assert execution['agentId'] is None

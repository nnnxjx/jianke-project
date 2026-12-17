from test_rpa_api import make_client, create_process_with_package


def ready(result_enabled=False):
    client = make_client()
    process_id = create_process_with_package(client, 'logs', result_enabled=result_enabled)
    plan = client.post('/api/v1/task-plans', params={'username': 'tester'}, json={'processId': process_id, 'agentId': 'A' * 26, 'name': 'logs', 'triggerType': 'IMMEDIATE'}).json()
    code = client.post('/api/v1/agents/bind-codes', params={'username': 'tester'}).json()['code']
    agent = client.post('/api/v1/agents/bind/complete', json={'code': code, 'name': 'logs-machine', 'fingerprint': 'logs-fp'}).json()
    claimed = client.post('/api/v1/executions/claim', json={'agentId': agent['agentId']}).json()
    return client, plan['executionId'], {'agentId': agent['agentId'], 'leaseToken': claimed['lease']['token'], 'leaseGeneration': claimed['lease']['generation']}


def test_retry_acknowledges_same_event_once_and_conflict_is_atomic():
    client, eid, auth = ready()
    entry = {'eventId': 'first', 'logSource': 'PROCESS', 'eventTime': '2026-10-30T08:00:00+08:00', 'event': 'item.start', 'message': '商品', 'fields': {'skuCode': '001'}}
    url = f'/api/v1/executions/{eid}/logs:batch'
    first = client.post(url, json={**auth, 'entries': [entry]})
    assert first.status_code == 200
    assert first.json()['acknowledgedEventIds'] == ['first']
    retry = client.post(url, json={**auth, 'entries': [entry]})
    assert retry.json()['accepted'] == 0
    conflict = client.post(url, json={**auth, 'entries': [{**entry, 'eventId': 'second'}, {**entry, 'message': 'changed'}]})
    assert conflict.status_code == 409
    assert conflict.json()['code'] == 'LOG_EVENT_CONFLICT'
    rows = client.get(f'/api/v1/executions/{eid}/logs?logSource=PROCESS').json()['items']
    assert len(rows) == 1
    assert rows[0]['eventTime'] == '2026-10-30T00:00:00Z'
    assert rows[0]['fields']['skuCode'] == '001'


def test_pagination_filters_and_invalid_batch_are_bounded():
    client, eid, auth = ready()
    url = f'/api/v1/executions/{eid}/logs'
    entries = [{'eventId': str(i), 'logSource': 'PROCESS', 'level': 'ERROR' if i == 2 else 'INFO', 'event': 'item', 'message': f'商品-{i}'} for i in range(4)]
    assert client.post(url + ':batch', json={**auth, 'entries': entries}).status_code == 200
    first = client.get(url + '?logSource=PROCESS&limit=2').json()
    assert len(first['items']) == 2 and first['hasMore'] is True
    second = client.get(url + f"?logSource=PROCESS&limit=2&afterSeq={first['nextCursor']}").json()
    assert [r['message'] for r in second['items']] == ['商品-2', '商品-3']
    assert second['hasMore'] is False
    filtered = client.get(url + '?level=ERROR&keyword=商品-2').json()
    assert len(filtered['items']) == 1
    assert client.get(url + '?limit=501').status_code == 422
    for invalid in ([{'level': 'INVALID'}], [{'message': 'x' * 16001}], [{'eventTime': 'yesterday'}], [{}] * 101):
        response = client.post(url + ':batch', json={**auth, 'entries': invalid})
        assert response.status_code == 422
        assert response.json()['code']


def test_log_batch_rejects_payload_over_512_kibibytes():
    client, eid, auth = ready()
    entries = [
        {'eventId': str(index), 'logSource': 'PROCESS', 'event': 'stdout', 'message': '价' * 16000}
        for index in range(11)
    ]
    response = client.post(
        f'/api/v1/executions/{eid}/logs:batch',
        json={**auth, 'entries': entries},
    )
    assert response.status_code == 422
    assert response.json()['code'] == 'LOG_BATCH_TOO_LARGE'


def test_terminal_replay_requires_original_credentials_and_active_device():
    client, eid, auth = ready()
    url = f'/api/v1/executions/{eid}'
    assert client.post(url + '/complete', json={**auth, 'status': 'SUCCEEDED', 'exitCode': 0, 'output': {}}).status_code == 200
    entry = {'eventId': 'late', 'message': 'buffered before finish'}
    assert client.post(url + '/logs:batch', json={**auth, 'entries': [entry]}).status_code == 200
    assert client.post(url + '/logs:batch', json={**auth, 'leaseGeneration': 999, 'entries': [entry]}).status_code == 409
    assert client.post(f"/api/v1/agents/{auth['agentId']}/unbind", params={"username": "tester"}).status_code == 200
    assert client.post(url + '/logs:batch', json={**auth, 'entries': [entry]}).status_code == 409


def test_lifecycle_events_are_platform_logs_in_one_sequence():
    client, eid, auth = ready()
    root = f'/api/v1/executions/{eid}'
    for state in ('RUNNING',):
        assert client.post(root + '/status', json={**auth, 'status': state}).status_code == 200
    assert client.post(root + '/cancel', params={'username': 'tester'}).status_code == 200
    assert client.post(root + '/complete', json={**auth, 'status': 'CANCELLED', 'exitCode': -1}).status_code == 200
    rows = client.get(root + '/logs?logSource=PLATFORM').json()['items']
    assert [row['event'] for row in rows] == ['execution.created', 'execution.claimed', 'execution.running', 'execution.cancel_requested', 'execution.completed']
    assert [row['seq'] for row in rows] == [1, 2, 3, 4, 5]


def test_completion_retry_is_idempotent_for_same_result_and_rejects_changed_result():
    client, eid, auth = ready(result_enabled=True)
    root = f'/api/v1/executions/{eid}/complete'
    payload = {**auth, 'status': 'SUCCEEDED', 'exitCode': 0, 'output': {'ok': True}}
    assert client.post(root, json=payload).status_code == 200
    assert client.post(root, json=payload).status_code == 200
    changed = {**payload, 'output': {'ok': False}}
    response = client.post(root, json=changed)
    assert response.status_code == 409
    assert response.json()['code'] == 'COMPLETION_CONFLICT'


def test_disabled_output_collection_discards_client_output_and_ignores_any_schema():
    client, eid, auth = ready()
    result = {'accidentally': 'provided'}
    completed = client.post(f'/api/v1/executions/{eid}/complete', json={**auth, 'status':'SUCCEEDED', 'exitCode':0, 'output':result})
    assert completed.status_code == 200
    execution = client.get(f'/api/v1/executions/{eid}').json()
    assert execution['status'] == 'SUCCEEDED'
    assert execution['outputSnapshot'] is None
    assert client.post(f'/api/v1/executions/{eid}/complete', json={**auth, 'status':'SUCCEEDED', 'exitCode':0, 'output':{'different':'ignored'}}).status_code == 200


def test_nonzero_exit_cannot_be_reported_as_success():
    client, eid, auth = ready()
    response=client.post(f'/api/v1/executions/{eid}/complete',
                         json={**auth,'status':'SUCCEEDED','exitCode':7,'output':{}})
    assert response.status_code==200
    assert response.json()['status']=='FAILED'
    execution=client.get(f'/api/v1/executions/{eid}').json()
    assert execution['status']=='FAILED'
    assert execution['errorCode']=='PROCESS_EXIT_NONZERO'


def test_failed_process_with_enabled_results_retains_diagnostic_output():
    client, eid, auth = ready(result_enabled=True)
    response=client.post(f'/api/v1/executions/{eid}/complete',
                         json={**auth,'status':'FAILED','exitCode':7,'errorCode':'PROCESS_EXIT_NONZERO','output':{'partial':True}})
    assert response.status_code==200
    execution=client.get(f'/api/v1/executions/{eid}').json()
    assert execution['status']=='FAILED'
    assert execution['outputSnapshot']=={'partial':True}

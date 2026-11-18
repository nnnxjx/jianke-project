from fastapi.testclient import TestClient

from local_api import LOCAL_API_HOST, LOCAL_API_PORT, create_local_app


def test_local_health_is_loopback_service_health_not_platform_online_state():
    client = TestClient(create_local_app())
    response = client.get('/health')
    assert response.status_code == 200
    assert response.json() == {'status': 'ok', 'agentStatus': 'UNBOUND', 'executionStatus': 'IDLE'}


def test_local_api_exposes_status_but_no_remote_task_control_or_shell():
    client = TestClient(create_local_app())
    assert client.get('/status').json() == {'agentStatus': 'UNBOUND', 'executionStatus': 'IDLE', 'agentId': None}
    assert client.post('/tasks').status_code == 404
    assert client.post('/run').status_code == 404
    assert client.post('/shell').status_code == 404


def test_local_api_defaults_to_loopback_and_reflects_runtime_status():
    assert LOCAL_API_HOST == '127.0.0.1'
    assert LOCAL_API_PORT == 8765
    client = TestClient(create_local_app(lambda: {'agentStatus': 'ONLINE', 'executionStatus': 'RUNNING', 'agentId': 'agent-1'}))
    assert client.get('/status').json() == {'agentStatus': 'ONLINE', 'executionStatus': 'RUNNING', 'agentId': 'agent-1'}


def test_local_bind_endpoint_returns_only_machine_identity_not_center_token():
    received = {}

    def bind_handler(payload):
        received.update(payload)
        return {'agentId': 'agent-2', 'name': payload['name'], 'bound': True}

    client = TestClient(create_local_app(bind_handler=bind_handler))
    response = client.post('/bind', json={'code': 'ONE-TIME-CODE', 'name': 'worker-2', 'fingerprint': 'fp-2'})
    assert response.status_code == 200
    assert response.json() == {'agentId': 'agent-2', 'name': 'worker-2', 'bound': True}
    assert 'token' not in response.json()
    assert received['code'] == 'ONE-TIME-CODE'

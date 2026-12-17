import json

import pytest

from agent_client import AgentHttpClient, AgentHttpConfig
from agent_service import bind_machine
from credential_store import AgentCredentials, CredentialStore


class TestProtector:
    def protect(self, raw: bytes) -> bytes:
        return bytes(value ^ 0xA5 for value in raw)

    def unprotect(self, raw: bytes) -> bytes:
        return bytes(value ^ 0xA5 for value in raw)


def test_bound_credentials_are_protected_on_disk_and_can_be_revoked(tmp_path):
    path = tmp_path / 'config' / 'credentials.bin'
    store = CredentialStore(path, TestProtector())
    credentials = AgentCredentials(base_url='https://platform.test', agent_id='agent-1', token='secret-token', name='worker-1', fingerprint='fingerprint-1')
    store.save(credentials)
    assert b'secret-token' not in path.read_bytes()
    assert store.load() == credentials
    store.clear()
    assert store.load() is None


def test_bind_code_is_exchanged_with_center_and_returns_agent_credentials():
    seen = {}

    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self): return b'{"agentId":"agent-1","token":"agent-token"}'

    def opener(request, timeout):
        seen['url'] = request.full_url
        seen['method'] = request.method
        seen['payload'] = json.loads(request.data.decode())
        return Response()

    client = AgentHttpClient(AgentHttpConfig('https://platform.test'), opener)
    result = client.bind(code='BIND-CODE', name='worker-1', fingerprint='fingerprint-1', agent_version='0.1.0', capabilities={'interactiveSession': True}, browsers={'chrome': {'version': 'stable'}})
    assert seen['url'] == 'https://platform.test/api/v1/agents/bind/complete'
    assert seen['method'] == 'POST'
    assert seen['payload']['code'] == 'BIND-CODE'
    assert result == {'agentId': 'agent-1', 'token': 'agent-token'}


@pytest.mark.parametrize("server_name", [None, "original-machine"])
def test_binding_orchestration_persists_returned_token_in_protected_store(tmp_path, server_name):
    class CenterClient:
        def bind(self, **payload):
            assert payload['code'] == 'BIND-CODE'
            return {'agentId': 'agent-2', 'token': 'another-secret', 'name': server_name}

    store = CredentialStore(tmp_path / 'credentials.bin', TestProtector())
    result = bind_machine(CenterClient(), store, base_url='https://platform.test', code='BIND-CODE', name='worker-2', fingerprint='fp-2')
    expected_name = server_name or 'worker-2'
    assert result == {'agentId': 'agent-2', 'name': expected_name, 'bound': True}
    assert store.load().name == expected_name
    assert store.load().token == 'another-secret'
    assert b'another-secret' not in store.path.read_bytes()

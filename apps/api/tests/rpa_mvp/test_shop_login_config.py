from test_shop_routing_api import shop_client, bind, publish, enable
from test_shop_directory_api import upstream
from cryptography.fernet import Fernet


def test_login_config_never_echoes_password_and_only_current_lease_reads_it(shop_client, monkeypatch):
    client = shop_client
    key = Fernet.generate_key().decode()
    from dataclasses import replace
    client.app.state.shop_directory.settings=replace(client.app.state.shop_directory.settings,shop_credential_encryption_key=key)
    configured = client.put('/api/v1/shops/003/login-config', params={'username':'tester'}, json={
        'expectedRevision': 0, 'loginMethod':'PASSWORD', 'loginAccount':'test-account',
        'loginPhone':'13800138000', 'otpChannelId':'channel-test', 'password':'not-in-public-output',
    })
    assert configured.status_code == 200
    assert 'not-in-public-output' not in configured.text
    assert configured.json()['hasPassword'] is True
    assert client.get('/api/v1/shops/003/login-config').json()['loginAccount'] == 'test-account'
    agent = bind(client,'agent-a')
    process_id = publish(client,'login-test')
    assert enable(client,process_id).status_code == 200
    task = client.post(f'/svc/processes/{process_id}/tasks',json={'originType':'003'}).json()
    claim = client.post('/api/v1/executions/claim',json={'agentId':agent}).json()
    lease = {'agentId':agent,'leaseToken':claim['lease']['token'],'leaseGeneration':claim['lease']['generation']}
    url = f"/api/v1/executions/{task['executionId']}/shop-login-context"
    assert client.post(url,json={**lease,'leaseToken':'invalid'}).status_code == 409
    context=client.post(url,json=lease)
    assert context.status_code == 200
    assert context.json()['password'] == 'not-in-public-output'
    assert context.json()['originType'] == '003'
    logs=client.get(f"/api/v1/executions/{task['executionId']}/logs").text
    assert 'not-in-public-output' not in logs


def test_login_update_requires_username_revision_and_configured_key(shop_client):
    client=shop_client
    body={'expectedRevision':0,'loginMethod':'PASSWORD','loginAccount':'test','password':'secret-value'}
    assert client.put('/api/v1/shops/003/login-config',json=body).json()['code']=='USERNAME_REQUIRED'
    no_key=client.put('/api/v1/shops/003/login-config',params={'username':'tester'},json=body)
    assert no_key.status_code==422 and no_key.json()['code']=='SHOP_CREDENTIAL_KEY_REQUIRED'
    assert client.get('/api/v1/shops/003/login-config').json()['revision']==0


def test_nacos_credential_reference_is_not_a_public_password(shop_client):
    client=shop_client
    from dataclasses import replace
    client.app.state.shop_directory.settings=replace(client.app.state.shop_directory.settings,shop_credential_values={'shop003':'in-memory-secret'})
    response=client.put('/api/v1/shops/003/login-config',params={'username':'tester'},json={
        'expectedRevision':0,'loginMethod':'PASSWORD','credentialRef':'nacos:shop003'})
    assert response.status_code==200
    assert 'in-memory-secret' not in response.text
    conflict=client.put('/api/v1/shops/003/login-config',params={'username':'tester'},json={
        'expectedRevision':0,'loginMethod':'MANUAL'})
    assert conflict.status_code==409

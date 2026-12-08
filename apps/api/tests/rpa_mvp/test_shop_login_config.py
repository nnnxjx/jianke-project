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
    # The password form's phone is management display data, not an OTP binding.
    assert client.get('/api/v1/shops/003/login-config').json()['loginPhone'] == '13800138000'
    assert context.json()['loginPhone'] == ''
    assert context.json()['otpChannelId'] is None
    logs=client.get(f"/api/v1/executions/{task['executionId']}/logs").text
    assert 'not-in-public-output' not in logs


def test_login_update_requires_username_revision_and_configured_key(shop_client):
    client=shop_client
    body={'expectedRevision':0,'loginMethod':'PASSWORD','loginAccount':'test','password':'secret-value'}
    assert client.put('/api/v1/shops/003/login-config',json=body).json()['code']=='USERNAME_REQUIRED'
    no_key=client.put('/api/v1/shops/003/login-config',params={'username':'tester'},json=body)
    assert no_key.status_code==422 and no_key.json()['code']=='SHOP_CREDENTIAL_KEY_REQUIRED'
    assert client.get('/api/v1/shops/003/login-config').json()['revision']==0


def test_credential_reference_is_rejected_and_never_persisted(shop_client):
    client=shop_client
    response=client.put('/api/v1/shops/003/login-config',params={'username':'tester'},json={
        'expectedRevision':0,'loginMethod':'PASSWORD','credentialRef':'nacos:shop003'})
    assert response.status_code==422
    assert response.json()['code']=='REQUEST_VALIDATION_FAILED'
    assert client.get('/api/v1/shops/003/login-config').json()['revision']==0


def test_login_summaries_are_batched_metadata_only_and_include_unbound_shops(shop_client):
    client = shop_client
    assert client.get('/api/v1/shop-login-configs').json() == {'items': []}
    from dataclasses import replace
    client.app.state.shop_directory.settings = replace(
        client.app.state.shop_directory.settings,
        shop_credential_encryption_key=Fernet.generate_key().decode())
    response = client.put('/api/v1/shops/003/login-config', params={'username': 'tester'}, json={
        'expectedRevision': 0, 'loginMethod': 'PASSWORD', 'loginAccount': 'private-account',
        'loginPhone': '13800138000', 'otpChannelId': 'private-channel', 'password': 'private-password'})
    assert response.status_code == 200
    assert client.put('/api/v1/shops/010/login-config', params={'username': 'tester'}, json={
        'expectedRevision': 0, 'loginMethod': 'MANUAL'}).status_code == 200
    result = client.get('/api/v1/shop-login-configs')
    assert result.status_code == 200
    assert result.json() == {'items': [
        {'originType': '003', 'loginMethod': 'PASSWORD', 'revision': 1, 'hasPassword': True},
        {'originType': '010', 'loginMethod': 'MANUAL', 'revision': 1, 'hasPassword': False},
    ]}
    for private in ('private-account', '13800138000', 'private-channel', 'private-password', 'credentialRef', 'passwordCiphertext'):
        assert private not in result.text
    # Summary reads do not depend on upstream availability or perform N per-shop reads.
    client.app.state.shop_directory.list_shops = lambda **_: (_ for _ in ()).throw(AssertionError('unexpected upstream read'))
    assert client.get('/api/v1/shop-login-configs').json() == result.json()


def test_login_summaries_and_account_edit_preserve_database_ciphertext(shop_client):
    client = shop_client
    from dataclasses import replace
    from sqlalchemy import select
    from app.rpa_platform.schema import shop_login_config
    key=Fernet.generate_key().decode()
    client.app.state.shop_directory.settings = replace(
        client.app.state.shop_directory.settings, shop_credential_encryption_key=key)
    body = {'expectedRevision': 0, 'loginMethod': 'PASSWORD', 'loginAccount': 'old', 'password':'database-only-secret'}
    assert client.put('/api/v1/shops/003/login-config', params={'username': 'tester'}, json=body).status_code == 200
    with client.app.state.rpa_repository.engine.connect() as conn:
        before=conn.execute(select(shop_login_config.c.password_ciphertext)).scalar_one()
    assert before and before!='database-only-secret'
    assert client.put('/api/v1/shops/003/login-config', params={'username': 'tester'}, json={
        'expectedRevision': 1, 'loginMethod': 'PASSWORD', 'loginAccount': 'new'}).status_code == 200
    with client.app.state.rpa_repository.engine.connect() as conn:
        after=conn.execute(select(shop_login_config.c.password_ciphertext)).scalar_one()
    result = client.get('/api/v1/shop-login-configs')
    assert result.json()['items'] == [{'originType': '003', 'loginMethod': 'PASSWORD', 'revision': 2, 'hasPassword': True}]
    assert after==before
    assert 'credentialRef' not in client.get('/api/v1/shops/003/login-config').text
    assert 'database-only-secret' not in result.text


def test_password_display_phone_is_optional_roundtrips_and_can_be_cleared(shop_client):
    client = shop_client
    from dataclasses import replace
    client.app.state.shop_directory.settings = replace(
        client.app.state.shop_directory.settings, shop_credential_encryption_key=Fernet.generate_key().decode())
    for revision, phone in enumerate(('', '13800138000', '')):
        body={'expectedRevision': revision, 'loginMethod': 'PASSWORD', 'loginAccount': 'user', 'loginPhone': phone}
        if revision == 0:
            body['password']='test-password'
        response = client.put('/api/v1/shops/003/login-config', params={'username': 'tester'}, json=body)
        assert response.status_code == 200
        assert client.get('/api/v1/shops/003/login-config').json()['loginPhone'] == phone
        assert response.json()['otpChannelId'] is None

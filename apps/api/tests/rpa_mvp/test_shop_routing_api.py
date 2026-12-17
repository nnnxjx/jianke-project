import io
from zipfile import ZipFile
import yaml

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.main import create_app
from app.otp.repository import OtpRepository
from app.otp.schema import metadata as otp_metadata
from app.rpa_platform.schema import metadata
from app.rpa_platform.repository import RpaPlatformRepository
from app.rpa_platform.shop_directory import ShopDirectoryClient
from app.config import Settings

from test_shop_directory_api import upstream


@pytest.fixture
def shop_client(tmp_path, upstream):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'routing.sqlite3'}")
    otp_metadata.create_all(engine)
    metadata.create_all(engine)
    repo = OtpRepository(engine)
    app = create_app(repo, rpa_repository=RpaPlatformRepository(engine))
    app.state.shop_directory = ShopDirectoryClient(Settings(
        shop_directory_enabled=True, shop_directory_url=upstream[1],
        shop_directory_username='test-user', shop_directory_password='test-secret'))
    with TestClient(app) as client:
        yield client
    engine.dispose()


def publish(client, code):
    manifest = {'code': code, 'version': '1.0.0', 'runtime': {'python': '3.12', 'entrypoint': 'main.py', 'lockfile': 'requirements.lock'},
                'parameters': {'type': 'object'}, 'browser': {'managedProfileSupported': True, 'supportedTypes': ['chrome']},
                'shopContext': {'platformCode': 'tmall'}}
    stream = io.BytesIO()
    with ZipFile(stream, 'w') as archive:
        archive.writestr('rpa.yaml', yaml.safe_dump(manifest))
        archive.writestr('main.py', "print('test')")
        archive.writestr('requirements.lock', '')
    response = client.post('/api/v1/processes/with-version', params={'username': 'tester'},
                           files={'package': ('p.zip', stream.getvalue(), 'application/zip')})
    assert response.status_code == 201
    return response.json()['process']['id']


def bind(client, name):
    code = client.post('/api/v1/agents/bind-codes', params={'username': 'tester'}).json()['code']
    response = client.post('/api/v1/agents/bind/complete', json={'code': code, 'name': name, 'fingerprint': name})
    assert response.status_code == 201
    return response.json()['agentId']


def enable(client, process_id, revision=1):
    return client.patch(f'/api/v1/processes/{process_id}/routing', params={'username': 'tester'}, json={
        'policy': 'SHOP_AFFINITY', 'expectedRevision': revision,
        'config': {'platform': 'tmall', 'browserType': 'chrome'},
    })


def test_same_shop_two_processes_share_agent_and_profile(shop_client):
    client = shop_client
    first_agent = bind(client, 'agent-a')
    first_process = publish(client, 'shop-a')
    assert enable(client, first_process).status_code == 200
    first = client.post(f'/svc/processes/{first_process}/tasks', json={'originType': '003', 'agentId': first_agent, 'requestId': 'one'})
    assert first.status_code == 201
    second_agent = bind(client, 'agent-b')
    second_process = publish(client, 'shop-b')
    assert enable(client, second_process).status_code == 200
    second = client.post(f'/svc/processes/{second_process}/tasks', json={'originType': '003', 'requestId': 'two'})
    assert second.status_code == 201
    assert first.json()['agentId'] == second.json()['agentId'] == first_agent
    bindings = client.get('/api/v1/shop-agent-bindings').json()['items']
    assert len(bindings) == 1 and bindings[0]['originType'] == '003'
    first_plan = client.get('/api/v1/task-plans/' + first.json()['taskPlanId']).json()
    second_plan = client.get('/api/v1/task-plans/' + second.json()['taskPlanId']).json()
    assert first_plan['profileId'] == second_plan['profileId'] == bindings[0]['profileId']
    assert client.post('/api/v1/executions/claim', json={'agentId': second_agent}).json()['execution'] is None
    claim = client.post('/api/v1/executions/claim', json={'agentId': first_agent}).json()
    assert claim['browser']['managedProfile'] is True
    assert claim['browser']['originType'] == '003'
    assert claim['browser']['profileId'] == first_plan['profileId']


def test_affinity_offline_agent_remains_target_and_manual_conflict_is_rejected(shop_client):
    client = shop_client
    agent = bind(client, 'agent-a')
    other = bind(client, 'agent-b')
    process_id = publish(client, 'shop-offline')
    assert enable(client, process_id).status_code == 200
    first = client.post(f'/svc/processes/{process_id}/tasks', json={'originType': '003', 'agentId': agent, 'requestId': 'one'})
    assert first.status_code == 201
    assert client.post(f'/api/v1/agents/{agent}/pause-receive', params={'username': 'tester'}).status_code == 200
    waiting = client.post(f'/svc/processes/{process_id}/tasks', json={'originType': '003', 'requestId': 'two'})
    assert waiting.json()['agentId'] == agent
    conflict = client.post(f'/svc/processes/{process_id}/tasks', json={'originType': '003', 'agentId': other})
    assert conflict.status_code == 409 and conflict.json()['code'] == 'SHOP_AGENT_CONFLICT'
    assert client.post('/api/v1/executions/claim', json={'agentId': other}).json()['execution'] is None


def test_origin_required_and_no_agent_failure_leave_no_binding(shop_client):
    client = shop_client
    process_id = publish(client, 'shop-invalid')
    assert enable(client, process_id).status_code == 200
    missing = client.post(f'/svc/processes/{process_id}/tasks', json={})
    assert missing.status_code == 422 and missing.json()['code'] == 'SHOP_IDENTITY_REQUIRED'
    none_available = client.post(f'/svc/processes/{process_id}/tasks', json={'originType': '003'})
    assert none_available.status_code == 409 and none_available.json()['code'] == 'NO_AVAILABLE_AGENT'
    assert client.get('/api/v1/shop-agent-bindings').json()['items'] == []


def test_policy_revision_conflict_and_existing_plan_keeps_snapshot(shop_client):
    client = shop_client
    bind(client, 'agent-a')
    process_id = publish(client, 'shop-policy')
    assert enable(client, process_id).status_code == 200
    assert enable(client, process_id).json()['code'] == 'ROUTING_REVISION_CHANGED'
    first = client.post(f'/svc/processes/{process_id}/tasks', json={'originType': '003', 'requestId': 'one'})
    assert first.status_code == 201
    changed = client.patch(f'/api/v1/processes/{process_id}/routing', params={'username': 'tester'},
                           json={'policy': 'LOAD_BALANCED', 'config': {}, 'expectedRevision': 2})
    assert changed.status_code == 200
    plan = client.get('/api/v1/task-plans/' + first.json()['taskPlanId']).json()
    assert plan['routingPolicy'] == 'SHOP_AFFINITY' and plan['originType'] == '003'


def test_web_affinity_creates_fixed_immediate_and_scheduled_tasks(shop_client):
    from datetime import datetime, timezone, timedelta
    client = shop_client
    agent = bind(client, 'agent-a')
    process_id = publish(client, 'shop-web')
    assert enable(client, process_id).status_code == 200
    body = {'processId': process_id, 'originType': '003', 'name': 'web', 'triggerType': 'IMMEDIATE'}
    first = client.post('/api/v1/task-plans', params={'username': 'tester'}, headers={'X-Request-Id': 'web-once'}, json=body)
    replay = client.post('/api/v1/task-plans', params={'username': 'tester'}, headers={'X-Request-Id': 'web-once'}, json=body)
    assert first.status_code == replay.status_code == 201
    assert first.json()['id'] == replay.json()['id']
    assert first.json()['agentId'] == agent
    due = datetime.now(timezone.utc) + timedelta(minutes=5)
    scheduled = client.post('/api/v1/task-plans', params={'username': 'tester'}, json={
        **body, 'triggerType': 'SCHEDULED', 'scheduledAt': due.isoformat()})
    assert scheduled.status_code == 201
    scheduler = __import__('app.rpa_platform.scheduler', fromlist=['Scheduler']).Scheduler(client.app.state.rpa_repository)
    scheduler.tick((due + timedelta(seconds=1)).replace(tzinfo=None))
    execution = next(e for e in client.get('/api/v1/executions').json()['items'] if e['planId'] == scheduled.json()['id'])
    assert execution['agentId'] == agent


def test_shop_migration_requires_drain_confirmation_and_preserves_history(shop_client):
    client=shop_client
    agent=bind(client,'agent-a'); other=bind(client,'agent-b')
    process_id=publish(client,'migration')
    assert enable(client,process_id).status_code==200
    first=client.post(f'/svc/processes/{process_id}/tasks',json={'originType':'003','agentId':agent}).json()
    binding=client.get('/api/v1/shop-agent-bindings').json()['items'][0]
    url=f"/api/v1/shop-agent-bindings/{binding['id']}"
    start=client.post(url+'/migrations',params={'username':'tester'},json={'targetAgentId':other,'expectedRevision':1,'requestId':'move-1'})
    assert start.status_code==200
    migration=start.json()['migrationId']
    confirm={'migrationId':migration,'expectedRevision':1,'oldEnvironmentStopped':True,'targetLoginVerified':True}
    assert client.post(url+'/migration-completions',params={'username':'tester'},json=confirm).status_code==409
    assert client.post('/api/v1/executions/'+first['executionId']+'/cancel',params={'username':'tester'}).status_code==200
    completed=client.post(url+'/migration-completions',params={'username':'tester'},json=confirm)
    assert completed.status_code==200
    assert completed.json()['revision']==2
    replay=client.post(url+'/migration-completions',params={'username':'tester'},json=confirm)
    assert replay.status_code==200 and replay.json()['revision']==2
    second=client.post(f'/svc/processes/{process_id}/tasks',json={'originType':'003'}).json()
    assert second['agentId']==other
    old=client.get('/api/v1/executions/'+first['executionId']).json()
    assert old['status']=='CANCELLED' and old['agentId']==agent


def test_idempotency_key_cannot_replay_a_different_shop_task(shop_client):
    client=shop_client;bind(client,'agent-a');process_id=publish(client,'request-conflict')
    assert enable(client,process_id).status_code==200
    url=f'/svc/processes/{process_id}/tasks'
    first=client.post(url,json={'originType':'003','requestId':'same-request'})
    assert first.status_code==201
    conflict=client.post(url,json={'originType':'010','requestId':'same-request'})
    assert conflict.status_code==409 and conflict.json()['code']=='REQUEST_ID_CONFLICT'


def test_removed_shop_cannot_start_already_queued_execution(shop_client,upstream):
    client=shop_client;agent=bind(client,'agent-a');process_id=publish(client,'removed-shop')
    assert enable(client,process_id).status_code==200
    task=client.post(f'/svc/processes/{process_id}/tasks',json={'originType':'003'}).json()
    upstream[0]['payload']={'success':True,'data':[]}
    client.app.state.shop_directory._deadline=0
    claim=client.post('/api/v1/executions/claim',json={'agentId':agent})
    assert claim.status_code == 200 and claim.json()['execution'] is None
    execution = client.get('/api/v1/executions/' + task['executionId']).json()
    assert execution['status'] == 'FAILED' and execution['errorCode'] == 'SHOP_NOT_FOUND'


def test_claim_skips_stale_binding_and_logs_failure(shop_client):
    from app.rpa_platform.schema import shop_agent_binding

    client = shop_client
    agent = bind(client, 'agent-a')
    process = publish(client, 'stale-binding')
    assert enable(client, process).status_code == 200
    first = client.post(f'/svc/processes/{process}/tasks', json={'originType': '003'}).json()
    ordinary = publish(client, 'ordinary')
    second = client.post(f'/svc/processes/{ordinary}/tasks', json={'agentId': agent}).json()
    with client.app.state.rpa_repository.engine.begin() as conn:
        conn.execute(shop_agent_binding.update().values(revision=shop_agent_binding.c.revision + 1))

    claim = client.post('/api/v1/executions/claim', json={'agentId': agent})
    assert claim.status_code == 200
    assert claim.json()['execution']['id'] == second['executionId']
    url = '/api/v1/executions/' + first['executionId']
    execution = client.get(url).json()
    assert execution['status'] == 'FAILED'
    assert execution['errorCode'] == 'SHOP_BINDING_REVISION_CHANGED'
    assert execution['finishedAt'] and execution['startedAt'] is None
    logs = client.get(url + '/logs?logSource=PLATFORM&event=execution.shop_validation_failed').json()
    assert len(logs['items']) == 1


@pytest.mark.parametrize('error_code', [1205, 1213])
def test_claim_restarts_transaction_after_lock_error(shop_client, error_code):
    from sqlalchemy import event
    from sqlalchemy.exc import OperationalError

    agent = bind(shop_client, 'agent-a')
    process = publish(shop_client, 'retry-claim')
    task = shop_client.post(f'/svc/processes/{process}/tasks', json={'agentId': agent}).json()
    engine = shop_client.app.state.rpa_repository.engine
    transactions = []

    def fail_first_log(conn, cursor, statement, parameters, context, executemany):
        # 租约已写入，只有回滚整个事务才能再次领取同一执行。
        if statement.lower().startswith('insert into execution_log'):
            transaction = conn.get_transaction()
            if transaction not in transactions:
                transactions.append(transaction)
                if len(transactions) == 1:
                    raise OperationalError(statement, None, Exception(error_code))

    event.listen(engine, 'before_cursor_execute', fail_first_log)
    try:
        response = shop_client.post('/api/v1/executions/claim', json={'agentId': agent})
    finally:
        event.remove(engine, 'before_cursor_execute', fail_first_log)
    assert len(transactions) == 2
    assert response.json()['execution']['id'] == task['executionId']
    assert response.json()['lease']['generation'] == 1


@pytest.mark.parametrize('condition', ['migration', 'maintenance', 'directory', 'unknown'])
def test_claim_isolates_shop_errors_and_retries_only_temporary_issues(shop_client, upstream, condition, monkeypatch):
    from app.rpa_platform.schema import shop_agent_binding, shop_browser_profile

    client = shop_client
    agent = bind(client, 'agent-a')
    process = publish(client, 'waiting-shop')
    assert enable(client, process).status_code == 200
    first = client.post(f'/svc/processes/{process}/tasks', json={'originType': '003'}).json()
    ordinary = publish(client, 'ordinary')
    second = client.post(f'/svc/processes/{ordinary}/tasks', json={'agentId': agent}).json()
    clock = 100.0
    monkeypatch.setattr('app.rpa_platform.repository.monotonic', lambda: clock)

    def set_available(available):
        if condition == 'unknown':
            def invalid_directory():
                raise ValueError('unexpected directory validation detail')
            monkeypatch.setattr(client.app.state.shop_directory, 'list_shops', invalid_directory)
            return
        if condition == 'directory':
            upstream[0]['status'] = 200 if available else 503
            client.app.state.shop_directory._deadline = 0
            return
        with client.app.state.rpa_repository.engine.begin() as conn:
            if condition == 'migration':
                conn.execute(shop_agent_binding.update().values(status='ACTIVE' if available else 'MIGRATING'))
            else:
                conn.execute(shop_browser_profile.update().values(status='READY' if available else 'MAINTENANCE'))

    def claim():
        response = client.post('/api/v1/executions/claim', json={'agentId': agent})
        assert response.status_code == 200
        return response.json()['execution']

    set_available(False)
    assert claim()['id'] == second['executionId']
    if condition in ('maintenance', 'unknown'):
        failed = client.get('/api/v1/executions/' + first['executionId']).json()
        assert failed['status'] == 'FAILED'
        assert failed['errorCode'] == ('SHOP_VALIDATION_FAILED' if condition == 'unknown'
                                       else 'SHOP_BINDING_REVISION_CHANGED')
        return
    assert client.get('/api/v1/executions/' + first['executionId']).json()['status'] == 'QUEUED'
    set_available(True)
    if condition == 'directory':
        calls = len(upstream[0]['calls'])
        assert claim() is None
        assert len(upstream[0]['calls']) == calls
        clock += 5
    assert claim()['id'] == first['executionId']


def test_scheduled_shop_wait_does_not_block_unrelated_due_plan(shop_client):
    from datetime import datetime,timezone,timedelta
    client=shop_client;agent=bind(client,'agent-a');other=bind(client,'agent-b')
    process_id=publish(client,'schedule-wait');assert enable(client,process_id).status_code==200
    due=datetime.now(timezone.utc)+timedelta(minutes=5)
    body={'processId':process_id,'name':'due','triggerType':'SCHEDULED','scheduledAt':due.isoformat()}
    first=client.post('/api/v1/task-plans',params={'username':'tester'},json={**body,'originType':'003','agentId':agent})
    second=client.post('/api/v1/task-plans',params={'username':'tester'},json={**body,'originType':'010','agentId':other})
    assert first.status_code==second.status_code==201
    binding=next(b for b in client.get('/api/v1/shop-agent-bindings').json()['items'] if b['originType']=='003')
    started=client.post(f"/api/v1/shop-agent-bindings/{binding['id']}/migrations",params={'username':'tester'},json={
        'targetAgentId':other,'expectedRevision':1,'requestId':'scheduled-move'})
    assert started.status_code==200
    from app.rpa_platform.scheduler import Scheduler
    Scheduler(client.app.state.rpa_repository).tick((due+timedelta(seconds=1)).replace(tzinfo=None))
    executions=client.get('/api/v1/executions').json()['items']
    assert not any(e['planId']==first.json()['id'] for e in executions)
    assert any(e['planId']==second.json()['id'] for e in executions)


def test_shop_name_conflict_does_not_create_wrong_identity_task(shop_client):
    client=shop_client;bind(client,'agent-a');process_id=publish(client,'wrong-name')
    assert enable(client,process_id).status_code==200
    result=client.post(f'/svc/processes/{process_id}/tasks',json={'originType':'003','parameters':{'shopName':'Wrong shop'}})
    assert result.status_code==422 and result.json()['code']=='SHOP_IDENTITY_CONFLICT'
    assert client.get('/api/v1/shop-agent-bindings').json()['items']==[]


def test_cron_affinity_keeps_profile_and_does_not_repeat_tick(shop_client):
    from datetime import datetime
    client=shop_client;agent=bind(client,'agent-a');process_id=publish(client,'shop-cron')
    assert enable(client,process_id).status_code==200
    plan=client.post('/api/v1/task-plans',params={'username':'tester'},json={
        'processId':process_id,'originType':'003','name':'cron','triggerType':'CRON','cronExpression':'0 * * * *','agentId':agent})
    assert plan.status_code==201
    repo=client.app.state.rpa_repository
    now=datetime(2026,12,3,8,1)
    repo.advance_plan(plan.json()['id'],datetime(2026,12,3,8,0))
    from app.rpa_platform.scheduler import Scheduler
    assert Scheduler(repo).tick(now)==1
    assert Scheduler(repo).tick(now)==0
    execution=next(e for e in client.get('/api/v1/executions').json()['items'] if e['planId']==plan.json()['id'])
    assert execution['agentId']==agent


def test_profile_maintenance_context_exports_no_password_and_has_target_generation(shop_client):
    client=shop_client;agent=bind(client,'agent-a');other=bind(client,'agent-b')
    process_id=publish(client,'profile-export');assert enable(client,process_id).status_code==200
    client.post(f'/svc/processes/{process_id}/tasks',json={'originType':'003','agentId':agent})
    binding=client.get('/api/v1/shop-agent-bindings').json()['items'][0]
    url=f"/api/v1/shop-agent-bindings/{binding['id']}"
    context=client.get(url+'/profile-context')
    assert context.status_code==200
    assert context.json()['agentId']==agent
    assert context.json()['profile']['generation']==1
    assert 'password' not in context.text and 'profileDir' not in context.text
    assert client.post(url+'/migrations',params={'username':'tester'},json={
        'targetAgentId':other,'expectedRevision':1,'requestId':'export-target'}).status_code==200
    target=client.get(url+'/profile-context',params={'migrationTarget':'true'}).json()
    assert target['agentId']==other
    assert target['profile']['generation']==2

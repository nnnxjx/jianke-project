from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.rpa_platform import repository as repository_module
from app.rpa_platform.repository import RpaPlatformRepository
from app.rpa_platform.schema import execution_log, metadata
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool


AGENT_ID = 'A' * 26
NOW = datetime(2026, 11, 4, 6, 0, 0)


def setup_repo(monkeypatch):
    now = [NOW]
    monkeypatch.setattr(repository_module, 'utc_now', lambda: now[0])
    engine = create_engine('sqlite+pysqlite:///:memory:', poolclass=StaticPool,
                           connect_args={'check_same_thread': False})
    metadata.create_all(engine)
    repo = RpaPlatformRepository(engine)
    process = repo.create_process(code='presence', name='presence', created_by='alice')
    version = repo.publish_version(process_id=process.id, version='1.0.0', artifact_key='x.zip',
        artifact_sha256='a' * 64, artifact_size=1, manifest={}, parameter_schema={}, created_by='alice')
    _, bind_code, _ = repo.create_bind_code('alice')
    agent_id, token = repo.bind_agent(code=bind_code, name='worker', fingerprint='fingerprint')
    plan_id, bound_version = repo.create_task_plan(process_id=process.id, process_version_id=version.id,
        agent_id=agent_id, name='once', trigger_type='IMMEDIATE', created_by='alice')
    execution, _ = repo.create_execution(plan_id=plan_id, request_id='request-1',
        process_version_id=bound_version, artifact_sha256='a' * 64, input_snapshot={}, actor_id='alice')
    return repo, now, agent_id, token, execution['id']


def test_expired_claim_fails_and_is_not_claimed_again_when_agent_returns(monkeypatch):
    repo, now, agent_id, token, execution_id = setup_repo(monkeypatch)
    first = repo.claim_execution(agent_id=agent_id, lease_seconds=30)
    assert first[0]['id'] == execution_id
    now[0] += timedelta(seconds=31)
    repo.heartbeat_agent(agent_id, token)

    second = repo.claim_execution(agent_id=agent_id, lease_seconds=30)
    assert second is None
    execution = repo.get_execution(execution_id)
    assert execution['status'] == 'FAILED'
    assert execution['error_code'] == 'AGENT_LEASE_EXPIRED'
    assert execution['lease_generation'] == first[0]['lease_generation']
    with repo.engine.connect() as conn:
        events = conn.execute(select(execution_log.c.event).where(
            execution_log.c.execution_id == execution_id).order_by(execution_log.c.seq)).scalars().all()
    assert events == ['execution.created', 'execution.claimed', 'execution.running', 'execution.lease_expired_failed']


def test_expired_started_execution_becomes_failed_and_is_not_replayed(monkeypatch):
    repo, now, agent_id, token, execution_id = setup_repo(monkeypatch)
    lease = repo.claim_execution(agent_id=agent_id, lease_seconds=30)
    repo.update_execution_status(execution_id=execution_id, agent_id=agent_id, token=lease[1],
        generation=lease[0]['lease_generation'], status='RUNNING')
    now[0] += timedelta(seconds=31)
    repo.heartbeat_agent(agent_id, token)

    assert repo.claim_execution(agent_id=agent_id) is None
    execution = repo.get_execution(execution_id)
    assert execution['status'] == 'FAILED'
    assert execution['error_code'] == 'AGENT_LEASE_EXPIRED'
    assert execution['finished_at'] == now[0]
    assert repo.get_execution(execution_id)['attempt'] == 1
    with repo.engine.connect() as conn:
        events = conn.execute(select(execution_log.c.event).where(
            execution_log.c.execution_id == execution_id).order_by(execution_log.c.seq)).scalars().all()
    assert events[-1] == 'execution.lease_expired_failed'


def test_stale_agent_is_shown_offline_and_cannot_claim(monkeypatch):
    repo, now, agent_id, token, _ = setup_repo(monkeypatch)
    now[0] += timedelta(seconds=repository_module.AGENT_HEARTBEAT_TIMEOUT_SECONDS + 1)

    agent = next(item for item in repo.list_agents() if item['id'] == agent_id)
    assert agent['status'] == 'OFFLINE'
    with pytest.raises(ValueError, match='AGENT_NOT_READY'):
        repo.claim_execution(agent_id=agent_id)

    repo.heartbeat_agent(agent_id, token)
    agent = next(item for item in repo.list_agents() if item['id'] == agent_id)
    assert agent['status'] == 'ONLINE'


def test_claim_refuses_to_route_queued_execution_to_offline_bound_agent(monkeypatch):
    repo, now, agent_id, _token, execution_id = setup_repo(monkeypatch)
    now[0] += timedelta(seconds=repository_module.AGENT_HEARTBEAT_TIMEOUT_SECONDS + 1)
    with pytest.raises(ValueError, match='AGENT_NOT_READY'):
        repo.claim_execution(agent_id=agent_id)
    assert repo.get_execution(execution_id)['status'] == 'QUEUED'


def test_stale_heartbeat_recovers_lease_before_lease_timeout(monkeypatch):
    repo, now, agent_id, token, execution_id = setup_repo(monkeypatch)
    lease = repo.claim_execution(agent_id=agent_id, lease_seconds=600)
    assert lease[0]['id'] == execution_id
    now[0] += timedelta(seconds=repository_module.AGENT_HEARTBEAT_TIMEOUT_SECONDS + 1)

    with pytest.raises(ValueError, match='AGENT_NOT_READY'):
        repo.claim_execution(agent_id=agent_id)
    execution = repo.get_execution(execution_id)
    assert execution['status'] == 'FAILED'
    assert execution['lease_until'] is None
    assert execution['error_code'] == 'AGENT_LEASE_EXPIRED'

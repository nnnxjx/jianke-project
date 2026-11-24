from datetime import datetime, timedelta

from sqlalchemy import create_engine, select
from sqlalchemy.dialects import mysql
from sqlalchemy.pool import StaticPool

from app.rpa_platform import repository as repo_module
from app.rpa_platform.repository import RpaPlatformRepository
from app.rpa_platform.schema import execution_log, metadata, task_execution


def create_execution(monkeypatch):
    now = [datetime(2026, 11, 4, 6)]
    monkeypatch.setattr(repo_module, 'utc_now', lambda: now[0])
    engine = create_engine('sqlite+pysqlite:///:memory:', poolclass=StaticPool,
                           connect_args={'check_same_thread': False})
    metadata.create_all(engine)
    repo = RpaPlatformRepository(engine)
    process = repo.create_process(code='minimal-status', name='minimal', created_by='tester')
    version = repo.publish_version(process_id=process.id, version='1.0.0', artifact_key='pkg',
        artifact_sha256='a' * 64, artifact_size=1, manifest={}, parameter_schema={}, created_by='tester')
    execution, _ = repo.create_execution(plan_id=None, request_id='minimal-request',
        process_version_id=version.id, artifact_sha256='a' * 64, input_snapshot={})
    return repo, now, execution['id']


def bind_and_claim(repo, now, execution_id, lease_seconds=60):
    _, code, _ = repo.create_bind_code('tester')
    agent_id, token = repo.bind_agent(code=code, name='worker', fingerprint='minimal-fingerprint')
    repo.heartbeat_agent(agent_id, token)
    claimed = repo.claim_execution(agent_id=agent_id, lease_seconds=lease_seconds)
    assert claimed[0]['id'] == execution_id
    return agent_id, token, claimed[1], claimed[0]['lease_generation']


def test_claim_enters_running_then_completes_and_failure_is_terminal(monkeypatch):
    repo, now, execution_id = create_execution(monkeypatch)
    agent, token, lease, generation = bind_and_claim(repo, now, execution_id)
    claimed = repo.get_execution(execution_id)
    assert claimed['status'] == 'RUNNING'
    assert claimed['started_at'] is not None
    assert repo.update_execution_status(execution_id=execution_id, agent_id=agent, token=lease,
        generation=generation, status='RUNNING') == 'RUNNING'
    assert repo.update_execution_status(execution_id=execution_id, agent_id=agent, token=lease,
        generation=generation, status='RUNNING') == 'RUNNING'
    assert repo.get_execution(execution_id)['started_at'] is not None
    assert repo.complete_execution(execution_id=execution_id, agent_id=agent, token=lease,
        generation=generation, status='FAILED', exit_code=1, error_code='PROCESS_EXIT_NONZERO') == 'FAILED'
    assert repo.get_execution(execution_id)['status'] == 'FAILED'
    import pytest
    with pytest.raises(ValueError, match='LEASE_INVALID'):
        repo.update_execution_status(execution_id=execution_id, agent_id=agent, token=lease,
            generation=generation, status='RUNNING')
    assert repo.get_execution(execution_id)['status'] == 'FAILED'


def test_claimed_expired_before_subprocess_start_fails_and_is_not_requeued(monkeypatch):
    repo, now, execution_id = create_execution(monkeypatch)
    agent, token, lease, _generation = bind_and_claim(repo, now, execution_id, lease_seconds=10)
    now[0] += timedelta(seconds=11)
    repo.recover_expired_leases()
    row = repo.get_execution(execution_id)
    assert row['status'] == 'FAILED'
    assert row['error_code'] == 'AGENT_LEASE_EXPIRED'
    assert row['finished_at'] == now[0]
    assert repo.claim_execution(agent_id=agent) is None


def test_started_expired_claim_becomes_failed_unknown_and_is_not_requeued(monkeypatch):
    repo, now, execution_id = create_execution(monkeypatch)
    agent, token, lease, generation = bind_and_claim(repo, now, execution_id, lease_seconds=10)
    repo.update_execution_status(execution_id=execution_id, agent_id=agent, token=lease,
        generation=generation, status='RUNNING')
    now[0] += timedelta(seconds=11)
    repo.recover_expired_leases()
    row = repo.get_execution(execution_id)
    assert row['status'] == 'FAILED'
    assert row['error_code'] == 'AGENT_LEASE_EXPIRED'
    assert row['finished_at'] == now[0]
    with repo.engine.connect() as conn:
        events = conn.execute(select(execution_log.c.event).where(
            execution_log.c.execution_id == execution_id).order_by(execution_log.c.seq)).scalars().all()
    assert events[-1] == 'execution.lease_expired_failed'


def test_status_contract_includes_pending_assignment(monkeypatch):
    from pathlib import Path
    repo, _now, execution_id = create_execution(monkeypatch)
    valid = {'PENDING_ASSIGNMENT', 'QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED', 'CANCELLED'}
    assert repo.get_execution(execution_id)['status'] in valid
    sql = (Path(__file__).resolve().parents[2] / 'migrations/007_rpa_mvp_schema.sql').read_text(encoding='utf-8')
    migration = (Path(__file__).resolve().parents[2] / 'migrations/011_minimal_execution_status.sql').read_text(encoding='utf-8')
    assert "status ENUM('QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED')" in sql
    pending_migration = (Path(__file__).resolve().parents[2] / 'migrations/012_pending_assignment.sql').read_text(encoding='utf-8')
    assert "ENUM('PENDING_ASSIGNMENT','QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED')" in pending_migration
    assert "MODIFY COLUMN agent_id VARCHAR(26) NULL" in pending_migration
    assert "WHERE status IN ('LEASED','PREPARING','CANCELLING') AND cancel_requested_at IS NOT NULL" in migration
    assert "ENUM('QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED')" in migration
    assert "WHERE status IN ('LEASED','PREPARING','CANCELLING') AND cancel_requested_at IS NULL" in migration
    assert not any(item in sql for item in ('ENUM(\'QUEUED\',\'LEASED\'', 'ENUM(\'QUEUED\',\'PREPARING\''))

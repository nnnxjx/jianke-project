from datetime import datetime, timedelta

from sqlalchemy import create_engine, select
from sqlalchemy.pool import StaticPool

from app.rpa_platform.repository import RpaPlatformRepository
from app.rpa_platform.scheduler import Scheduler
from app.rpa_platform.schema import metadata, task_execution, task_plan


def setup_repo():
    engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    metadata.create_all(engine)
    return RpaPlatformRepository(engine)


def test_scheduler_creates_one_due_execution_and_advances_cron():
    repo = setup_repo()
    process = repo.create_process(code="cron", name="cron", created_by="alice")
    version = repo.publish_version(process_id=process.id, version="1.0.0", artifact_key="x.zip", artifact_sha256="a" * 64, artifact_size=1, manifest={}, parameter_schema={}, created_by="alice")
    plan_id, _ = repo.create_task_plan(process_id=process.id, process_version_id=version.id, agent_id="A" * 26, name="cron", trigger_type="CRON", cron_expression="*/5 * * * *", created_by="alice")
    due = datetime(2026, 1, 1, 0, 0)
    repo.advance_plan(plan_id, due)
    scheduler = Scheduler(repo)
    assert scheduler.tick(due + timedelta(seconds=1)) == 1
    assert scheduler.tick(due + timedelta(seconds=2)) == 0
    with repo.engine.connect() as conn:
        executions = conn.execute(select(task_execution)).mappings().all()
        plan = conn.execute(select(task_plan).where(task_plan.c.id == plan_id)).mappings().one()
    assert len(executions) == 1
    assert plan["next_fire_at"] == datetime(2026, 1, 1, 0, 5)


def test_scheduler_leader_lease_has_single_owner(repo=None):
    repo = setup_repo()
    assert repo.try_acquire_scheduler_leader("pod-a") is True
    assert repo.try_acquire_scheduler_leader("pod-b") is False
    assert repo.try_acquire_scheduler_leader("pod-a") is True


def test_new_cron_plan_uses_next_shanghai_occurrence(monkeypatch):
    repo = setup_repo()
    process = repo.create_process(code="timezone", name="timezone", created_by="alice")
    version = repo.publish_version(process_id=process.id, version="1.0.0", artifact_key="x.zip", artifact_sha256="b" * 64, artifact_size=1, manifest={}, parameter_schema={}, created_by="alice")
    monkeypatch.setattr("app.rpa_platform.repository.utc_now", lambda: datetime(2026, 1, 1, 0, 0))
    plan_id, _ = repo.create_task_plan(process_id=process.id, process_version_id=version.id, agent_id="A" * 26, name="nine", trigger_type="CRON", cron_expression="0 9 * * *", created_by="alice")
    assert repo.get_task_plan(plan_id)["next_fire_at"] == datetime(2026, 1, 1, 1, 0)


def test_fire_once_coalesces_all_missed_occurrences():
    repo = setup_repo()
    process = repo.create_process(code="misfire", name="misfire", created_by="alice")
    version = repo.publish_version(process_id=process.id, version="1.0.0", artifact_key="x.zip", artifact_sha256="c" * 64, artifact_size=1, manifest={}, parameter_schema={}, created_by="alice")
    plan_id, _ = repo.create_task_plan(process_id=process.id, process_version_id=version.id, agent_id="A" * 26, name="hourly", trigger_type="CRON", cron_expression="0 * * * *", created_by="alice")
    repo.advance_plan(plan_id, datetime(2026, 1, 1, 0, 0))
    now = datetime(2026, 1, 1, 5, 30)
    assert Scheduler(repo).tick(now) == 1
    assert repo.get_task_plan(plan_id)["next_fire_at"] == datetime(2026, 1, 1, 6, 0)
    assert Scheduler(repo).tick(now) == 0


def test_scheduler_fails_expired_claim_without_requeueing(monkeypatch):
    from app.rpa_platform import repository as repo_module

    repo = setup_repo()
    now = [datetime(2026, 11, 4, 6, 0)]
    monkeypatch.setattr(repo_module, 'utc_now', lambda: now[0])
    process = repo.create_process(code='recover', name='recover', created_by='alice')
    version = repo.publish_version(process_id=process.id, version='1.0.0', artifact_key='x.zip',
        artifact_sha256='e' * 64, artifact_size=1, manifest={}, parameter_schema={}, created_by='alice')
    _, bind_code, _ = repo.create_bind_code('alice')
    agent_id, token = repo.bind_agent(code=bind_code, name='worker', fingerprint='recovery-fp')
    repo.heartbeat_agent(agent_id, token)
    plan_id, version_id = repo.create_task_plan(process_id=process.id, process_version_id=version.id,
        agent_id=agent_id, name='once', trigger_type='IMMEDIATE', created_by='alice')
    execution, _ = repo.create_execution(plan_id=plan_id, request_id='recovery-once',
        process_version_id=version_id, artifact_sha256='e' * 64, input_snapshot={}, actor_id='alice')
    first = repo.claim_execution(agent_id=agent_id, lease_seconds=10)
    assert first[0]['id'] == execution['id']
    now[0] += timedelta(seconds=11)
    assert Scheduler(repo).tick(now[0]) == 0
    second = repo.claim_execution(agent_id=agent_id)
    assert second is None
    row = repo.get_execution(execution['id'])
    assert row['status'] == 'FAILED'
    assert row['error_code'] == 'AGENT_LEASE_EXPIRED'


def test_scheduler_recovers_stale_agent_lease_before_expiry(monkeypatch):
    from app.rpa_platform import repository as repo_module

    repo = setup_repo()
    now = [datetime(2026, 11, 4, 6, 0)]
    monkeypatch.setattr(repo_module, 'utc_now', lambda: now[0])
    process = repo.create_process(code='heartbeat-recovery', name='heartbeat-recovery', created_by='alice')
    version = repo.publish_version(process_id=process.id, version='1.0.0', artifact_key='x.zip',
        artifact_sha256='f' * 64, artifact_size=1, manifest={}, parameter_schema={}, created_by='alice')
    _, code, _ = repo.create_bind_code('alice')
    agent_id, _token = repo.bind_agent(code=code, name='worker', fingerprint='stale-heartbeat-fp')
    plan_id, version_id = repo.create_task_plan(process_id=process.id, process_version_id=version.id,
        agent_id=agent_id, name='once', trigger_type='IMMEDIATE', created_by='alice')
    execution, _ = repo.create_execution(plan_id=plan_id, request_id='heartbeat-recover-once',
        process_version_id=version_id, artifact_sha256='f' * 64, input_snapshot={}, actor_id='alice')
    assert repo.claim_execution(agent_id=agent_id, lease_seconds=600)[0]['id'] == execution['id']
    now[0] += timedelta(seconds=repo_module.AGENT_HEARTBEAT_TIMEOUT_SECONDS + 1)

    assert Scheduler(repo).tick(now[0]) == 0
    assert repo.get_execution(execution['id'])['status'] == 'FAILED'
    assert repo.get_execution(execution['id'])['error_code'] == 'AGENT_LEASE_EXPIRED'
    assert next(agent for agent in repo.list_agents() if agent['id'] == agent_id)['status'] == 'OFFLINE'

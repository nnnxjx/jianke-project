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

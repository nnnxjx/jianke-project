from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select, insert

from app.rpa_platform.repository import RpaPlatformRepository
from app.rpa_platform.schema import agent_device, audit_event, execution_log, metadata, process_version, task_plan


@pytest.fixture
def repo():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    metadata.create_all(engine)
    return RpaPlatformRepository(engine)


def publish(repo, process_id, version, username="张三"):
    return repo.publish_version(
        process_id=process_id,
        version=version,
        artifact_key=f"processes/{process_id}/{version}.zip",
        artifact_sha256=(version.replace(".", "") + "0" * 64)[:64],
        artifact_size=100,
        manifest={"version": version},
        parameter_schema={"type": "object"},
        created_by=username,
    )


def test_created_by_is_username_snapshot_and_publish_writes_audit(repo):
    process = repo.create_process(code="demo", name="演示流程", created_by="张三")
    version = publish(repo, process.id, "1.0.0", "李四")

    with repo.engine.connect() as conn:
        stored = conn.execute(select(process_version).where(process_version.c.id == version.id)).mappings().one()
        actions = conn.execute(select(audit_event.c.action, audit_event.c.actor_id).order_by(audit_event.c.created_at)).all()

    assert stored["created_by"] == "李四"
    assert ("PROCESS_CREATED", "张三") in actions
    assert ("PROCESS_VERSION_PUBLISHED", "李四") in actions


def test_version_result_collection_requires_explicit_switch_and_schema(repo):
    process = repo.create_process(code='result-switch', name='result-switch', created_by='tester')
    args = dict(process_id=process.id, artifact_key='package.zip', artifact_sha256='a'*64,
                artifact_size=1, parameter_schema={}, created_by='tester')
    with pytest.raises(ValueError, match='RESULT_SCHEMA_REQUIRED'):
        repo.publish_version(version='1.0.0', manifest={'outputs':{'enabled':True}}, **args)
    disabled = repo.publish_version(version='1.0.1', manifest={}, result_schema={'type':'object'}, **args)
    assert repo.get_version(disabled.id)['result_schema_json'] is None
    enabled = repo.publish_version(version='1.0.2', manifest={'outputs':{'enabled':True}}, result_schema={'type':'object'}, **args)
    assert repo.get_version(enabled.id)['result_schema_json']=={'type':'object'}


def test_latest_published_resolves_once_and_plan_binding_never_drifts(repo):
    process = repo.create_process(code="fixed-version", name="固定版本", created_by="张三")
    v1 = publish(repo, process.id, "1.0.0")
    plan_id, bound = repo.create_task_plan(process_id=process.id, agent_id="A" * 26, name="每天运行", trigger_type="CRON", cron_expression="0 0 * * *", created_by="王五")
    v2 = publish(repo, process.id, "2.0.0")

    with repo.engine.connect() as conn:
        stored = conn.execute(select(task_plan).where(task_plan.c.id == plan_id)).mappings().one()

    assert bound == v1.id
    assert v2.id != bound
    assert stored["process_version_id"] == v1.id
    assert stored["created_by"] == "王五"


def test_execution_request_is_idempotent(repo):
    process = repo.create_process(code="idempotent", name="幂等", created_by="张三")
    version = publish(repo, process.id, "1.0.0")
    first, created = repo.create_execution(plan_id=None, request_id="request-123", process_version_id=version.id, artifact_sha256=version.artifact_sha256, input_snapshot={"shop": "a"})
    second, created_again = repo.create_execution(plan_id=None, request_id="request-123", process_version_id=version.id, artifact_sha256=version.artifact_sha256, input_snapshot={"shop": "a"})
    assert created is True
    assert created_again is False
    assert first["id"] == second["id"]


def test_execution_log_uses_source_not_event_for_classification(repo):
    process = repo.create_process(code="logs", name="日志", created_by="张三")
    version = publish(repo, process.id, "1.0.0")
    execution, _ = repo.create_execution(plan_id=None, request_id="logs-1", process_version_id=version.id, artifact_sha256=version.artifact_sha256, input_snapshot={})
    repo.append_logs(execution["id"], [
        {"log_source": "PLATFORM", "event": "execution.claimed", "message": "claimed"},
        {"log_source": "PROCESS", "event": "order.opened", "message": "opened"},
    ])
    with repo.engine.connect() as conn:
        rows = conn.execute(select(execution_log).order_by(execution_log.c.seq)).mappings().all()
    assert [(r["log_source"], r["event"]) for r in rows] == [
        ("PLATFORM", "execution.created"),
        ("PLATFORM", "execution.claimed"),
        ("PROCESS", "order.opened"),
    ]
    with pytest.raises(ValueError, match="INVALID_LOG_SOURCE"):
        repo.append_logs(execution["id"], [{"log_source": "SYSTEM", "event": "x", "message": "x"}])


def test_claim_and_lease_renewal_use_generation_and_token(repo):
    process = repo.create_process(code="claim", name="claim", created_by="alice")
    version = publish(repo, process.id, "1.0.0")
    plan_id, _ = repo.create_task_plan(process_id=process.id, process_version_id=version.id, agent_id="A" * 26, name="claim plan", trigger_type="IMMEDIATE", created_by="alice")
    execution, _ = repo.create_execution(plan_id=plan_id, request_id="claim-1", process_version_id=version.id, artifact_sha256=version.artifact_sha256, input_snapshot={})
    now = __import__('app.rpa_platform.repository', fromlist=['utc_now']).utc_now()
    with repo.engine.begin() as conn:
        conn.execute(insert(agent_device).values(id="A"*26, name="agent", fingerprint="fp", fingerprint_hash="f"*64, agent_version="1", status="ONLINE", receive_enabled=True, os="windows", arch="x64", capabilities_json={}, browsers_json={}, interactive_session=True, last_seen_at=now, token_hash="t"*64, created_at=now, updated_at=now))
    claimed = repo.claim_execution(agent_id="A" * 26)
    assert claimed is not None
    row, token = claimed
    assert row["id"] == execution["id"]
    assert row["status"] == "RUNNING"
    renewed = repo.renew_lease(execution_id=row["id"], agent_id="A" * 26, token=token, generation=row["lease_generation"])
    assert renewed["executionId"] == row["id"]
    with pytest.raises(ValueError, match="LEASE_INVALID"):
        repo.renew_lease(execution_id=row["id"], agent_id="A" * 26, token="wrong", generation=row["lease_generation"])


def test_agent_only_claims_execution_bound_to_it(repo):
    process = repo.create_process(code="agent-bound", name="agent-bound", created_by="alice")
    version = publish(repo, process.id, "1.0.0")
    plan_id, _ = repo.create_task_plan(process_id=process.id, process_version_id=version.id, agent_id="B" * 26, name="bound", trigger_type="IMMEDIATE", created_by="alice")
    repo.create_execution(plan_id=plan_id, request_id="bound-1", process_version_id=version.id, artifact_sha256=version.artifact_sha256, input_snapshot={})
    now = __import__('app.rpa_platform.repository', fromlist=['utc_now']).utc_now()
    with repo.engine.begin() as conn:
        for agent_id, suffix in [("A" * 26, "a"), ("B" * 26, "b")]:
            conn.execute(insert(agent_device).values(id=agent_id, name=agent_id, fingerprint=suffix, fingerprint_hash=suffix * 64, agent_version="1", status="ONLINE", receive_enabled=True, os="windows", arch="x64", capabilities_json={}, browsers_json={}, interactive_session=True, last_seen_at=now, token_hash=suffix.upper() * 64, created_at=now, updated_at=now))
    assert repo.claim_execution(agent_id="A" * 26) is None
    claimed = repo.claim_execution(agent_id="B" * 26)
    assert claimed is not None
    assert claimed[0]["plan_id"] == plan_id

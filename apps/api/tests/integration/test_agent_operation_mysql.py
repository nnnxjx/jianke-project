from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import os
import re
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, inspect, select
from sqlalchemy.engine import make_url

from app.agent_operations.gateway_identity import GatewayPrincipal
from app.agent_operations.repository import AgentOperationRepository
from app.agent_operations.schema import event
from app.agent_operations.schemas import OperationEventIn
from app.migration_utils import MINIMAL_EXECUTION_STATES, PENDING_EXECUTION_STATES
from app.otp.repository import OtpRepository
from app.otp.schema import metadata as otp_metadata
from scripts.migrate import migrate_schema, verify_agent_log_schema

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"


@pytest.fixture
def isolated_engine():
    configured = os.getenv("RPA_AGENT_LOG_ISOLATED_MYSQL_URL")
    if not configured:
        pytest.skip("set RPA_AGENT_LOG_ISOLATED_MYSQL_URL for a disposable local server")
    url = make_url(configured)
    if (url.drivername not in {"mysql+pymysql", "mariadb+pymysql"}
            or url.host != "127.0.0.1" or url.port in {None, 3306}
            or url.database is not None or url.query):
        pytest.fail("migration tests require a disposable loopback MySQL/MariaDB server on a non-default port")
    name = "rpa_agent_log_test_" + uuid4().hex
    admin = create_engine(url)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    engine = create_engine(url.set(database=name))
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP DATABASE `{name}`")
        admin.dispose()


def apply_sql(conn, name):
    text = (MIGRATIONS / name).read_text(encoding="utf-8")
    for statement in re.split(r";\s*(?:\r?\n|$)", text):
        if statement.strip():
            conn.exec_driver_sql(statement.strip())


def state_definition(states):
    return "ENUM(" + ",".join(f"'{name}'" for name in states) + ") NOT NULL DEFAULT 'QUEUED'"


@pytest.mark.parametrize("baseline", ["empty", "legacy", "five", "partial", "six", "partial_014"])
def test_migrate_schema_and_rerun(isolated_engine, baseline):
    engine = isolated_engine
    initial_state = None
    if baseline != "empty":
        with engine.begin() as conn:
            apply_sql(conn, "007_rpa_mvp_schema.sql")
            if baseline == "legacy":
                conn.exec_driver_sql("ALTER TABLE task_execution MODIFY COLUMN status " +
                                     state_definition((*MINIMAL_EXECUTION_STATES, "LOST")))
                initial_state = "LOST"
            elif baseline == "partial":
                conn.exec_driver_sql("ALTER TABLE task_plan MODIFY COLUMN agent_id VARCHAR(26) NULL")
                initial_state = "QUEUED"
            elif baseline in {"six", "partial_014"}:
                apply_sql(conn, "012_pending_assignment.sql")
                initial_state = "PENDING_ASSIGNMENT"
                if baseline == "partial_014":
                    ddl = (MIGRATIONS / "014_agent_operation_log.sql").read_text(encoding="utf-8")
                    conn.exec_driver_sql(ddl.split(";")[0])
            else:
                initial_state = "QUEUED"
            conn.exec_driver_sql(
                "INSERT INTO task_execution "
                "(id,request_id,request_id_hash,process_version_id,artifact_sha256,status,input_snapshot_json,created_at) "
                "VALUES ('execution','fixture','fixture','version','hash',%s,'{}',CURRENT_TIMESTAMP(6))",
                (initial_state,),
            )
    for _ in range(2):
        migrate_schema(engine)
        inspector = inspect(engine)
        verify_agent_log_schema(inspector)
        status = next(item for item in inspector.get_columns("task_execution") if item["name"] == "status")
        assert tuple(status["type"].enums) == PENDING_EXECUTION_STATES
        assert next(item for item in inspector.get_columns("task_plan") if item["name"] == "agent_id")["nullable"]
        if initial_state:
            with engine.connect() as conn:
                assert conn.exec_driver_sql("SELECT status FROM task_execution WHERE id='execution'").scalar_one() == (
                    "FAILED" if initial_state == "LOST" else initial_state
                )


def test_agent_log_migration_preserves_existing_otp_upgrade(isolated_engine):
    engine = isolated_engine
    otp_metadata.create_all(engine)
    otp = OtpRepository(engine)
    queue = otp.create_queue(name="migration-fixture")
    channel = otp.create_channel(
        phone_number="+8613800138000", queue_id=queue.queue_id, sender_pattern="fixture",
        keyword_patterns=("fixture",), ttl_seconds=600,
    )
    with engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE otp_session DROP INDEX ux_otp_session_channel_request")
        conn.exec_driver_sql("ALTER TABLE otp_session DROP COLUMN request_id, DROP COLUMN expires_at")
        conn.exec_driver_sql("ALTER TABLE otp_channel DROP COLUMN enabled, DROP COLUMN deleted_at")
        conn.exec_driver_sql("DROP TABLE otp_active_phone_session")
        conn.exec_driver_sql(
            "INSERT INTO otp_session (id, channel_id, execution_id, status, created_at) "
            "VALUES ('old-session','old-channel','execution','WAITING',CURRENT_TIMESTAMP(6))"
        )

    migrate_schema(engine)
    with engine.begin() as conn:
        assert conn.exec_driver_sql(
            "SELECT request_id, expires_at FROM otp_session WHERE id='old-session'"
        ).one() == (None, None)
        assert conn.exec_driver_sql(
            "SELECT enabled, deleted_at FROM otp_channel WHERE id=%s", (channel.channel_id,)
        ).one() == (1, None)
        conn.exec_driver_sql("UPDATE otp_session SET request_id='local-request' WHERE id='old-session'")
        deletion_time = datetime(2025, 1, 1, 0, 0, 0, 123456)
        conn.exec_driver_sql(
            "UPDATE otp_channel SET enabled=0, deleted_at=%s WHERE id=%s",
            (deletion_time, channel.channel_id),
        )
    migrate_schema(engine)

    inspector = inspect(engine)
    assert inspector.has_table("otp_active_phone_session")
    assert "enabled" in {col["name"] for col in inspector.get_columns("otp_channel")}
    assert any(index["name"] == "ux_otp_session_channel_request"
               and index["column_names"] == ["channel_id", "request_id"] and index["unique"]
               for index in inspector.get_indexes("otp_session"))
    verify_agent_log_schema(inspector)
    with engine.connect() as conn:
        assert conn.exec_driver_sql(
            "SELECT request_id FROM otp_session WHERE id='old-session'"
        ).scalar_one() == "local-request"
        assert conn.exec_driver_sql(
            "SELECT enabled, deleted_at FROM otp_channel WHERE id=%s", (channel.channel_id,)
        ).one() == (0, deletion_time)


def test_mysql_repository_concurrent_replay(isolated_engine):
    migrate_schema(isolated_engine)
    repo = AgentOperationRepository(isolated_engine)
    principal = GatewayPrincipal(write_source="java-mcp")
    item = OperationEventIn.model_validate({
        "eventId": "test-event", "eventSeq": 1, "eventType": "TOOL_STARTED", "eventStatus": "STARTED",
        "occurredAt": "2025-01-01T00:00:00Z",
        "operation": {"operationKey": "test", "operationId": "OpId", "toolName": "product-publish",
                      "operationType": "PRODUCT_PUBLISH"},
    })
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: repo.append(principal, item, datetime(2025, 1, 1)), range(12)))
    assert [result[0] for result in results].count("ACCEPTED") == 1
    assert [result[0] for result in results].count("DUPLICATE") == 11
    with isolated_engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(event)).scalar_one() == 1

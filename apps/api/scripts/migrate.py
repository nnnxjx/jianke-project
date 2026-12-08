from __future__ import annotations

import os
from pathlib import Path
import re

from sqlalchemy import create_engine, inspect

from app.agent_operations.schema import metadata as agent_log_metadata
from app.db import runtime_settings
from app.migration_utils import PENDING_EXECUTION_STATES, execution_status_011_needed, statement_needed
from app.otp.schema import metadata


def main() -> None:
    settings = runtime_settings()
    database_url = os.getenv("RPA_DATABASE_URL", settings.database_url)
    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        migrate_schema(engine)
    finally:
        engine.dispose()
    print(f"OTP + RPA schema ready: {settings.mysql_host}:{settings.mysql_port}/{settings.mysql_database}")


def migrate_schema(engine) -> None:
    metadata.create_all(engine)
    with engine.begin() as conn:
        migrations = Path(__file__).resolve().parents[1] / "migrations"
        # 迁移按完整文件名显式排序，已经发布的 OTP 014 保持在 Agent Log 014 之前。
        filenames = (
            "007_rpa_mvp_schema.sql", "008_execution_log_reliability.sql",
            "009_task_plan_scheduled.sql", "010_task_input_file.sql",
            "011_minimal_execution_status.sql", "012_pending_assignment.sql",
            "012_otp_phone_session.sql", "013_otp_session_request_id.sql",
            "014_otp_channel_soft_delete.sql", "014_agent_operation_log.sql",
        )
        for filename in filenames:
            migration = migrations / filename
            sql = migration.read_text(encoding="utf-8")
            statements = [part.strip() for part in re.split(r";\s*(?:\r?\n|$)", sql) if part.strip()]
            for statement in statements:
                if migration.name == "008_execution_log_reliability.sql":
                    inspector = inspect(conn)
                    columns = {column["name"] for column in inspector.get_columns("execution_log")}
                    indexes = {index["name"] for index in inspector.get_indexes("execution_log")}
                    if not statement_needed(migration.name, statement, columns, indexes):
                        continue
                if migration.name == "009_task_plan_scheduled.sql":
                    inspector = inspect(conn)
                    columns = {column['name']: column for column in inspector.get_columns('task_plan')}
                    checks = {check['name']: check['sqltext'] for check in inspector.get_check_constraints('task_plan')}
                    if 'ADD COLUMN scheduled_at' in statement and 'scheduled_at' in columns:
                        continue
                    if 'MODIFY COLUMN trigger_type' in statement and 'SCHEDULED' in getattr(columns['trigger_type']['type'], 'enums', []):
                        continue
                    if 'DROP CONSTRAINT' in statement:
                        if 'ck_plan_trigger_cron' not in checks or 'scheduled_at' in checks['ck_plan_trigger_cron']:
                            continue
                        if not getattr(conn.dialect, '_is_mariadb', False):
                            statement = statement.replace('DROP CONSTRAINT', 'DROP CHECK')
                    if 'ADD CONSTRAINT' in statement and 'scheduled_at' in checks.get('ck_plan_trigger_cron', ''):
                        continue
                if migration.name == "011_minimal_execution_status.sql":
                    inspector = inspect(conn)
                    columns = {column['name']: column for column in inspector.get_columns('task_execution')}
                    status_type = columns['status']['type']
                    if not execution_status_011_needed(getattr(status_type, "enums", None)):
                        continue
                if migration.name == "012_pending_assignment.sql":
                    inspector = inspect(conn)
                    if "MODIFY COLUMN agent_id" in statement:
                        column = next(col for col in inspector.get_columns("task_plan") if col["name"] == "agent_id")
                        if column["nullable"]:
                            continue
                    else:
                        column = next(col for col in inspector.get_columns("task_execution") if col["name"] == "status")
                        if set(column["type"].enums) == set(PENDING_EXECUTION_STATES):
                            continue
                if migration.name == "012_otp_phone_session.sql":
                    # metadata.create_all already creates the new tables/columns on
                    # fresh databases; only the ALTERs are unsafe to replay.
                    if "ADD COLUMN expires_at" in statement:
                        inspector = inspect(conn)
                        otp_session_columns = {column["name"] for column in inspector.get_columns("otp_session")}
                        if "expires_at" in otp_session_columns:
                            continue
                    if "ADD COLUMN enabled" in statement:
                        inspector = inspect(conn)
                        otp_channel_columns = {column["name"] for column in inspector.get_columns("otp_channel")}
                        if "enabled" in otp_channel_columns:
                            continue
                if migration.name == "013_otp_session_request_id.sql":
                    inspector = inspect(conn)
                    session_columns = {column["name"] for column in inspector.get_columns("otp_session")}
                    if "ADD COLUMN request_id" in statement and "request_id" in session_columns:
                        continue
                    if "ADD UNIQUE KEY ux_otp_session_channel_request" in statement:
                        index_names = {index["name"] for index in inspector.get_indexes("otp_session")}
                        index_names |= {constraint["name"] for constraint in inspector.get_unique_constraints("otp_session")}
                        if "ux_otp_session_channel_request" in index_names:
                            continue
                if migration.name == "014_otp_channel_soft_delete.sql":
                    inspector = inspect(conn)
                    channel_columns = {column["name"] for column in inspector.get_columns("otp_channel")}
                    if "deleted_at" in channel_columns:
                        continue
                conn.exec_driver_sql(statement)
        verify_agent_log_schema(inspect(conn))
    from app.rpa_platform.shop_migration import upgrade
    upgrade(engine)


def verify_agent_log_schema(inspector) -> None:
    for table in agent_log_metadata.sorted_tables:
        columns = {column["name"] for column in inspector.get_columns(table.name)}
        actual_pk = tuple(inspector.get_pk_constraint(table.name)["constrained_columns"])
        indexes = {item["name"]: (tuple(item["column_names"]), bool(item["unique"]))
                   for item in inspector.get_indexes(table.name)}
        expected = {item.name: (tuple(item.columns.keys()), bool(item.unique)) for item in table.indexes}
        expected.update({item.name: (tuple(item.columns.keys()), True) for item in table.constraints if item.name})
        if (columns != set(table.columns.keys()) or actual_pk != tuple(table.primary_key.columns.keys())
                or any(indexes.get(name) != definition for name, definition in expected.items())):
            raise RuntimeError(f"Unexpected {table.name} schema after migration 014; inspect it before proceeding")


if __name__ == "__main__":
    main()

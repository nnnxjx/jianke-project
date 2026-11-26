from __future__ import annotations

import os
from pathlib import Path
import re

from sqlalchemy import create_engine, inspect

from app.db import runtime_settings
from app.migration_utils import statement_needed
from app.otp.schema import metadata


def main() -> None:
    settings = runtime_settings()
    database_url = os.getenv("RPA_DATABASE_URL", settings.database_url)
    engine = create_engine(database_url, pool_pre_ping=True)
    # Keep SQLAlchemy's OTP metadata bootstrap, then apply the hand-authored
    # RPA migration.  The migration is idempotent (CREATE TABLE IF NOT EXISTS)
    # and can therefore safely run on every deployment start.
    metadata.create_all(engine)
    with engine.begin() as conn:
        migrations = Path(__file__).resolve().parents[1] / "migrations"
        for migration in (migrations / "007_rpa_mvp_schema.sql", migrations / "008_execution_log_reliability.sql", migrations / "009_task_plan_scheduled.sql", migrations / "010_task_input_file.sql", migrations / "011_minimal_execution_status.sql", migrations / "012_otp_phone_session.sql", migrations / "013_otp_session_request_id.sql", migrations / "014_otp_channel_soft_delete.sql"):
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
                    target_values = ['QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED', 'CANCELLED']
                    if getattr(status_type, 'enums', None) == target_values:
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
    print(f"OTP + RPA schema ready: {settings.mysql_host}:{settings.mysql_port}/{settings.mysql_database}")


if __name__ == "__main__":
    main()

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
        for migration in (migrations / "007_rpa_mvp_schema.sql", migrations / "008_execution_log_reliability.sql", migrations / "009_task_plan_scheduled.sql", migrations / "010_task_input_file.sql", migrations / "011_minimal_execution_status.sql"):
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
                conn.exec_driver_sql(statement)
    print(f"OTP + RPA schema ready: {settings.mysql_host}:{settings.mysql_port}/{settings.mysql_database}")


if __name__ == "__main__":
    main()

from __future__ import annotations

import os
from pathlib import Path
import re

from sqlalchemy import create_engine

from app.db import runtime_settings
from app.otp.schema import metadata


def main() -> None:
    settings = runtime_settings()
    database_url = os.getenv("RPA_DATABASE_URL", settings.database_url)
    engine = create_engine(database_url, pool_pre_ping=True)
    # Keep SQLAlchemy's OTP metadata bootstrap, then apply the hand-authored
    # RPA migration.  The migration is idempotent (CREATE TABLE IF NOT EXISTS)
    # and can therefore safely run on every deployment start.
    metadata.create_all(engine)
    migration = Path(__file__).resolve().parents[1] / "migrations" / "007_rpa_mvp_schema.sql"
    sql = migration.read_text(encoding="utf-8")
    statements = [part.strip() for part in re.split(r";\s*(?:\r?\n|$)", sql) if part.strip()]
    with engine.begin() as conn:
        for statement in statements:
            conn.exec_driver_sql(statement)
    print(f"OTP + RPA schema ready: {settings.mysql_host}:{settings.mysql_port}/{settings.mysql_database}")


if __name__ == "__main__":
    main()

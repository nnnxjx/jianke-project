from __future__ import annotations

from pathlib import Path
import os

from sqlalchemy import create_engine

from app.db import runtime_settings
from app.otp.schema import metadata


def main() -> None:
    settings = runtime_settings()
    database_url = os.getenv("RPA_DATABASE_URL", settings.database_url)
    engine = create_engine(database_url, pool_pre_ping=True)
    metadata.create_all(engine)
    print(f"OTP schema ready: {settings.mysql_host}:{settings.mysql_port}/{settings.mysql_database}")


if __name__ == "__main__":
    main()

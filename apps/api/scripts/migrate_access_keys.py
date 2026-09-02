from __future__ import annotations

from pathlib import Path

import pymysql

from app.db import runtime_settings


def main() -> None:
    settings = runtime_settings()
    migration = Path(__file__).parents[1] / "migrations" / "003_access_keys_and_devices.sql"
    statements = [statement.strip() for statement in migration.read_text(encoding="utf-8").split(";") if statement.strip()]
    connection = pymysql.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password,
        database=settings.mysql_database,
        charset="utf8mb4",
        autocommit=True,
    )
    try:
        with connection.cursor() as cursor:
            for statement in statements:
                cursor.execute(statement)
            cursor.execute("SHOW TABLES LIKE 'api_access_key'")
            access_key_table = cursor.fetchone()
            cursor.execute("SHOW TABLES LIKE 'otp_device'")
            device_table = cursor.fetchone()
        print(f"migration=003_access_keys_and_devices database={settings.mysql_database}")
        print(f"api_access_key={bool(access_key_table)} otp_device={bool(device_table)}")
    finally:
        connection.close()


if __name__ == "__main__":
    main()

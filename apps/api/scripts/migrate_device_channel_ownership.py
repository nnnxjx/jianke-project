from __future__ import annotations

import pymysql

from app.db import runtime_settings


def main() -> None:
    settings = runtime_settings()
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
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA=%s AND TABLE_NAME='otp_channel' AND COLUMN_NAME='device_id'",
                (settings.mysql_database,),
            )
            if cursor.fetchone()[0] == 0:
                cursor.execute("ALTER TABLE otp_channel ADD COLUMN device_id VARCHAR(64) NULL AFTER id")

            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.STATISTICS "
                "WHERE TABLE_SCHEMA=%s AND TABLE_NAME='otp_channel' AND INDEX_NAME='ix_otp_channel_device'",
                (settings.mysql_database,),
            )
            if cursor.fetchone()[0] == 0:
                cursor.execute("ALTER TABLE otp_channel ADD KEY ix_otp_channel_device (device_id)")

            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS "
                "WHERE CONSTRAINT_SCHEMA=%s AND TABLE_NAME='otp_channel' "
                "AND CONSTRAINT_NAME='fk_otp_channel_device'",
                (settings.mysql_database,),
            )
            if cursor.fetchone()[0] == 0:
                cursor.execute(
                    "ALTER TABLE otp_channel ADD CONSTRAINT fk_otp_channel_device "
                    "FOREIGN KEY (device_id) REFERENCES otp_device(id)"
                )
        print(f"migration=004_device_channel_ownership database={settings.mysql_database}")
        print("otp_channel.device_id=True")
    finally:
        connection.close()


if __name__ == "__main__":
    main()

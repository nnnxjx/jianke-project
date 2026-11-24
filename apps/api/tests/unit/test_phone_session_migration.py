from pathlib import Path


API_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = API_ROOT / "migrations"


def test_migration_012_exists_with_required_ddl() -> None:
    sql = (MIGRATIONS / "012_otp_phone_session.sql").read_text(encoding="utf-8")

    assert "ADD COLUMN expires_at DATETIME(6)" in sql
    assert "ADD COLUMN enabled TINYINT(1)" in sql
    assert "CREATE TABLE IF NOT EXISTS otp_active_phone_session" in sql
    assert "phone_hash CHAR(64)" in sql
    assert "UNIQUE KEY ux_otp_active_phone_hash (phone_hash)" in sql
    assert "VARCHAR(26)" in sql
    assert "utf8mb4_unicode_ci" in sql
    assert "SHA-256" in sql


def test_migration_012_is_registered_and_idempotent() -> None:
    migrate = (API_ROOT / "scripts" / "migrate.py").read_text(encoding="utf-8")

    assert "012_otp_phone_session.sql" in migrate
    assert 'migration.name == "012_otp_phone_session.sql"' in migrate
    assert '"ADD COLUMN expires_at" in statement' in migrate
    assert 'inspector.get_columns("otp_session")' in migrate
    assert '"ADD COLUMN enabled" in statement' in migrate
    assert 'inspector.get_columns("otp_channel")' in migrate


def test_current_schema_scripts_include_phone_session_table() -> None:
    for name in ("rpa_platform_schema.sql", "rpa_platform_schema_v2.sql"):
        sql = (MIGRATIONS / name).read_text(encoding="utf-8")
        assert "CREATE TABLE IF NOT EXISTS otp_active_phone_session" in sql, name
        assert "UNIQUE KEY ux_otp_active_phone_hash (phone_hash)" in sql, name
        assert "expires_at DATETIME(6) NULL COMMENT 'Session服务端到期时间UTC'" in sql, name


def test_published_migrations_are_not_modified() -> None:
    # 012/013 are the new migrations; earlier migrations must not gain this DDL.
    for name in ("001_otp_mysql.sql", "004_device_channel_ownership.sql", "011_minimal_execution_status.sql", "012_otp_phone_session.sql"):
        sql = (MIGRATIONS / name).read_text(encoding="utf-8")
        assert "request_id" not in sql, name
    for name in ("001_otp_mysql.sql", "004_device_channel_ownership.sql", "011_minimal_execution_status.sql"):
        sql = (MIGRATIONS / name).read_text(encoding="utf-8")
        assert "otp_active_phone_session" not in sql, name
        assert "phone_hash" not in sql, name


def test_migration_013_adds_request_id_and_is_registered() -> None:
    sql = (MIGRATIONS / "013_otp_session_request_id.sql").read_text(encoding="utf-8")
    assert "ADD COLUMN request_id VARCHAR(64)" in sql
    assert "UNIQUE KEY ux_otp_session_channel_request (channel_id, request_id)" in sql
    assert "幂等" in sql

    migrate = (API_ROOT / "scripts" / "migrate.py").read_text(encoding="utf-8")
    assert "013_otp_session_request_id.sql" in migrate
    assert 'migration.name == "013_otp_session_request_id.sql"' in migrate
    assert '"ADD COLUMN request_id" in statement' in migrate
    assert 'inspector.get_indexes("otp_session")' in migrate


def test_current_schema_scripts_include_session_request_id() -> None:
    for name in ("rpa_platform_schema.sql", "rpa_platform_schema_v2.sql"):
        sql = (MIGRATIONS / name).read_text(encoding="utf-8")
        assert "request_id VARCHAR(64) NULL COMMENT '客户端幂等请求号'" in sql, name
        assert "UNIQUE KEY ux_otp_session_channel_request (channel_id, request_id)" in sql, name

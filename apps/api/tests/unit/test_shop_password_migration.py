import pytest
from sqlalchemy import create_engine, inspect, text

from app.rpa_platform.shop_migration import remove_legacy_credential_reference


def legacy_table(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql('''CREATE TABLE shop_login_config (
            id VARCHAR(26) PRIMARY KEY,
            credential_ref VARCHAR(256),
            password_ciphertext TEXT
        )''')


def test_016_removes_only_empty_legacy_reference_column_and_is_idempotent():
    engine = create_engine('sqlite+pysqlite:///:memory:')
    legacy_table(engine)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO shop_login_config (id,credential_ref,password_ciphertext) VALUES ('empty-ref','',NULL)"))
    remove_legacy_credential_reference(engine)
    assert 'credential_ref' not in {c['name'] for c in inspect(engine).get_columns('shop_login_config')}
    remove_legacy_credential_reference(engine)


def test_016_refuses_to_drop_nonempty_reference_data():
    engine = create_engine('sqlite+pysqlite:///:memory:')
    legacy_table(engine)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO shop_login_config (id,credential_ref) VALUES ('ref-in-use','nacos:old-key')"))
    with pytest.raises(RuntimeError, match='SHOP_CREDENTIAL_REFERENCE_MIGRATION_REQUIRED'):
        remove_legacy_credential_reference(engine)
    assert 'credential_ref' in {c['name'] for c in inspect(engine).get_columns('shop_login_config')}


def test_016_sql_is_registered_after_immutable_015():
    from pathlib import Path
    source = Path(__file__).resolve().parents[2] / 'migrations/016_shop_login_password_only.sql'
    assert 'DROP COLUMN credential_ref' in source.read_text(encoding='utf-8')
    migration = Path(__file__).resolve().parents[2] / 'app/rpa_platform/shop_migration.py'
    assert 'remove_legacy_credential_reference(engine)' in migration.read_text(encoding='utf-8')

from sqlalchemy import create_engine, inspect

from app.rpa_platform.schema import metadata


def test_shop_profile_schema_supports_resources_and_old_task_defaults():
    engine = create_engine('sqlite+pysqlite:///:memory:')
    metadata.create_all(engine)
    inspector = inspect(engine)
    for name in ('shop_agent_binding', 'shop_browser_profile', 'shop_login_config'):
        table = metadata.tables[name]
        assert name in inspector.get_table_names()
        assert table.comment and all(column.comment for column in table.columns)
        assert not table.foreign_keys
        assert any(index.unique and tuple(index.columns.keys()) == ('origin_type_hash',) for index in table.indexes)
        assert not any('origin_type' in index.columns.keys() for index in table.indexes)
    assert metadata.tables['process'].c.routing_policy.server_default.arg == 'LEGACY'
    assert metadata.tables['task_plan'].c.origin_type.nullable
    assert metadata.tables['task_execution'].c.browser_snapshot_json.nullable
    assert 'credential_ref' not in metadata.tables['shop_login_config'].c
    assert 'password_ciphertext' in metadata.tables['shop_login_config'].c

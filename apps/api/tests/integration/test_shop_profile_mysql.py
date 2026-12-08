"""Opt-in Nacos MySQL tests, always against a newly generated disposable schema."""
import os
import re
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from app.rpa_platform.shop_migration import upgrade, downgrade, ADDED_COLUMNS


@pytest.fixture
def shop_mysql_engine():
    if os.getenv('RPA_RUN_SHOP_MYSQL_LIVE') != '1':
        pytest.skip('set RPA_RUN_SHOP_MYSQL_LIVE=1 for disposable Nacos MySQL schema')
    from app.db import runtime_settings
    settings = runtime_settings()
    url = make_url(settings.database_url)
    admin = create_engine(url)
    name = 'rpa_shop_test_' + uuid4().hex[:16]
    assert re.fullmatch(r'rpa_shop_test_[a-f0-9]{16}', name)
    with admin.begin() as conn:
        conn.exec_driver_sql(f'CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci')
    engine = create_engine(url.set(database=name))
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f'DROP DATABASE `{name}`')
        admin.dispose()


def test_shop_migration_upgrades_legacy_reruns_and_rolls_back(shop_mysql_engine):
    engine = shop_mysql_engine
    source = Path(__file__).resolve().parents[2] / 'migrations/007_rpa_mvp_schema.sql'
    with engine.begin() as conn:
        for statement in re.split(r';\s*(?:\r?\n|$)', source.read_text(encoding='utf-8')):
            if statement.strip():
                conn.exec_driver_sql(statement)
    upgrade(engine)
    upgrade(engine)
    inspector = inspect(engine)
    for table in ('shop_agent_binding', 'shop_browser_profile', 'shop_login_config'):
        assert not inspector.get_foreign_keys(table)
        assert all(c.get('comment') for c in inspector.get_columns(table))
        assert any(i['unique'] and i['column_names'] == ['origin_type_hash'] for i in inspector.get_indexes(table))
        assert all(getattr(c['type'], 'fsp', 6) == 6 for c in inspector.get_columns(table) if c['name'].endswith('_at'))
    for table, columns in ADDED_COLUMNS.items():
        assert set(columns) <= {c['name'] for c in inspector.get_columns(table)}
    downgrade(engine)
    downgrade(engine)
    assert 'shop_browser_profile' not in inspect(engine).get_table_names()
    upgrade(engine)
    assert 'shop_browser_profile' in inspect(engine).get_table_names()


def test_shop_migration_handles_fresh_current_schema(shop_mysql_engine):
    from app.rpa_platform.schema import metadata
    metadata.create_all(shop_mysql_engine)
    upgrade(shop_mysql_engine)
    upgrade(shop_mysql_engine)
    assert 'shop_login_config' in inspect(shop_mysql_engine).get_table_names()


@pytest.mark.parametrize('baseline', ['legacy', 'partial_015', 'current'])
def test_standalone_shop_release_sql_is_repeatable_and_preserves_data(shop_mysql_engine, baseline):
    """Exercise the exact SQL delivered for manual deployment, not Python upgrade()."""
    from app.rpa_platform.schema import metadata

    engine = shop_mysql_engine
    migrations = Path(__file__).resolve().parents[2] / 'migrations'
    release = migrations / 'releases/20261207_shop_profile'

    def apply_file(conn, path):
        results = []
        for statement in re.split(r';\s*(?:\r?\n|$)', path.read_text(encoding='utf-8')):
            if statement.strip():
                result = conn.exec_driver_sql(statement.strip())
                if result.returns_rows:
                    results.extend(result.mappings().all())
        return results

    if baseline == 'current':
        with engine.begin() as conn:
            apply_file(conn, migrations / '007_rpa_mvp_schema.sql')
        upgrade(engine)
        with engine.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE shop_login_config ADD COLUMN credential_ref VARCHAR(256) COMMENT '旧版凭据引用'")
    else:
        with engine.begin() as conn:
            apply_file(conn, migrations / '007_rpa_mvp_schema.sql')
        if baseline == 'partial_015':
            upgrade(engine)
            with engine.begin() as conn:
                conn.exec_driver_sql("ALTER TABLE shop_login_config ADD COLUMN credential_ref VARCHAR(256) COMMENT '旧版凭据引用'")
                conn.exec_driver_sql('ALTER TABLE shop_login_config DROP COLUMN password_ciphertext')
                conn.exec_driver_sql('ALTER TABLE task_execution DROP COLUMN browser_snapshot_json')
                conn.exec_driver_sql('ALTER TABLE task_plan DROP INDEX ix_task_plan_shop_binding')
        elif baseline == 'current':
            with engine.begin() as conn:
                conn.exec_driver_sql("ALTER TABLE shop_login_config ADD COLUMN credential_ref VARCHAR(256) COMMENT '旧版凭据引用'")
    with engine.begin() as conn:
        conn.exec_driver_sql("""INSERT INTO process (id,code,name,description,owner,enabled,created_at,updated_at)
            VALUES ('01TEST00000000000000000001','migration-fixture','Existing process','','',1,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))""")
        for _ in range(2):
            apply_file(conn, release / '01_upgrade.sql')
        assert conn.exec_driver_sql("SELECT name,routing_policy,routing_revision FROM process WHERE code='migration-fixture'").one() == ('Existing process', 'LEGACY', 1)
        checks = apply_file(conn, release / '02_verify.sql')
        assert len(checks) == 64 and all(row['status'] == 'PASS' for row in checks), [row for row in checks if row['status'] != 'PASS']
    password_migration = migrations / 'releases/20261208_shop_login_password_only'
    with engine.begin() as conn:
        apply_file(conn, password_migration / '01_upgrade.sql')
        checks = apply_file(conn, password_migration / '02_verify.sql')
        assert checks and all(row['status'] == 'PASS' for row in checks), checks
    inspector = inspect(engine)
    for table_name in ('shop_agent_binding', 'shop_browser_profile', 'shop_login_config'):
        assert not inspector.get_foreign_keys(table_name)
        assert {c['name'] for c in inspector.get_columns(table_name)} == set(metadata.tables[table_name].columns.keys())
        assert all(c.get('comment') for c in inspector.get_columns(table_name))
    assert 'credential_ref' not in {c['name'] for c in inspector.get_columns('shop_login_config')}
    downgrade(engine)
    assert 'shop_login_config' not in inspect(engine).get_table_names()
    with engine.begin() as conn:
        assert conn.exec_driver_sql("SELECT name FROM process WHERE code='migration-fixture'").scalar_one() == 'Existing process'
        apply_file(conn, release / '01_upgrade.sql')
        assert all(row['status'] == 'PASS' for row in apply_file(conn, release / '02_verify.sql'))
        apply_file(conn, password_migration / '01_upgrade.sql')
        assert all(row['status'] == 'PASS' for row in apply_file(conn, password_migration / '02_verify.sql'))


def test_full_migration_entrypoint_runs_015_and_is_repeatable(shop_mysql_engine):
    from scripts.migrate import migrate_schema
    migrate_schema(shop_mysql_engine)
    migrate_schema(shop_mysql_engine)
    inspector=inspect(shop_mysql_engine)
    assert 'password_ciphertext' in {c['name'] for c in inspector.get_columns('shop_login_config')}
    assert 'credential_ref' not in {c['name'] for c in inspector.get_columns('shop_login_config')}
    assert 'browser_snapshot_json' in {c['name'] for c in inspector.get_columns('task_execution')}


def test_016_migration_refuses_to_drop_nonempty_legacy_reference(shop_mysql_engine):
    from app.rpa_platform.schema import metadata
    from app.rpa_platform.shop_migration import remove_legacy_credential_reference
    metadata.create_all(shop_mysql_engine)
    with shop_mysql_engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE shop_login_config ADD COLUMN credential_ref VARCHAR(256) COMMENT '旧版凭据引用'")
        conn.exec_driver_sql("""INSERT INTO shop_login_config
            (id,origin_type,origin_type_hash,login_method,created_by,updated_by,created_at,updated_at,credential_ref)
            VALUES ('01TEST00000000000000000001','003',REPEAT('a',64),'PASSWORD','tester','tester',UTC_TIMESTAMP(6),UTC_TIMESTAMP(6),'nacos:legacy')""")
    with pytest.raises(RuntimeError, match='SHOP_CREDENTIAL_REFERENCE_MIGRATION_REQUIRED'):
        remove_legacy_credential_reference(shop_mysql_engine)
    assert 'credential_ref' in {c['name'] for c in inspect(shop_mysql_engine).get_columns('shop_login_config')}


def test_shop_rollback_refuses_in_use_before_dropping_anything(shop_mysql_engine):
    from app.rpa_platform.schema import metadata
    metadata.create_all(shop_mysql_engine)
    upgrade(shop_mysql_engine)
    with shop_mysql_engine.begin() as conn:
        conn.exec_driver_sql("""INSERT INTO shop_browser_profile
            (id,origin_type,origin_type_hash,browser_type,created_by,updated_by,created_at,updated_at)
            VALUES ('01TEST00000000000000000000','003',REPEAT('a',64),'chrome','tester','tester',UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))""")
    with pytest.raises(RuntimeError, match='SHOP_MIGRATION_IN_USE'):
        downgrade(shop_mysql_engine)
    assert set(('shop_agent_binding', 'shop_browser_profile', 'shop_login_config')) <= set(inspect(shop_mysql_engine).get_table_names())
    assert 'routing_policy' in {c['name'] for c in inspect(shop_mysql_engine).get_columns('process')}


def test_mysql_concurrent_first_shop_binding_has_one_agent_and_profile(shop_mysql_engine):
    from concurrent.futures import ThreadPoolExecutor
    from app.rpa_platform.schema import metadata
    from app.rpa_platform.repository import RpaPlatformRepository
    from app.rpa_platform.shop_routing import update_policy
    from app.config import Settings
    from app.rpa_platform.shop_directory import ShopDirectoryClient
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import json
    import threading

    metadata.create_all(shop_mysql_engine)
    repo = RpaPlatformRepository(shop_mysql_engine)
    for name in ('agent-a', 'agent-b'):
        _, code, _ = repo.create_bind_code('tester')
        repo.bind_agent(code=code, name=name, fingerprint=name)
    processes = []
    for name in ('process-a', 'process-b'):
        p = repo.create_process(code=name, name=name, created_by='tester')
        repo.publish_version(process_id=p.id, version='1.0.0', artifact_key='test.zip', artifact_sha256='a'*64,
            artifact_size=1, manifest={'browser': {'managedProfileSupported': True, 'supportedTypes': ['chrome']},
                                      'shopContext': {'platformCode': 'tmall'}}, parameter_schema={'type': 'object'}, created_by='tester')
        update_policy(repo, p.id, 'SHOP_AFFINITY', {'platform': 'tmall', 'browserType': 'chrome'}, 1, 'tester')
        processes.append(p.id)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({'success': True, 'data': [{'platform': 'tmall', 'platformName': 'Tmall',
                'items': [{'originType': '003', 'shopName': 'Test shop', 'channelCode': ''}]}]}).encode())
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    directory = ShopDirectoryClient(Settings(shop_directory_enabled=True,
        shop_directory_url=f'http://127.0.0.1:{server.server_port}/listShops',
        shop_directory_username='test', shop_directory_password='test'))
    repo.shop_directory = lambda: directory
    barrier = threading.Barrier(2)

    def create(index):
        barrier.wait(timeout=10)
        return repo.create_immediate_task(process_id=processes[index], agent_id=None, request_id=f'concurrent-{index}',
            created_by='tester', name='concurrent', origin_type='003')
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(create, range(2)))
        plans = [repo.get_task_plan(r[0]) for r in result]
        assert plans[0]['agent_id'] == plans[1]['agent_id']
        assert plans[0]['profile_id'] == plans[1]['profile_id']
        assert plans[0]['shop_binding_id'] == plans[1]['shop_binding_id']
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

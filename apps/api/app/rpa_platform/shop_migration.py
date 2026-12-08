"""Idempotent migration 015 and guarded rollback for shop runtime resources."""
from pathlib import Path
import re

from sqlalchemy import inspect, text


RESOURCE_TABLES = ('shop_agent_binding', 'shop_browser_profile', 'shop_login_config')
ADDED_COLUMNS = {
    'process': ('routing_policy', 'routing_config_json', 'routing_revision'),
    'task_plan': ('origin_type', 'profile_id', 'routing_policy', 'shop_binding_id', 'binding_revision', 'routing_snapshot_json'),
    'task_execution': ('origin_type', 'profile_id', 'routing_policy', 'shop_binding_id', 'binding_revision', 'routing_snapshot_json', 'profile_generation', 'browser_snapshot_json'),
}


def upgrade(engine):
    source = Path(__file__).resolve().parents[2] / 'migrations/015_shop_profile.sql'
    with engine.begin() as conn:
        for statement in re.split(r';\s*(?:\r?\n|$)', source.read_text(encoding='utf-8')):
            statement = statement.strip()
            if not statement:
                continue
            column = re.search(r'ALTER TABLE (\w+) ADD COLUMN (\w+)', statement)
            index = re.search(r'ALTER TABLE (\w+) ADD KEY (\w+)', statement)
            if column:
                table, name = column.groups()
                if name in {c['name'] for c in inspect(conn).get_columns(table)}:
                    continue
            if index:
                table, name = index.groups()
                if name in {i['name'] for i in inspect(conn).get_indexes(table)}:
                    continue
            conn.exec_driver_sql(statement)
    remove_legacy_credential_reference(engine)


def remove_legacy_credential_reference(engine):
    """Migration 016: drop the old Nacos credential pointer only when unused."""
    with engine.begin() as conn:
        columns = {column['name'] for column in inspect(conn).get_columns('shop_login_config')}
        if 'credential_ref' not in columns:
            return
        count = conn.execute(text(
            "SELECT COUNT(*) FROM shop_login_config "
            "WHERE credential_ref IS NOT NULL AND credential_ref <> ''"
        )).scalar_one()
        if count:
            raise RuntimeError('SHOP_CREDENTIAL_REFERENCE_MIGRATION_REQUIRED')
        source = Path(__file__).resolve().parents[2] / 'migrations/016_shop_login_password_only.sql'
        statement = '\n'.join(line.strip() for line in source.read_text(encoding='utf-8').splitlines()
                               if line.strip() and not line.lstrip().startswith('--')).removesuffix(';')
        if statement != 'ALTER TABLE shop_login_config DROP COLUMN credential_ref':
            raise RuntimeError('SHOP_CREDENTIAL_MIGRATION_INVALID')
        conn.exec_driver_sql(statement)


def downgrade(engine):
    """Requires paused writers and no shop-configured resources or task snapshots.

    MySQL DDL is not transactional: all preconditions are checked before any drop.
    Operational pause/drain is a prerequisite, not a replacement for these checks.
    """
    with engine.begin() as conn:
        inspector = inspect(conn)
        existing = set(inspector.get_table_names())
        for table in RESOURCE_TABLES:
            if table in existing and conn.execute(text(f'SELECT COUNT(*) FROM {table}')).scalar():
                raise RuntimeError('SHOP_MIGRATION_IN_USE')
        for table, names in ADDED_COLUMNS.items():
            columns = {c['name'] for c in inspector.get_columns(table)}
            filters = []
            if 'routing_policy' in columns:
                filters.append("routing_policy <> 'LEGACY'")
            for name in ('origin_type', 'profile_id', 'shop_binding_id', 'routing_config_json', 'routing_snapshot_json', 'browser_snapshot_json'):
                if name in columns:
                    filters.append(name + ' IS NOT NULL')
            if filters and conn.execute(text(f'SELECT COUNT(*) FROM {table} WHERE ' + ' OR '.join(filters))).scalar():
                raise RuntimeError('SHOP_MIGRATION_IN_USE')
        for table, names in reversed(list(ADDED_COLUMNS.items())):
            indexes = {i['name'] for i in inspect(conn).get_indexes(table)}
            index_name = 'ix_' + table + '_shop_binding'
            if index_name in indexes:
                conn.exec_driver_sql(f'ALTER TABLE {table} DROP INDEX {index_name}')
            columns = {c['name'] for c in inspect(conn).get_columns(table)}
            for name in reversed(names):
                if name in columns:
                    conn.exec_driver_sql(f'ALTER TABLE {table} DROP COLUMN {name}')
        for table in reversed(RESOURCE_TABLES):
            conn.exec_driver_sql(f'DROP TABLE IF EXISTS {table}')

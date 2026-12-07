import pytest
from sqlalchemy import create_engine, select

from app.rpa_platform.repository import RpaPlatformRepository
from app.rpa_platform.schema import agent_device, metadata


def test_revoked_desktop_rebinds_with_new_fingerprint_and_keeps_old_identity():
    engine = create_engine('sqlite+pysqlite:///:memory:')
    metadata.create_all(engine)
    repo = RpaPlatformRepository(engine)
    try:
        _, old_code, _ = repo.create_bind_code('alice')
        old_id, old_token = repo.bind_agent(code=old_code, name='旧设备', fingerprint='a' * 64)
        repo.revoke_agent(old_id)
        _, new_code, _ = repo.create_bind_code('alice')
        new_id, new_token = repo.bind_agent(code=new_code, name='新设备', fingerprint='b' * 64)
        assert new_id != old_id
        with pytest.raises(ValueError, match='AGENT_TOKEN_INVALID'):
            repo.heartbeat_agent(old_id, old_token)
        repo.heartbeat_agent(new_id, new_token)
        with engine.connect() as conn:
            rows = {row['id']: row for row in conn.execute(select(agent_device)).mappings()}
        assert rows[old_id]['status'] == 'REVOKED'
        assert rows[old_id]['token_hash'] is None
        assert rows[new_id]['status'] == 'ONLINE'
        assert rows[new_id]['name'] == '新设备'
    finally:
        engine.dispose()

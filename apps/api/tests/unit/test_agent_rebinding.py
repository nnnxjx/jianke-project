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


def test_same_rebind_code_can_only_be_consumed_once(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'rebinding.sqlite3'}")
    metadata.create_all(engine)
    repo = RpaPlatformRepository(engine)
    try:
        _, code, _ = repo.create_bind_code("alice")
        agent_id, _ = repo.bind_agent(code=code, name="original", fingerprint="first")
        repo.revoke_agent(agent_id, "alice")
        _, rebind, _ = repo.create_bind_code("alice", target_agent_id=agent_id)
        barrier = Barrier(2)

        def redeem(fingerprint):
            barrier.wait(timeout=5)
            try:
                return repo.bind_agent(code=rebind, name="incoming", fingerprint=fingerprint)[0]
            except ValueError as exc:
                return str(exc)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(redeem, ("second", "third")))
        assert sorted(results) == sorted([agent_id, "BIND_CODE_INVALID"])
        assert len(repo.list_agents()) == 1
    finally:
        engine.dispose()

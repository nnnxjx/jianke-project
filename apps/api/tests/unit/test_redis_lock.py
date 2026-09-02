import pytest

from app.otp.redis_lock import ChannelLock, RedisLockUnavailable


class FakeRedis:
    def __init__(self):
        self.values = {}

    def set(self, key, value, nx=False, px=None):
        if nx and key in self.values:
            return False
        self.values[key] = value
        return True

    def eval(self, script, numkeys, key, token):
        if self.values.get(key) == token:
            del self.values[key]
            return 1
        return 0


class BrokenRedis:
    def set(self, *args, **kwargs):
        raise OSError("redis down")


def test_channel_lock_uses_channel_key_and_releases_owner_token():
    redis = FakeRedis()
    lock = ChannelLock(redis, ttl_ms=30000)

    first = lock.acquire("ch-1")
    second = lock.acquire("ch-1")

    assert first is not None
    assert second is None
    assert lock.release("ch-1", first) is True
    assert lock.acquire("ch-1") is not None


def test_redis_failure_does_not_create_a_false_grant():
    lock = ChannelLock(BrokenRedis(), ttl_ms=30000)

    with pytest.raises(RedisLockUnavailable):
        lock.acquire("ch-1")

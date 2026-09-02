from __future__ import annotations

from secrets import token_urlsafe


class RedisLockUnavailable(RuntimeError):
    pass


class ChannelLock:
    RELEASE_SCRIPT = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"

    def __init__(self, redis, *, ttl_ms: int = 30000) -> None:
        self.redis = redis
        self.ttl_ms = ttl_ms

    @staticmethod
    def key(channel_id: str) -> str:
        return f"otp:channel:{channel_id}:lock"

    def acquire(self, channel_id: str) -> str | None:
        token = token_urlsafe(24)
        try:
            acquired = self.redis.set(self.key(channel_id), token, nx=True, px=self.ttl_ms)
        except Exception as exc:
            raise RedisLockUnavailable("REDIS_LOCK_UNAVAILABLE") from exc
        return token if acquired else None

    def release(self, channel_id: str, token: str) -> bool:
        try:
            return bool(self.redis.eval(self.RELEASE_SCRIPT, 1, self.key(channel_id), token))
        except Exception as exc:
            raise RedisLockUnavailable("REDIS_LOCK_UNAVAILABLE") from exc

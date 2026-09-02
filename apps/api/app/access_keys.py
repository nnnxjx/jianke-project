from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import secrets
from uuid import uuid4


class AccessKeyNotFoundError(KeyError):
    pass


class AccessKeyAuthenticationError(RuntimeError):
    pass


class DeviceAuthenticationError(RuntimeError):
    pass


@dataclass
class AccessKeyRecord:
    credential_id: str
    name: str
    access_key: str
    secret_hash: str
    remark: str
    enabled: bool
    created_at: datetime
    updated_at: datetime
    last_used_at: datetime | None = None


@dataclass
class DeviceBinding:
    device_id: str
    name: str
    access_key_id: str
    token_hash: str
    status: str
    created_at: datetime
    last_seen_at: datetime | None = None


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def generate_access_key(name: str, remark: str = "") -> tuple[AccessKeyRecord, str]:
    normalized_name = name.strip()
    if not normalized_name:
        raise ValueError("access_key_name is required")
    now = utc_now()
    secret_key = "sk-" + secrets.token_urlsafe(32)
    return (
        AccessKeyRecord(
            credential_id=f"cred-{uuid4().hex}",
            name=normalized_name,
            access_key="ak-" + secrets.token_hex(16),
            secret_hash=hash_secret(secret_key),
            remark=remark.strip(),
            enabled=True,
            created_at=now,
            updated_at=now,
        ),
        secret_key,
    )


def generate_device_binding(name: str, access_key_id: str) -> tuple[DeviceBinding, str]:
    normalized_name = name.strip()
    if not normalized_name:
        raise ValueError("device_name is required")
    now = utc_now()
    token = "dt-" + secrets.token_urlsafe(40)
    return (
        DeviceBinding(
            device_id=f"device-{uuid4().hex}",
            name=normalized_name,
            access_key_id=access_key_id,
            token_hash=hash_secret(token),
            status="ACTIVE",
            created_at=now,
        ),
        token,
    )

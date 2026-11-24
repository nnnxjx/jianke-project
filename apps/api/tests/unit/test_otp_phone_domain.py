import hashlib

import pytest

from app.otp.domain import (
    ChannelBusyError,
    PhoneBusyError,
    SessionExpiredError,
    normalize_phone,
    phone_hash,
)


def test_normalize_phone_keeps_e164_canonical() -> None:
    assert normalize_phone(" +8613800138000 ") == "+8613800138000"


@pytest.mark.parametrize("value", ["13800138000", "+08613800138000", "", "+8613800138000x"])
def test_normalize_phone_rejects_non_e164(value) -> None:
    with pytest.raises(ValueError, match="E.164"):
        normalize_phone(value)


def test_normalize_phone_rejects_none() -> None:
    with pytest.raises(ValueError, match="required"):
        normalize_phone(None)


def test_phone_hash_is_sha256_of_normalized_phone() -> None:
    expected = hashlib.sha256(b"+8613800138000").hexdigest()
    assert phone_hash("+8613800138000") == expected
    assert phone_hash(" +8613800138000 ") == expected
    assert len(phone_hash("+8613800138000")) == 64


def test_phone_hash_differs_for_different_phones() -> None:
    assert phone_hash("+8613800138000") != phone_hash("+8613900000000")


def test_phone_errors_are_distinct() -> None:
    assert issubclass(PhoneBusyError, RuntimeError)
    assert issubclass(ChannelBusyError, RuntimeError)
    assert issubclass(SessionExpiredError, RuntimeError)
    assert PhoneBusyError is not ChannelBusyError

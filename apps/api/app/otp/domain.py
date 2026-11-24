"""Pure OTP domain rules used by the API and contract tests."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re


class ChannelBusyError(RuntimeError):
    """Raised when a channel already has an active OTP session."""


class PhoneBusyError(RuntimeError):
    """Raised when the normalized phone already has an active OTP session."""


class SessionExpiredError(RuntimeError):
    """Raised when a session is closed or has reached its server-side expiry."""


class IdempotencyConflictError(RuntimeError):
    """Raised when the same idempotency key is reused with different content."""


def normalize_phone(phone_number: str) -> str:
    """Canonical E.164 form used as the platform-wide phone identity.

    OtpChannel already enforces E.164 on write; this is the single normalization
    entry point for the phone-level lock so callers cannot supply a different key.
    """
    if not isinstance(phone_number, str):
        raise ValueError("phone_number is required")
    value = phone_number.strip()
    if not re.fullmatch(r"\+[1-9]\d{7,14}", value):
        raise ValueError("phone_number must use E.164 format")
    return value


def phone_hash(phone_number: str) -> str:
    """SHA-256 of the normalized phone, stored as CHAR(64) for uniqueness."""
    return hashlib.sha256(normalize_phone(phone_number).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ChannelConfig:
    sender_pattern: str
    keyword_patterns: tuple[str, ...]
    code_regex: str | None = None
    ttl_seconds: int = 0
    match_mode: str = "CHANNEL_SERIAL"

    def __post_init__(self) -> None:
        if not self.sender_pattern.strip():
            raise ValueError("sender_pattern is required")
        if not self.keyword_patterns or any(not item.strip() for item in self.keyword_patterns):
            raise ValueError("keyword_patterns are required")
        if self.ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        if self.match_mode != "CHANNEL_SERIAL":
            raise ValueError("match_mode must be CHANNEL_SERIAL")


@dataclass(frozen=True)
class OtpChannel:
    channel_id: str
    phone_number: str
    queue_id: str
    config: ChannelConfig
    device_id: str | None = None

    def __post_init__(self) -> None:
        if not re.fullmatch(r"\+[1-9]\d{7,14}", self.phone_number):
            raise ValueError("phone_number must use E.164 format")
        if not self.channel_id.strip():
            raise ValueError("channel_id is required")
        if not self.queue_id.strip():
            raise ValueError("queue_id is required")


@dataclass(frozen=True)
class OtpMessage:
    sender: str
    body: str


@dataclass(frozen=True)
class ParsedOtp:
    code: str | None = None


def parse_message(message: OtpMessage, config: ChannelConfig) -> ParsedOtp:
    """Match a message without guessing which window it belongs to."""

    if not re.search(config.sender_pattern, message.sender, flags=re.IGNORECASE):
        raise ValueError("sender does not match")
    if any(keyword not in message.body for keyword in config.keyword_patterns):
        raise ValueError("keyword does not match")
    # Code extraction belongs to the SDK. The API only validates routing
    # filters and persists the complete message body.
    return ParsedOtp()


@dataclass(frozen=True)
class OtpSession:
    session_id: str
    channel_id: str
    execution_id: str

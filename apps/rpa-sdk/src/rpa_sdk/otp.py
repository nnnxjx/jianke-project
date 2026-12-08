from __future__ import annotations

from dataclasses import dataclass, field
from contextlib import contextmanager
from typing import Any, Callable, Iterator, Protocol
from urllib.parse import quote
from uuid import uuid4
import math
import os
import re
import time

import requests


class OtpError(RuntimeError):
    pass


class OtpChannelBusy(OtpError):
    pass


class OtpPhoneBusy(OtpError):
    """The normalized phone already has an active platform session."""


class OtpSessionExpired(OtpError):
    """The session reached its server-side expiry and cannot consume a code."""


class OtpTimeout(OtpError):
    pass


class OtpAcquireTimeout(OtpTimeout):
    """The channel/phone could not be acquired within the caller's budget."""


class OtpCancelled(OtpError):
    """The caller cancelled acquisition or code waiting."""


def _check_cancelled(cancelled: Callable[[], bool] | None) -> None:
    if cancelled is not None and cancelled():
        raise OtpCancelled("OTP_CANCELLED")


def _pause(seconds: float, cancelled: Callable[[], bool] | None) -> None:
    if cancelled is None:
        time.sleep(seconds)
        return
    deadline = time.monotonic() + seconds
    while True:
        _check_cancelled(cancelled)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.1, remaining))


def _duration(value: float, name: str, *, allow_zero: bool = False) -> None:
    if (
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not math.isfinite(value) or value < 0 or (value == 0 and not allow_zero)
    ):
        raise ValueError(f"{name} must be a finite {'nonnegative' if allow_zero else 'positive'} number")


def _close_after_error(session: OtpSession, error: BaseException) -> None:
    try:
        session.close()
    except Exception:
        # Preserve the send/wait/cancellation failure, including KeyboardInterrupt.
        # Avoid adding raw HTTP errors which could contain credentials.
        error.add_note("OTP Session cleanup failed; server expiry will release the hold.")


def extract_code(content: str) -> str:
    """Extract a numeric OTP from the complete SMS body in the SDK layer."""
    match = re.search(r"(?<!\d)\d{4,8}(?!\d)", content)
    if match is None:
        raise OtpError("OTP_CODE_NOT_FOUND")
    return match.group(0)


@dataclass(frozen=True)
class OtpQueue:
    queue_id: str
    queue_name: str
    pending_count: int
    consumed_count: int
    consume_order: str
    remark: str
    status: str
    message_ttl_minutes: int


class Transport(Protocol):
    def post(self, path: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]: ...

    def get(self, path: str) -> tuple[int, dict[str, Any]]: ...

    def delete(self, path: str) -> tuple[int, dict[str, Any]]: ...


class RequestsTransport:
    """HTTP transport for scripts that call the OTP API directly."""

    def __init__(self, base_url: str, *, timeout_seconds: int = 130, session: Any | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.session = session or requests.Session()

    def post(self, path: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        response = self.session.post(self.base_url + path, json=payload, timeout=self.timeout_seconds)
        return response.status_code, self._payload(response)

    def get(self, path: str) -> tuple[int, dict[str, Any]]:
        response = self.session.get(self.base_url + path, timeout=self.timeout_seconds)
        return response.status_code, self._payload(response)

    def delete(self, path: str) -> tuple[int, dict[str, Any]]:
        response = self.session.delete(self.base_url + path, timeout=self.timeout_seconds)
        return response.status_code, self._payload(response)

    @staticmethod
    def _payload(response: Any) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError:
            return {"code": f"OTP_HTTP_{response.status_code}"}
        return payload if isinstance(payload, dict) else {"data": payload}


@dataclass
class OtpSession:
    client: OtpClient
    session_id: str
    channel_id: str
    timeout_seconds: int = 120
    _closed: bool = field(default=False, init=False, repr=False)
    _cancelled: Callable[[], bool] | None = field(default=None, init=False, repr=False)

    def close(self) -> None:
        if self._closed:
            return
        status, payload = self.client.transport.delete(
            f"/api/v1/otp/sessions/{self.session_id}"
        )
        if status not in (200, 204, 404):
            raise OtpError(payload.get("code", "OTP_SESSION_CLOSE_FAILED"))
        self._closed = True

    def wait_code(
        self, *, timeout: float | None = None, cancelled: Callable[[], bool] | None = None,
    ) -> str:
        """Wait for a code; cancellation is inherited from acquire when omitted.

        The local timeout starts here; the server Session TTL starts at creation.
        Blocking transport calls obey their own HTTP timeout.
        """
        if self._closed:
            raise OtpError("OTP_SESSION_CLOSED")
        if timeout is not None:
            _duration(timeout, "timeout")
        budget = self.timeout_seconds if timeout is None else timeout
        check = cancelled if cancelled is not None else self._cancelled
        deadline = time.monotonic() + budget
        try:
            while True:
                _check_cancelled(check)
                status, payload = self.client.transport.get(f"/api/v1/otp/sessions/{self.session_id}/code")
                if status == 200 or (status == 410 and payload.get("code") == "OTP_SESSION_EXPIRED"):
                    # The server already consumed/expired the Session and released its locks.
                    self._closed = True
                _check_cancelled(check)
                if status == 408 and time.monotonic() < deadline:
                    _pause(min(1.0, max(0.0, deadline - time.monotonic())), check)
                    continue
                if status == 410 and payload.get("code") == "OTP_SESSION_EXPIRED":
                    raise OtpSessionExpired("OTP_SESSION_EXPIRED")
                if status == 408 or (budget > 0 and time.monotonic() > deadline):
                    raise OtpTimeout("OTP_TIMEOUT")
                if status != 200:
                    raise OtpError(payload.get("code", "OTP_WAIT_FAILED"))
                if payload.get("content") is not None:
                    return extract_code(str(payload["content"]))
                # Keep compatibility with older API deployments during rollout.
                return str(payload["code"])
        except BaseException as error:
            _close_after_error(self, error)
            raise


class OtpClient:
    def __init__(self, transport: Transport) -> None:
        self.transport = transport

    def send_and_wait_code(
        self, *, channel: str, send_code: Callable[[], None], timeout_seconds: int = 120,
        acquire_timeout: float = 180, cancelled: Callable[[], bool] | None = None,
    ) -> str:
        """Workflow adapter: never send before owning the phone or retry sending."""
        with self.acquire(channel=channel, timeout_seconds=timeout_seconds,
                          acquire_timeout=acquire_timeout, cancelled=cancelled) as session:
            send_code()
            return session.wait_code()

    @contextmanager
    def acquire(
        self, *, channel: str, acquire_timeout: float = 180, timeout_seconds: int = 120,
        retry_interval: float = 1, cancelled: Callable[[], bool] | None = None,
        execution_id: str | None = None,
    ) -> Iterator[OtpSession]:
        """Wait for channel/phone ownership before the caller sends a code.

        Only PHONE_BUSY/CHANNEL_BUSY are retried; page actions and network errors
        are never retried. Zero acquisition budget allows one immediate attempt.
        Each call has its own idempotency key, reused for that call's attempts.
        """
        _duration(acquire_timeout, "acquire_timeout", allow_zero=True)
        _duration(retry_interval, "retry_interval")
        if (
            isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int)
            or not 1 <= timeout_seconds <= 600
        ):
            raise ValueError("timeout_seconds must be an integer between 1 and 600")
        deadline = time.monotonic() + acquire_timeout
        request_id = uuid4().hex
        session = None
        first_attempt = True
        try:
            while session is None:
                _check_cancelled(cancelled)
                if not first_attempt and time.monotonic() >= deadline:
                    raise OtpAcquireTimeout("OTP_ACQUIRE_TIMEOUT")
                first_attempt = False
                try:
                    session = self.open_session(
                        channel=channel, timeout_seconds=timeout_seconds,
                        execution_id=execution_id, request_id=request_id,
                    )
                except (OtpPhoneBusy, OtpChannelBusy):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise OtpAcquireTimeout("OTP_ACQUIRE_TIMEOUT") from None
                    _pause(min(retry_interval, remaining), cancelled)
            session._cancelled = cancelled
            _check_cancelled(cancelled)
            if acquire_timeout > 0 and time.monotonic() >= deadline:
                raise OtpAcquireTimeout("OTP_ACQUIRE_TIMEOUT")
            yield session
        except BaseException as error:
            if session is not None:
                _close_after_error(session, error)
            raise
        else:
            session.close()

    def list_queues(self, *, keyword: str = "") -> list[OtpQueue]:
        path = "/api/v1/otp/queues" + ("?keyword=" + quote(keyword.strip()) if keyword.strip() else "")
        status, payload = self.transport.get(path)
        if status != 200:
            raise OtpError(payload.get("code", "OTP_QUEUE_LIST_FAILED"))
        return [OtpQueue(
            str(item["queueId"]), str(item["queueName"]), int(item.get("pendingCount", 0)),
            int(item.get("consumedCount", 0)), str(item.get("consumeOrder", "FIFO")),
            str(item.get("remark", "")), str(item.get("status", "ACTIVE")), int(item.get("messageTtlMinutes", 5)),
        ) for item in payload.get("items", [])]

    def create_queue(self, *, name: str, consume_order: str = "FIFO", remark: str = "", message_ttl_minutes: int = 5) -> OtpQueue:
        status, payload = self.transport.post("/api/v1/otp/queues", {"queueName": name, "consumeOrder": consume_order, "remark": remark, "messageTtlMinutes": message_ttl_minutes})
        if status != 201:
            raise OtpError(payload.get("code", "OTP_QUEUE_CREATE_FAILED"))
        return OtpQueue(str(payload["queueId"]), str(payload["queueName"]), int(payload.get("pendingCount", 0)), int(payload.get("consumedCount", 0)), str(payload.get("consumeOrder", consume_order)), str(payload.get("remark", remark)), str(payload.get("status", "ACTIVE")), int(payload.get("messageTtlMinutes", message_ttl_minutes)))

    def queue_messages(self, queue: str, *, page: int = 1, page_size: int = 20) -> dict[str, Any]:
        status, payload = self.transport.get(f"/api/v1/otp/queues/{queue}/messages?page={page}&pageSize={page_size}")
        if status != 200:
            raise OtpError(payload.get("code", "OTP_QUEUE_MESSAGES_FAILED"))
        return payload

    def open_session(
        self,
        *,
        channel: str,
        timeout_seconds: int = 120,
        execution_id: str | None = None,
        request_id: str | None = None,
    ) -> OtpSession:
        """Occupy the phone before the caller sends the verification code.

        ``request_id`` is an optional idempotency key: retrying with the same key
        replays the active Session instead of raising ``CHANNEL_BUSY``.
        """
        body: dict[str, Any] = {
            "channelId": channel,
            "executionId": execution_id or os.getenv("RPA_EXECUTION_ID", "current"),
            "timeoutSeconds": timeout_seconds,
        }
        if request_id:
            body["requestId"] = request_id
        status, payload = self.transport.post("/api/v1/otp/sessions", body)
        if status == 409 and payload.get("code") == "PHONE_BUSY":
            # Do not trigger send-code when the phone is held by another flow.
            raise OtpPhoneBusy("PHONE_BUSY")
        if status == 409 and payload.get("code") == "CHANNEL_BUSY":
            raise OtpChannelBusy("CHANNEL_BUSY")
        if status not in (200, 201):
            raise OtpError(payload.get("code", "OTP_SESSION_FAILED"))
        return OtpSession(self, str(payload["sessionId"]), str(payload["channelId"]), timeout_seconds)

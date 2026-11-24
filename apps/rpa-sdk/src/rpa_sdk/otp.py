from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import quote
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

    def close(self) -> None:
        if self._closed:
            return
        status, payload = self.client.transport.delete(
            f"/api/v1/otp/sessions/{self.session_id}"
        )
        if status not in (200, 204, 404):
            raise OtpError(payload.get("code", "OTP_SESSION_CLOSE_FAILED"))
        self._closed = True

    def wait_code(self) -> str:
        deadline = time.monotonic() + self.timeout_seconds
        while True:
            status, payload = self.client.transport.get(f"/api/v1/otp/sessions/{self.session_id}/code")
            if status == 408 and time.monotonic() < deadline:
                time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
                continue
            if status == 408:
                self.close()
                raise OtpTimeout(payload.get("code", "OTP_TIMEOUT"))
            if status == 410 and payload.get("code") == "OTP_SESSION_EXPIRED":
                # Server-side expiry already released the locks; stop polling.
                self._closed = True
                raise OtpSessionExpired("OTP_SESSION_EXPIRED")
            if status == 410 and payload.get("code") == "OTP_EXPIRED":
                self.close()
                raise OtpError("OTP_EXPIRED")
            if status != 200:
                self.close()
                raise OtpError(payload.get("code", "OTP_WAIT_FAILED"))
            self._closed = True
            if payload.get("content") is not None:
                return extract_code(str(payload["content"]))
            # Keep compatibility with older API deployments during rollout.
            return str(payload["code"])


class OtpClient:
    def __init__(self, transport: Transport) -> None:
        self.transport = transport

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

"""拼多多旧流程在 Python 3.11 下访问平台短信通道。"""

from datetime import datetime, timezone
import math
import os
import re
import time
from urllib.parse import quote, urlsplit

import requests


DEFAULT_OTP_BASE_URL = "http://rpa-platform-api.dev.jianke.com"
OTP_RESOLVE_TIMEOUT_SECONDS = 45
OTP_QUEUE_POLL_SECONDS = 4
OTP_POLL_SECONDS = 1


class OtpError(RuntimeError):
    pass


def normalize_phone(value):
    digits = re.sub(r"[^0-9]", "", str(value or ""))
    if len(digits) == 15 and digits.startswith("0086"):
        return digits[4:]
    if len(digits) == 13 and digits.startswith("86"):
        return digits[2:]
    return digits


def _base_url():
    for name in ("PDD_OTP_BASE_URL", "RPA_CENTER_URL", "RPA_PLATFORM_API"):
        value = (os.getenv(name) or "").strip()
        if value:
            return value.rstrip("/")
    return DEFAULT_OTP_BASE_URL


def _request(session, method, url, **kwargs):
    kwargs.setdefault("timeout", 15)
    kwargs.setdefault("allow_redirects", False)
    try:
        response = session.request(method, url, **kwargs)
    except requests.RequestException:
        raise OtpError("平台短信服务请求失败") from None
    if response.status_code == 204:
        return response.status_code, {}
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        raise OtpError("平台短信服务返回格式无效")
    return response.status_code, payload


def _items(session, url, **kwargs):
    status, payload = _request(session, "GET", url, **kwargs)
    if status != 200 or not isinstance(payload.get("items"), list):
        raise OtpError(f"短信服务列表请求返回 HTTP {status}")
    return [item for item in payload["items"] if isinstance(item, dict)]


def _fetch_queues_with_retry(session, api, deadline):
    resolve_deadline = min(deadline, time.monotonic() + OTP_RESOLVE_TIMEOUT_SECONDS)
    attempt = 0
    last_error = None
    while time.monotonic() < resolve_deadline:
        attempt += 1
        try:
            return _items(session, f"{api}/queues")
        except OtpError as exc:
            last_error = exc
        time.sleep(min(3, max(0, resolve_deadline - time.monotonic())))
    detail = f"：{last_error}" if last_error else ""
    raise OtpError(f"查询 OTP 队列超时（重试 {attempt} 次）{detail}")


def _find_channel(session, api, phone, deadline):
    if not phone:
        raise OtpError("缺少登录手机号，无法匹配拼多多短信通道")
    matches = set()
    for queue in _fetch_queues_with_retry(session, api, deadline):
        queue_id = queue.get("queueId")
        if not isinstance(queue_id, str) or not queue_id or queue.get("status", "ACTIVE") != "ACTIVE":
            continue
        queue_url = f"{api}/queues/{quote(queue_id, safe='')}"
        try:
            channels = _items(session, queue_url + "/channels")
        except OtpError:
            continue
        for channel in channels:
            channel_id = channel.get("channelId")
            rules = f"{channel.get('keywordPatterns') or []} {channel.get('senderPattern') or ''}"
            if (
                isinstance(channel_id, str)
                and channel_id
                and normalize_phone(channel.get("phoneNumber")) == phone
                and "拼多多" in rules
            ):
                matches.add((queue_url, channel_id))
    if not matches:
        raise OtpError("未找到手机号对应的拼多多短信通道，请确认短信规则关键字包含“拼多多”")
    if len(matches) > 1:
        raise OtpError("匹配到多个拼多多短信通道，请为该手机号保留唯一通道")
    return matches.pop()


def _code(payload):
    codes = re.findall(
        r"(?<![0-9])[0-9]{4,8}(?![0-9])",
        str(payload.get("content") or payload.get("code") or ""),
    )
    return codes[0] if len(codes) == 1 else None


def _timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)


def _queued_code(session, api, queue, channel, since):
    """从同一手机号和通道读取本次密码提交后的有效短信。"""
    now = datetime.now(timezone.utc)
    candidates = []
    for item in _items(session, queue + "/messages", params={"page": 1, "pageSize": 50}):
        if item.get("channelId") != channel or item.get("status") != "AVAILABLE":
            continue
        enqueued = _timestamp(item.get("enqueuedAt"))
        expires = _timestamp(item.get("expiresAt"))
        message_id, code = item.get("messageId"), _code(item)
        if (
            isinstance(message_id, str)
            and message_id
            and code
            and enqueued
            and since <= enqueued <= now
            and expires
            and expires > now
        ):
            candidates.append((enqueued, message_id, code))
    for _, message_id, code in sorted(candidates, reverse=True):
        status, _ = _request(
            session, "POST", f"{api}/messages/{quote(message_id, safe='')}/consume"
        )
        if status == 200:
            return code
        if status not in {404, 409, 410}:
            raise OtpError("无法消费拼多多短信")
    return None


def _open_session(session, api, channel, deadline):
    timeout = math.ceil(min(120, deadline - time.monotonic()))
    if timeout <= 0:
        return None, "timeout"
    status, payload = _request(session, "POST", f"{api}/sessions", json={
        "channelId": channel,
        "executionId": os.getenv("RPA_EXECUTION_ID") or "pdd-legacy-sale",
        "timeoutSeconds": timeout,
    })
    if status not in {200, 201}:
        return None, f"HTTP {status}"
    session_id = payload.get("sessionId")
    if not isinstance(session_id, str) or not session_id:
        return None, "invalid response"
    return session_id, ""


def _close_session(session, session_url):
    try:
        _request(session, "DELETE", session_url)
    except OtpError:
        pass


def get_sms_code(phone, deadline, *, send, is_active, submitted_at):
    """Poll for a code, checking the send button only after both sources come up empty."""
    base = _base_url()
    parsed = urlsplit(base)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.query or parsed.fragment:
        raise OtpError("短信服务地址格式无效")
    api = base + "/api/v1/otp"
    deadline = min(deadline, time.monotonic() + 120)
    with requests.Session() as session:
        queue, channel = _find_channel(session, api, phone, deadline)
        session_id = None
        session_url = None
        next_session_attempt = 0
        next_queue_scan = 0
        send_resolved = False
        last_status = ""
        try:
            while time.monotonic() < deadline and is_active():
                now = time.monotonic()
                if session_id is None and now >= next_session_attempt:
                    try:
                        session_id, last_status = _open_session(session, api, channel, deadline)
                    except OtpError as exc:
                        last_status = str(exc)
                    if session_id:
                        session_url = f"{api}/sessions/{quote(session_id, safe='')}"
                    else:
                        next_session_attempt = now + OTP_QUEUE_POLL_SECONDS

                if session_id and session_url:
                    try:
                        status, payload = _request(session, "GET", session_url + "/code")
                    except OtpError as exc:
                        status, payload = 503, {}
                        last_status = str(exc)
                    if status == 200:
                        code = _code(payload)
                        if not code:
                            raise OtpError("短信中未找到唯一的验证码")
                        return code
                    if status == 410 or (400 <= status < 500 and status != 408):
                        last_status = f"会话 HTTP {status}"
                        _close_session(session, session_url)
                        session_id = session_url = None
                        next_session_attempt = time.monotonic() + OTP_QUEUE_POLL_SECONDS
                    elif status >= 500:
                        last_status = f"会话 HTTP {status}"

                now = time.monotonic()
                if now >= next_queue_scan:
                    try:
                        code = _queued_code(session, api, queue, channel, submitted_at)
                    except OtpError as exc:
                        code = None
                        last_status = str(exc)
                    next_queue_scan = time.monotonic() + OTP_QUEUE_POLL_SECONDS
                    if code:
                        return code

                if session_id and not send_resolved and time.monotonic() < deadline and is_active():
                    send_resolved = send(deadline) is not None

                time.sleep(min(OTP_POLL_SECONDS, max(0, deadline - time.monotonic())))

            if not is_active():
                return None
            detail = f"（最近状态：{last_status}）" if last_status else ""
            raise OtpError(f"等待拼多多短信验证码超时{detail}")
        finally:
            if session_url:
                _close_session(session, session_url)

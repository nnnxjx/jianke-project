# -*- coding: utf-8 -*-
"""短信验证码来源：平台 OTP 服务（安卓短信接收器）。

与快手 ``kuaishou_sale/login.py`` 的取码逻辑一致，只把关键字换成「京东」：

1. ``JD_SMS_CODE``：直接给定验证码，仅本地联调；
2. ``JD_SMS_CODE_URL``：通用 HTTP 接口，轮询直到返回验证码；
3. ``JD_OTP_BASE_URL``：平台 OTP 会话；``JD_OTP_CHANNEL_ID`` 可显式指定通道，
   缺省按手机号自动查找关键字含「京东」的通道。

会话取码有个硬约束：只返回 ``created_at >= session.created_at`` 的消息。
短信早于会话到达（重试、上一轮残留）时会话永远看不到，因此每轮再扫一次队列兜底。
"""
from __future__ import annotations

from datetime import datetime, timezone
import os
import re
import time
from typing import Any, Callable

import requests

DEFAULT_OTP_BASE_URL = "http://rpa-platform-api.dev.jianke.com"
SMS_CODE_TIMEOUT_SECONDS = int(os.getenv("JD_SMS_CODE_TIMEOUT", "120"))
SMS_CODE_POLL_SECONDS = float(os.getenv("JD_SMS_CODE_POLL", "2"))
KEYWORD = "京东"

LogFn = Callable[..., None]
# 等码期间的中断检查：页面可能弹出二次验证/已被踢回登录页
AbortCheck = Callable[[], None]


class OtpError(RuntimeError):
    """取码失败：带稳定错误码。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _log(log: LogFn | None, stage: str, detail: str = "") -> None:
    if log is None:
        return
    try:
        log(stage, detail)
    except TypeError:
        log(stage)


def otp_base_url() -> str:
    for name in ("JD_OTP_BASE_URL", "RPA_CENTER_URL", "RPA_PLATFORM_API"):
        value = (os.getenv(name) or "").strip()
        if value:
            return value.rstrip("/")
    return DEFAULT_OTP_BASE_URL


def normalize_phone(phone: str) -> str:
    """归一化成 E.164（+86 前缀），用于和平台通道的手机号比对。"""
    digits = re.sub(r"\D", "", str(phone or ""))
    if not digits:
        return ""
    if digits.startswith("86") and len(digits) == 13:
        return "+" + digits
    if len(digits) == 11:
        return "+86" + digits
    return "+" + digits


def extract_sms_code(payload: Any) -> str:
    """从接口返回（dict / 文本）中提取 4~8 位短信验证码。"""
    if payload is None:
        raise OtpError("LOGIN_SMS_CODE_INVALID", "验证码接口返回为空")
    if isinstance(payload, dict):
        for key in ("verificationCode", "smsCode", "otpCode"):
            value = payload.get(key)
            if isinstance(value, (str, int)) and re.fullmatch(r"\d{4,8}", str(value).strip()):
                return str(value).strip()
        for key in ("content", "message", "body", "data", "result"):
            value = payload.get(key)
            if isinstance(value, (dict, str)):
                try:
                    return extract_sms_code(value)
                except OtpError:
                    continue
        value = payload.get("code")
        if (
            isinstance(value, (str, int))
            and re.fullmatch(r"\d{4,8}", str(value).strip())
            and not {"data", "result", "message", "msg"} & set(payload)
        ):
            return str(value).strip()
        raise OtpError("LOGIN_SMS_CODE_NOT_FOUND", "验证码接口返回中没有验证码")
    match = re.search(r"(?<!\d)(\d{4,8})(?!\d)", str(payload))
    if match:
        return match.group(1)
    raise OtpError("LOGIN_SMS_CODE_NOT_FOUND", "文本中没有 4~8 位验证码")


def _fetch_queues_with_retry(base: str, log: LogFn | None = None) -> list[dict]:
    """队列接口短暂 5xx/网络抖动时重试，避免一撞就失败。"""
    timeout = float(os.getenv("JD_OTP_RESOLVE_TIMEOUT", "45"))
    deadline = time.monotonic() + timeout
    last_detail = ""
    while True:
        try:
            response = requests.get(f"{base}/api/v1/otp/queues", timeout=15)
            if response.status_code == 200:
                return (response.json() or {}).get("items", [])
            last_detail = f"HTTP {response.status_code}"
        except Exception as exc:  # 网络异常
            last_detail = str(exc)
        if time.monotonic() >= deadline:
            raise OtpError(
                "LOGIN_OTP_UNAVAILABLE",
                f"OTP 服务暂不可用（GET /otp/queues -> {last_detail}）",
            )
        _log(log, "OTP 服务暂不可用，稍后重试", last_detail)
        time.sleep(3)


def resolve_otp_channel(base: str, phone: str, log: LogFn | None = None) -> tuple[str, str]:
    """按手机号找平台的短信通道，返回 (channelId, queueId)。

    只认关键字含「京东」的通道：关键字只写「验证码」的通道会和抖店/快手通道
    同时命中，安卓端判定 CONFLICT 后一条都不上报。
    """
    normalized = normalize_phone(phone)
    if not normalized:
        raise OtpError("LOGIN_OTP_CHANNEL_MISSING", "缺少登录手机号，无法查找短信通道")
    queues = _fetch_queues_with_retry(base, log)
    candidates: list[tuple[str, str, list[str]]] = []
    for queue in queues:
        queue_id = queue.get("queueId")
        if not queue_id:
            continue
        try:
            channels = requests.get(
                f"{base}/api/v1/otp/queues/{queue_id}/channels", timeout=15
            ).json().get("items", [])
        except Exception:
            continue
        for channel in channels:
            if normalize_phone(channel.get("phoneNumber")) != normalized:
                continue
            keywords = [str(item) for item in (channel.get("keywordPatterns") or [])]
            if KEYWORD not in "".join(keywords):
                continue
            candidates.append((str(channel.get("channelId")), str(queue_id), keywords))
    if not candidates:
        raise OtpError(
            "LOGIN_OTP_CHANNEL_MISSING",
            f"未找到手机号 {normalized} 的京东短信通道：请在安卓短信接收器 App 新增规则"
            f"（该卡槽 + 该号码 + 关键字「{KEYWORD}」+ 队列），保存后重试。"
            f"关键字必须含「{KEYWORD}」，只写「验证码」会和现有通道冲突导致两边都收不到",
        )
    channel_id, queue_id, keywords = candidates[0]
    _log(log, "使用短信通道", f"{channel_id} 队列={queue_id} 关键字={keywords}")
    return channel_id, queue_id


def _timestamp(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class SmsCodeProvider:
    """按优先级取短信验证码，运行在 Agent 机器上。"""

    def __init__(
        self,
        *,
        timeout: float | None = None,
        log: LogFn | None = None,
        abort_check: AbortCheck | None = None,
    ) -> None:
        self.timeout = float(timeout if timeout is not None else SMS_CODE_TIMEOUT_SECONDS)
        self.poll_seconds = SMS_CODE_POLL_SECONDS
        self.log = log
        self.abort_check = abort_check
        self._phone = ""
        self._channel: tuple[str, str] | None = None
        self._session_id: str | None = None
        self._poll_count = 0
        self._last_scan = 0.0
        self._last_status = ""

    # ------------------------------------------------------------------ 对外
    def fetch(
        self, phone: str, *, send: Callable[[], None] | None = None, since: datetime | None = None
    ) -> str:
        static = (os.getenv("JD_SMS_CODE") or "").strip()
        if static:
            if send:
                send()
            _log(self.log, "使用内置验证码（JD_SMS_CODE）")
            return static
        self._phone = phone
        if not self._configured(phone):
            raise OtpError(
                "LOGIN_SMS_CODE_UNAVAILABLE",
                "未配置验证码接口：请设置 JD_SMS_CODE_URL，或 JD_OTP_BASE_URL"
                "（JD_OTP_CHANNEL_ID 可选，缺省按手机号自动查找京东通道）",
            )
        base = otp_base_url()
        url = (os.getenv("JD_SMS_CODE_URL") or "").strip()
        deadline = time.monotonic() + self.timeout
        self._channel = None
        self._last_scan = float("-inf")
        last_error: Exception | None = None
        try:
            if url and send:
                send()
            while True:
                if self.abort_check is not None:
                    self.abort_check()
                code = None
                if not url:
                    channel, queue = self._resolve_platform_channel(base)
                    if self._open_session(base, channel) and send:
                        send()
                        send = None
                try:
                    if url:
                        code = self._fetch_http(url)
                    elif self._session_id:
                        code = self._session_code(base)
                        if not code and self._session_id and since is not None:
                            code = self._scan_queue_code(base, channel, queue, since)
                except OtpError:
                    raise
                except Exception as exc:  # 网络抖动：继续轮询
                    last_error = exc
                if code:
                    _log(self.log, "已获取短信验证码")
                    return code
                if time.monotonic() >= deadline:
                    break
                time.sleep(self.poll_seconds)
            detail = last_error or "接口未返回验证码"
            if self._last_status:
                detail = f"{detail}（最近状态：{self._last_status}）"
            raise OtpError(
                "LOGIN_SMS_CODE_TIMEOUT",
                f"等待短信验证码超时（{int(self.timeout)}s）：{detail}",
            )
        finally:
            # 没取到码就释放会话，否则手机号被占住，下一轮会一直 409
            if self._session_id:
                self._close_session(base)

    @staticmethod
    def _configured(phone: str = "") -> bool:
        if (os.getenv("JD_SMS_CODE_URL") or "").strip():
            return True
        if (os.getenv("JD_OTP_CHANNEL_ID") or "").strip():
            return True
        return bool(phone or (os.getenv("JD_OTP_PHONE") or "").strip())

    # -------------------------------------------------------------- 取码实现
    def _fetch_http(self, url: str) -> str | None:
        response = requests.get(url, params={"phone": self._phone}, timeout=15)
        if response.status_code >= 400:
            return None
        try:
            payload = response.json()
        except ValueError:
            payload = response.text
        try:
            return extract_sms_code(payload)
        except OtpError:
            return None

    def _resolve_platform_channel(self, base: str) -> tuple[str, str]:
        if self._channel is None:
            explicit = (os.getenv("JD_OTP_CHANNEL_ID") or "").strip()
            if explicit:
                self._channel = (explicit, self._queue_of_channel(base, explicit))
            else:
                self._channel = resolve_otp_channel(
                    base, self._phone or os.getenv("JD_OTP_PHONE", ""), self.log
                )
        return self._channel

    def _open_session(self, base: str, channel: str) -> bool:
        if self._session_id:
            return True
        try:
            response = requests.post(
                f"{base}/api/v1/otp/sessions",
                json={
                    "channelId": channel,
                    "executionId": os.getenv("RPA_EXECUTION_ID", "jd-login"),
                    "timeoutSeconds": 120,
                },
                timeout=15,
            )
            if response.status_code == 409:
                self._last_status = "409 PHONE_BUSY"
                self._log_poll("会话被占用", "409")
            elif response.status_code in (200, 201):
                self._session_id = str((response.json() or {}).get("sessionId") or "").strip() or None
            else:
                self._last_status = f"create HTTP {response.status_code}"
                self._log_poll("会话创建失败", str(response.status_code))
        except (requests.RequestException, ValueError):
            self._last_status = "无法建立短信会话"
        return bool(self._session_id)

    def _session_code(self, base: str) -> str | None:
        try:
            code_response = requests.get(
                f"{base}/api/v1/otp/sessions/{self._session_id}/code", timeout=30
            )
        except Exception:
            return None
        if code_response.status_code == 200:
            code = extract_sms_code(code_response.json() or {})
            self._close_session(base)
            return code
        if code_response.status_code == 408:
            self._log_poll("会话暂无短信", "408")
            return None
        if code_response.status_code >= 500:
            # 网关抖动：会话仍有效，保留继续轮询
            self._last_status = f"code HTTP {code_response.status_code}"
            self._log_poll("短信服务异常", str(code_response.status_code))
            return None
        self._last_status = f"code HTTP {code_response.status_code}"
        self._log_poll("会话失效", str(code_response.status_code))
        self._session_id = None
        return None

    def _scan_queue_code(self, base: str, channel: str, queue: str, since: datetime) -> str | None:
        """在持有会话时，只补收本次密码提交后入队的有效短信。"""
        if not queue:
            return None
        now = time.monotonic()
        if now - self._last_scan < 4:
            return None
        self._last_scan = now
        try:
            response = requests.get(
                f"{base}/api/v1/otp/queues/{queue}/messages",
                params={"page": 1, "pageSize": 50},
                timeout=15,
            )
            if response.status_code != 200:
                self._last_status = f"queue HTTP {response.status_code}"
                return None
            items = (response.json() or {}).get("items", [])
        except Exception:
            return None
        now_utc = datetime.now(timezone.utc)
        candidates = []
        for item in items:
            if str(item.get("channelId")) != channel:
                continue
            if str(item.get("status")) != "AVAILABLE":
                continue
            arrived = _timestamp(item.get("enqueuedAt"))
            expires = _timestamp(item.get("expiresAt"))
            message_id = str(item.get("messageId") or "")
            if not message_id or arrived is None or not since <= arrived <= now_utc or expires is None or expires <= now_utc:
                continue
            try:
                code = extract_sms_code(item.get("content") or "")
            except OtpError:
                continue
            candidates.append((arrived, message_id, code))
        for _, message_id, code in sorted(candidates, reverse=True):
            response = requests.post(f"{base}/api/v1/otp/messages/{message_id}/consume", timeout=10)
            if response.status_code == 200:
                _log(self.log, "从队列直接取到验证码", message_id)
                return code
        return None

    @staticmethod
    def _queue_of_channel(base: str, channel_id: str) -> str:
        try:
            queues = requests.get(f"{base}/api/v1/otp/queues", timeout=15).json().get("items", [])
        except Exception:
            return ""
        for queue in queues:
            queue_id = queue.get("queueId")
            if not queue_id:
                continue
            try:
                channels = requests.get(
                    f"{base}/api/v1/otp/queues/{queue_id}/channels", timeout=15
                ).json().get("items", [])
            except Exception:
                continue
            if any(str(item.get("channelId")) == channel_id for item in channels):
                return str(queue_id)
        return ""

    def _log_poll(self, stage: str, detail: str) -> None:
        self._poll_count += 1
        if self._poll_count <= 3:
            _log(self.log, f"等待验证码·{stage}", detail)

    def _close_session(self, base: str) -> None:
        session_id, self._session_id = self._session_id, None
        if not session_id:
            return
        try:
            requests.delete(f"{base}/api/v1/otp/sessions/{session_id}", timeout=10)
        except Exception:
            pass

"""快手小店商家后台的短信验证码登录。

登录入口固定为开店引导页 ``s.kwaixiaodian.com/zone/store/create/guide``
（未登录会被重定向到 ``login.kwaixiaodian.com?biz=zone``）。

登录步骤：我是员工（默认，可用 KS_LOGIN_ROLE=owner 切店主）→ 短信登录 → 填写手机号 → 发送验证码（从配置的接口取码）
→ 点击登录 → 校验回到商家后台。

登录过程可能触发二次验证（语音验证码）。本模块**不自动处理**该场景：
检测到后直接抛 :class:`SecondVerificationRequired`，由调用方记录错误并退出。
"""

from __future__ import annotations

import os
import re
import time
from datetime import datetime, timezone
from typing import Any, Callable

import requests
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

from common.utils.driver import set_page_zoom

LOGIN_ENTRY_URL = os.getenv(
    "KS_LOGIN_ENTRY_URL",
    "https://s.kwaixiaodian.com/zone/store/create/guide?source=bing_sem",
)
LOGIN_HOST = "login.kwaixiaodian.com"
SMS_CODE_TIMEOUT_SECONDS = int(os.getenv("KS_SMS_CODE_TIMEOUT", "120"))
# 平台 OTP 服务地址：优先环境变量，其次 Agent 注入的中心地址，最后回落到开发平台。
# 平台执行时流程代码跑在 Agent 的 packages 目录里，读不到仓库的 .env.local，
# 所以这里必须有默认值，否则会报 LOGIN_SMS_CODE_UNAVAILABLE。
DEFAULT_OTP_BASE_URL = "http://rpa-platform-api.dev.jianke.com"
SMS_CODE_POLL_SECONDS = float(os.getenv("KS_SMS_CODE_POLL", "2"))

# 二次验证（语音验证码）出现时的页面文案
SECOND_VERIFICATION_HINTS = ("语音验证码", "手机号码验证", "获取语音验证码")
# 发送验证码按钮的文案，不同页面版本不一致，按顺序尝试
SEND_CODE_TEXTS = ("发送验证码", "获取验证码")
# 登录身份 → (身份 tab 文案, 主登录按钮文案)
# 店主 = 快手小店商家账号；员工 = 快手商家子账号
ROLE_TEXTS = {
    "owner": ("我是店主", "快手APP账号授权登录"),
    "staff": ("我是员工", "快手商家账号登录"),
}
DEFAULT_LOGIN_ROLE = "staff"
# 登录失败时页面上的常见提示
LOGIN_ERROR_HINTS = (
    "验证码错误",
    "验证码不正确",
    "验证码已失效",
    "验证码已过期",
    "手机号未注册",
    "账号不存在",
    "请重新输入",
)

LogFn = Callable[[str, str], None] | Callable[[str], None]


class LoginError(RuntimeError):
    """登录流程失败：带稳定错误码，便于写进结果和日志。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class SecondVerificationRequired(LoginError):
    """登录触发二次验证（语音验证码）：不自动处理，直接退出。"""

    def __init__(self, message: str = "登录触发二次验证（语音验证码），需人工处理") -> None:
        super().__init__("LOGIN_SECOND_VERIFICATION", message)


def _log(log: LogFn | None, stage: str, detail: str = "") -> None:
    if log is None:
        return
    try:
        if detail:
            log(stage, detail)
        else:
            log(stage)
    except TypeError:
        log(f"{stage}: {detail}" if detail else stage)


def _quote(text: str) -> str:
    if "'" not in text:
        return f"'{text}'"
    if '"' not in text:
        return f'"{text}"'
    raise ValueError(f"不支持的文案: {text}")


def _is_displayed(element: Any) -> bool:
    try:
        return bool(element.is_displayed())
    except WebDriverException:
        return False


_JS_FIND_TEXT = """
const needle = arguments[0];
const excludes = arguments[1] || [];
const exact = !!arguments[2];
const limit = arguments[3] || 5;
const nodes = document.querySelectorAll(
  'button, a, span, div, li, label, p, i, em, strong, h1, h2, h3, h4, h5, td, dt, dd, input[type=submit]'
);
const out = [];
for (const el of nodes) {
  const text = (el.innerText || el.textContent || '').trim();
  if (!text || text.length > 40) continue;
  if (exact ? text !== needle : text.indexOf(needle) < 0) continue;
  let excluded = false;
  for (const word of excludes) {
    if (word && text.indexOf(word) >= 0) { excluded = true; break; }
  }
  if (excluded) continue;
  const rect = el.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) continue;
  const style = window.getComputedStyle(el);
  if (style.visibility === 'hidden' || style.display === 'none' || style.opacity === '0') continue;
  let hasInner = false;
  for (const child of el.children) {
    const ct = (child.innerText || child.textContent || '').trim();
    if (!ct) continue;
    if (exact ? ct === needle : ct.indexOf(needle) >= 0) { hasInner = true; break; }
  }
  if (hasInner) continue;
  out.push(el);
  if (out.length >= limit) break;
}
return out;
"""


def _find_text_elements(
    browser: Any,
    text: str,
    *,
    excludes: tuple[str, ...] = (),
    exact: bool = False,
    limit: int = 5,
) -> list[Any]:
    """返回页面上文字匹配且最内层的可见元素。

    优先用一次 JS 扫描：XPath ``contains(normalize-space(.), ...)`` 会枚举整棵
    DOM 的文本值，在快手这种大 SPA 上能把渲染线程拖到几十秒，表现为“卡住”。
    """
    try:
        found = browser.execute_script(
            _JS_FIND_TEXT, text, list(excludes), exact, limit
        )
        if found is not None:
            return list(found)
    except WebDriverException:
        pass
    # 回退：只匹配直接文本节点，同样是廉价查询
    xpath = (
        f"//*[normalize-space(text())={_quote(text)}]"
        if exact
        else f"//*[contains(text(), {_quote(text)})]"
    )
    try:
        candidates = browser.find_elements(By.XPATH, xpath)
    except WebDriverException:
        return []
    matched: list[Any] = []
    for element in candidates:
        try:
            label = (element.text or "").strip()
        except WebDriverException:
            continue
        if not label or len(label) > 40:
            continue
        if any(word in label for word in excludes):
            continue
        if _is_displayed(element):
            matched.append(element)
        if len(matched) >= limit:
            break
    return matched


def _first_visible_text(browser: Any, hints: tuple[str, ...]) -> str | None:
    for hint in hints:
        if _find_text_elements(browser, hint):
            return hint
    return None


def detect_second_verification(browser: Any) -> str | None:
    """检测是否弹出了二次验证（语音验证码），返回命中的文案。

    弹窗可能挂 iframe 里（跨域），所以主文档找不到时再逐个 frame 扫一遍。
    """
    hint = _first_visible_text(browser, SECOND_VERIFICATION_HINTS)
    if hint:
        return hint
    try:
        frames = browser.find_elements(By.TAG_NAME, "iframe")
    except WebDriverException:
        return None
    for frame in frames:
        try:
            browser.switch_to.frame(frame)
        except WebDriverException:
            continue
        try:
            hint = _first_visible_text(browser, SECOND_VERIFICATION_HINTS)
            if hint:
                return hint
        finally:
            try:
                browser.switch_to.default_content()
            except WebDriverException:
                pass
    return None


def _raise_if_second_verification(browser: Any) -> None:
    hint = detect_second_verification(browser)
    if hint:
        raise SecondVerificationRequired(
            f"登录触发二次验证（页面提示：{hint}），需人工处理"
        )


def _click_text(
    browser: Any,
    text: str,
    *,
    timeout: float = 10,
    excludes: tuple[str, ...] = (),
    exact: bool = False,
    required: bool = True,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        elements = _find_text_elements(browser, text, excludes=excludes, exact=exact)
        if elements:
            element = elements[0]
            try:
                element.click()
                return True
            except WebDriverException:
                try:
                    browser.execute_script("arguments[0].click();", element)
                    return True
                except WebDriverException:
                    pass
        time.sleep(0.3)
    if required:
        raise LoginError("LOGIN_ELEMENT_NOT_FOUND", f"登录页未找到可点击元素：{text}")
    return False


LOGIN_BUTTON_EXCLUDES = ("员工", "扫码", "语音", "密码", "短信", "注册")


def _click_send_code(browser: Any, *, timeout: float = 15) -> None:
    """点击发送验证码按钮。

    快手不同版本/AB 实验上文案不一样（「发送验证码」/「获取验证码」），
    两个都试；必须排除「获取语音验证码」，那是二次验证的入口。
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for text in SEND_CODE_TEXTS:
            elements = _find_text_elements(browser, text, excludes=("语音",))
            if not elements:
                continue
            element = elements[0]
            try:
                element.click()
            except WebDriverException:
                browser.execute_script("arguments[0].click();", element)
            return
        time.sleep(0.3)
    raise LoginError(
        "LOGIN_ELEMENT_NOT_FOUND",
        "登录页未找到发送验证码按钮（已尝试：" + "、".join(SEND_CODE_TEXTS) + "）",
    )


def _click_login_button(
    browser: Any, *, primary: str = "快手商家账号登录", timeout: float = 10
) -> None:
    """点击登录按钮：优先官方主按钮文案，其次页面上的 button/登录。"""
    if _click_text(browser, primary, timeout=3, required=False):
        return
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            buttons = browser.find_elements(
                By.XPATH,
                "//button[contains(normalize-space(.), '登录')]"
                " | //*[@role='button'][contains(normalize-space(.), '登录')]",
            )
        except WebDriverException:
            buttons = []
        for button in buttons:
            try:
                label = (button.text or "").strip()
            except WebDriverException:
                continue
            if not label or len(label) > 30:
                continue
            if any(word in label for word in LOGIN_BUTTON_EXCLUDES):
                continue
            if not _is_displayed(button):
                continue
            try:
                button.click()
            except WebDriverException:
                browser.execute_script("arguments[0].click();", button)
            return
        time.sleep(0.3)
    raise LoginError("LOGIN_BUTTON_NOT_FOUND", "登录页未找到登录按钮")


def _find_input(browser: Any, xpaths: tuple[str, ...]) -> Any | None:
    for xpath in xpaths:
        try:
            elements = browser.find_elements(By.XPATH, xpath)
        except WebDriverException:
            continue
        for element in elements:
            if _is_displayed(element):
                return element
    return None


def _type_into(browser: Any, element: Any, value: str) -> None:
    try:
        element.click()
    except WebDriverException:
        browser.execute_script("arguments[0].click();", element)
    try:
        element.clear()
    except WebDriverException:
        pass
    if (getattr(element, "get_attribute", lambda _n: "")("value") or "") != "":
        # React 受控输入框 clear() 偶尔无效，退化为全选删除
        element.send_keys(Keys.CONTROL, "a")
        element.send_keys(Keys.DELETE)
    element.send_keys(value)


def _login_surface_present(browser: Any) -> bool:
    """登录页是否还在（URL 或登录组件仍在）。"""
    try:
        if LOGIN_HOST in (browser.current_url or "").lower():
            return True
    except WebDriverException:
        pass
    if _find_text_elements(browser, "短信登录"):
        return True
    return _find_input(
        browser, ("//input[contains(@placeholder,'手机号')]",)
    ) is not None


def _logged_in_marker(browser: Any) -> bool:
    try:
        if browser.find_elements(By.ID, "DropDownContainer"):
            return True
    except WebDriverException:
        pass
    return bool(
        _find_text_elements(browser, "商品管理")
        or _find_text_elements(browser, "我的店铺")
        or _find_text_elements(browser, "店铺管理")
    )


def is_logged_in(browser: Any) -> bool:
    if _login_surface_present(browser):
        return False
    return _logged_in_marker(browser)


def extract_sms_code(payload: Any) -> str:
    """从接口返回（dict / 文本）中提取 4~8 位短信验证码。"""
    if payload is None:
        raise LoginError("LOGIN_SMS_CODE_INVALID", "验证码接口返回为空")
    if isinstance(payload, dict):
        # 先取语义明确的键：业务码（如 code=1000）可能是 4 位，不能当成验证码
        for key in ("verificationCode", "smsCode", "otpCode"):
            value = payload.get(key)
            if isinstance(value, (str, int)) and re.fullmatch(r"\d{4,8}", str(value).strip()):
                return str(value).strip()
        for key in ("content", "message", "body", "data", "result"):
            value = payload.get(key)
            if isinstance(value, (dict, str)):
                try:
                    return extract_sms_code(value)
                except LoginError:
                    continue
        value = payload.get("code")
        if (
            isinstance(value, (str, int))
            and re.fullmatch(r"\d{4,8}", str(value).strip())
            and not {"data", "result", "message", "msg"} & set(payload)
        ):
            return str(value).strip()
        raise LoginError("LOGIN_SMS_CODE_NOT_FOUND", "验证码接口返回中没有验证码")
    match = re.search(r"(?<!\d)(\d{4,8})(?!\d)", str(payload))
    if match is None:
        raise LoginError("LOGIN_SMS_CODE_NOT_FOUND", "验证码接口返回中没有验证码")
    return match.group(1)


def _normalize_phone(phone: str) -> str:
    """手机号统一成 E.164（平台通道里的号码格式）。"""
    digits = re.sub(r"\D", "", str(phone or ""))
    if not digits:
        return ""
    if len(digits) == 11:
        return f"+86{digits}"
    return f"+{digits}"


def _message_still_valid(item: dict) -> bool:
    """队列里过期的消息不能再拿去填登录框。"""
    value = item.get("expiresAt")
    if not value:
        return True
    try:
        expires = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return True
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires > datetime.now(timezone.utc)


OTP_RESOLVE_TIMEOUT_SECONDS = float(os.getenv("KS_OTP_RESOLVE_TIMEOUT", "45"))


def _fetch_queues_with_retry(base: str, log: LogFn | None = None) -> list[dict]:
    """队列列表：503/网络抖动时重试，避免一次抖动就判定服务不可用。"""
    deadline = time.monotonic() + OTP_RESOLVE_TIMEOUT_SECONDS
    attempt = 0
    detail = ""
    while True:
        attempt += 1
        try:
            response = requests.get(f"{base}/api/v1/otp/queues", timeout=15)
            if response.status_code == 200:
                return (response.json() or {}).get("items", [])
            detail = f"GET /otp/queues -> HTTP {response.status_code}"
        except Exception as exc:
            detail = f"查询 OTP 队列失败：{exc}"
        if time.monotonic() >= deadline:
            raise LoginError(
                "LOGIN_OTP_UNAVAILABLE",
                f"OTP 服务暂不可用（{detail}，已重试 {attempt} 次）",
            )
        if attempt <= 2:
            _log(log, "OTP 服务暂不可用，稍后重试", detail)
        time.sleep(3)


def _resolve_otp_channel(base: str, phone: str, log: LogFn | None = None) -> tuple[str, str]:
    """按手机号找平台的短信通道，返回 (channelId, queueId)。

    只认关键字含「快手」的通道：关键字只写「验证码」的通道会和抖店通道
    同时命中，安卓端判定 CONFLICT 后一条都不上报。
    通道（规则）是在安卓 App 里创建的，这里只做查找，不新建。
    """
    normalized = _normalize_phone(phone)
    if not normalized:
        raise LoginError("LOGIN_OTP_CHANNEL_MISSING", "缺少登录手机号，无法查找短信通道")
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
            if _normalize_phone(channel.get("phoneNumber")) != normalized:
                continue
            keywords = [str(item) for item in (channel.get("keywordPatterns") or [])]
            if "快手" not in "".join(keywords):
                continue
            candidates.append((str(channel.get("channelId")), str(queue_id), keywords))
    if not candidates:
        raise LoginError(
            "LOGIN_OTP_CHANNEL_MISSING",
            f"未找到手机号 {normalized} 的快手短信通道：请在安卓短信接收器 App 新增规则"
            f"（该卡槽 + 该号码 + 关键字「快手」+ 队列），保存后重试。"
            f"关键字必须含「快手」，只写「验证码」会和现有抖店通道冲突导致两边都收不到",
        )
    channel_id, queue_id, keywords = candidates[0]
    _log(log, "使用短信通道", f"{channel_id} 队列={queue_id} 关键字={keywords}")
    return channel_id, queue_id


class SmsCodeProvider:
    """短信验证码来源。

    按优先级选择：
    1. ``KS_SMS_CODE``：直接给定验证码，仅本地联调；
    2. ``KS_SMS_CODE_URL``：通用 HTTP 接口，轮询直到返回验证码；
    3. ``KS_OTP_BASE_URL``：平台 OTP 会话（安卓短信接收器）。
       ``KS_OTP_CHANNEL_ID`` 可显式指定通道；不指定时按手机号自动查找
       关键字含「快手」的通道（退而求其次找「验证码」通道）。
    """

    def __init__(
        self,
        *,
        timeout: float | None = None,
        log: LogFn | None = None,
        abort_check: Callable[[], None] | None = None,
    ) -> None:
        self.abort_check = abort_check
        self.timeout = float(timeout if timeout is not None else SMS_CODE_TIMEOUT_SECONDS)
        self.poll_seconds = SMS_CODE_POLL_SECONDS
        self.log = log
        self._otp_session_id: str | None = None
        self._otp_channel: tuple[str, str] | None = None
        self._phone = ""
        self._poll_count = 0
        self._last_scan = 0.0
        self._last_status = ""

    def fetch(self, phone: str) -> str:
        static = (os.getenv("KS_SMS_CODE") or "").strip()
        if static:
            return static
        self._phone = phone
        if not self._configured(phone):
            raise LoginError(
                "LOGIN_SMS_CODE_UNAVAILABLE",
                "未配置验证码接口：请设置 KS_SMS_CODE_URL，或 KS_OTP_BASE_URL"
                "（KS_OTP_CHANNEL_ID 可选，缺省按手机号自动查找快手通道）",
            )
        base = _otp_base_url()
        deadline = time.monotonic() + self.timeout
        last_error: Exception | None = None
        try:
            while True:
                if self.abort_check is not None:
                    # 等码期间页面可能弹出二次验证，及时中断，别干等到超时
                    self.abort_check()
                try:
                    code = self._fetch_once(phone)
                    if code:
                        _log(self.log, "已获取短信验证码")
                        return code
                except LoginError:
                    raise
                except Exception as exc:  # 网络抖动：继续轮询
                    last_error = exc
                if time.monotonic() >= deadline:
                    break
                time.sleep(self.poll_seconds)
            detail = last_error or "接口未返回验证码"
            if self._last_status:
                detail = f"{detail}（最近状态：{self._last_status}）"
            raise LoginError(
                "LOGIN_SMS_CODE_TIMEOUT",
                f"等待短信验证码超时（{int(self.timeout)}s）：{detail}",
            )
        finally:
            # 没取到码就释放会话：否则手机号被占住，下一轮会一直 409
            if self._otp_session_id:
                self._close_otp_session(base)

    @staticmethod
    def _configured(phone: str = "") -> bool:
        if (os.getenv("KS_SMS_CODE_URL") or "").strip():
            return True
        if (os.getenv("KS_OTP_CHANNEL_ID") or "").strip():
            return True
        # 没有显式通道时，至少要能确定手机号去自动查找通道
        return bool(phone or (os.getenv("KS_OTP_PHONE") or "").strip())

    def _fetch_once(self, phone: str) -> str | None:
        url = (os.getenv("KS_SMS_CODE_URL") or "").strip()
        if url:
            return self._fetch_http(url, phone)
        return self._fetch_platform_otp()

    @staticmethod
    def _fetch_http(url: str, phone: str) -> str | None:
        method = (os.getenv("KS_SMS_CODE_METHOD") or "GET").upper()
        headers = {}
        token = (os.getenv("KS_SMS_CODE_TOKEN") or "").strip()
        if token:
            headers["Authorization"] = token
        if method == "POST":
            response = requests.post(
                url, json={"phone": phone}, headers=headers, timeout=15
            )
        else:
            response = requests.get(
                url, params={"phone": phone}, headers=headers, timeout=15
            )
        if response.status_code == 404:
            # 接口用 404/204 表示“还没收到短信”，继续轮询
            return None
        if response.status_code >= 400:
            return None
        try:
            payload = response.json()
        except ValueError:
            payload = response.text
        try:
            return extract_sms_code(payload)
        except LoginError:
            return None

    def _fetch_platform_otp(self) -> str | None:
        """平台 OTP：先走会话，再兜底直接扫队列。

        会话取码有一个硬约束：只返回 ``created_at >= session.created_at`` 的消息。
        如果短信在会话创建之前就到了（例如上一轮会话残留、或点发送后重试），
        新会话永远看不到它，只能等超时。所以每次会话轮空后再扫一次队列消息。
        """
        base = _otp_base_url()
        if self._otp_channel is None:
            self._otp_channel = self._resolve_channel(base)
        channel, queue = self._otp_channel

        code = self._session_code(base, channel)
        if code:
            return code
        return self._scan_queue_code(base, channel, queue)

    def _resolve_channel(self, base: str) -> tuple[str, str]:
        explicit = (os.getenv("KS_OTP_CHANNEL_ID") or "").strip()
        if explicit:
            queue = self._queue_of_channel(base, explicit)
            return explicit, queue
        return _resolve_otp_channel(
            base, self._phone or os.getenv("KS_OTP_PHONE", ""), self.log
        )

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

    def _session_code(self, base: str, channel: str) -> str | None:
        if self._otp_session_id is None:
            session_response = requests.post(
                f"{base}/api/v1/otp/sessions",
                json={
                    "channelId": channel,
                    "executionId": os.getenv("RPA_EXECUTION_ID", "ks-login"),
                    "timeoutSeconds": 120,
                },
                timeout=15,
            )
            if session_response.status_code == 409:
                # 手机号被其它流程占用；等释放，期间靠队列兜底拿码
                self._last_status = "409 PHONE_BUSY"
                self._log_poll("会话被占用", "409")
                return None
            if session_response.status_code not in (200, 201):
                self._last_status = f"create HTTP {session_response.status_code}"
                self._log_poll("会话创建失败", str(session_response.status_code))
                return None
            session_id = str((session_response.json() or {}).get("sessionId", "")).strip()
            if not session_id:
                return None
            self._otp_session_id = session_id
        try:
            code_response = requests.get(
                f"{base}/api/v1/otp/sessions/{self._otp_session_id}/code", timeout=30
            )
        except Exception:
            return None
        if code_response.status_code == 200:
            code = extract_sms_code(code_response.json() or {})
            self._close_otp_session(base)
            return code
        if code_response.status_code == 408:
            self._log_poll("会话暂无短信", "408")
            return None
        if code_response.status_code >= 500:
            # 网关/后端抖动：会话仍然有效，别把它丢掉，下一轮继续用
            self._last_status = f"code HTTP {code_response.status_code}"
            self._log_poll("短信服务异常", str(code_response.status_code))
            return None
        # 410/404：会话已过期或被关闭，下次重建
        self._last_status = f"code HTTP {code_response.status_code}"
        self._log_poll("会话失效", str(code_response.status_code))
        self._otp_session_id = None
        return None

    def _scan_queue_code(self, base: str, channel: str, queue: str) -> str | None:
        """直接读队列消息：不受会话 created_at 约束，能捞到“早到”的短信。"""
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
        best: dict | None = None
        for item in items:
            if str(item.get("channelId")) != channel:
                continue
            if str(item.get("status")) != "AVAILABLE":
                continue
            if not _message_still_valid(item):
                continue
            if best is None or str(item.get("enqueuedAt") or "") > str(best.get("enqueuedAt") or ""):
                best = item
        if best is None:
            return None
        try:
            code = extract_sms_code(best.get("content") or "")
        except LoginError:
            return None
        message_id = str(best.get("messageId") or "")
        if message_id:
            try:
                requests.post(f"{base}/api/v1/otp/messages/{message_id}/consume", timeout=10)
            except Exception:
                pass
        _log(self.log, "从队列直接取到验证码", message_id)
        return code

    def _log_poll(self, stage: str, detail: str) -> None:
        # 只打前几次，避免 2 秒一条刷屏
        self._poll_count += 1
        if self._poll_count <= 3:
            _log(self.log, f"等待验证码·{stage}", detail)

    def _close_otp_session(self, base: str) -> None:
        session_id, self._otp_session_id = self._otp_session_id, None
        if not session_id:
            return
        try:
            requests.delete(f"{base}/api/v1/otp/sessions/{session_id}", timeout=10)
        except Exception:
            pass


PAGE_LOAD_TIMEOUT_SECONDS = float(os.getenv("KS_PAGE_LOAD_TIMEOUT", "60"))


def _otp_base_url() -> str:
    for name in ("KS_OTP_BASE_URL", "RPA_CENTER_URL", "RPA_PLATFORM_API"):
        value = (os.getenv(name) or "").strip()
        if value:
            return value.rstrip("/")
    return DEFAULT_OTP_BASE_URL


def _resolve_role() -> str:
    value = (os.getenv("KS_LOGIN_ROLE") or DEFAULT_LOGIN_ROLE).strip().lower()
    return value if value in ROLE_TEXTS else DEFAULT_LOGIN_ROLE


def _current_url(browser: Any) -> str:
    try:
        return str(browser.current_url or "")
    except WebDriverException:
        return ""


def _open_page(browser: Any, url: str, *, log: LogFn | None = None) -> None:
    """打开页面。

    快手登录页是 SPA，长连接/埋点经常让 load 事件迟迟不触发；默认 300 秒的
    page load 超时会把流程“卡死”。这里限制等待时间，超时就停止加载继续。
    """
    try:
        browser.set_page_load_timeout(PAGE_LOAD_TIMEOUT_SECONDS)
    except Exception:
        # 老版本 driver 或测试桩可能没有这个方法，不影响后续流程
        pass
    try:
        browser.get(url)
    except TimeoutException:
        _log(log, "页面加载超时", f"{int(PAGE_LOAD_TIMEOUT_SECONDS)}s 未完成，停止加载后继续")
        try:
            browser.execute_script("window.stop();")
        except WebDriverException:
            pass


def _wait_login_page(
    browser: Any, timeout: float, *, grace: float = 10, log: LogFn | None = None
) -> bool:
    """等待登录页出现。

    返回 ``True`` 表示停在登录页；``False`` 表示没有登录页（会话已有效）。
    超过 ``grace`` 秒仍无登录组件、且当前就在快手业务域（非登录域）时，
    才按“已登录”处理，避免把加载慢误判成登录成功。
    """
    deadline = time.monotonic() + timeout
    grace_deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        if _login_surface_present(browser):
            return True
        if is_logged_in(browser):
            return False
        if time.monotonic() >= grace_deadline:
            url = _current_url(browser)
            if "kwaixiaodian.com" in url and LOGIN_HOST not in url:
                _log(log, "页面无登录组件", f"按已登录处理：{url}")
                return False
        time.sleep(0.5)
    url = _current_url(browser)
    snippet = ""
    try:
        snippet = str(
            browser.execute_script(
                "return (document.body && document.body.innerText || '').slice(0, 120)"
            )
            or ""
        ).replace("\n", " ")
    except WebDriverException:
        pass
    raise LoginError(
        "LOGIN_PAGE_TIMEOUT",
        f"未打开快手登录页（地址：{url}；页面文字：{snippet!r}）",
    )


def _wait_manual_login(browser: Any, timeout: float, log: LogFn | None) -> None:
    """没有配置手机号时，退回人工登录窗口（保持旧行为）。"""
    _log(log, "未配置 KS_LOGIN_PHONE", "等待人工登录")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _raise_if_second_verification(browser)
        if is_logged_in(browser):
            _log(log, "检测到人工登录完成")
            return
        time.sleep(1)
    raise LoginError("LOGIN_TIMEOUT", "等待人工登录超时")


def _wait_login_success(browser: Any, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _raise_if_second_verification(browser)
        hint = _first_visible_text(browser, LOGIN_ERROR_HINTS)
        if hint:
            raise LoginError("LOGIN_FAILED", f"登录失败：{hint}")
        if not _login_surface_present(browser) and (
            _logged_in_marker(browser) or "kwaixiaodian.com" in (browser.current_url or "")
        ):
            return
        time.sleep(0.5)
    raise LoginError("LOGIN_TIMEOUT", "登录后未回到快手小店后台")


def ensure_logged_in(
    browser: Any,
    *,
    wait_seconds: float = 300,
    log: LogFn | None = None,
    phone: str | None = None,
    entry_url: str | None = None,
    code_provider: SmsCodeProvider | None = None,
    role: str | None = None,
) -> None:
    """打开登录入口并完成短信登录；已登录则直接返回。"""
    phone = (phone if phone is not None else os.getenv("KS_LOGIN_PHONE", "")).strip()
    entry_url = entry_url or LOGIN_ENTRY_URL

    _log(log, "打开登录入口", entry_url)
    _open_page(browser, entry_url, log=log)
    set_page_zoom(browser, 90, log=lambda message: _log(log, "页面缩放", message))

    if is_logged_in(browser):
        _log(log, "登录态有效，跳过登录")
        return

    if _wait_login_page(browser, wait_seconds, log=log) is False:
        _log(log, "登录态有效，跳过登录")
        return

    if not phone:
        _wait_manual_login(browser, wait_seconds, log)
        return

    role_key = role if role in ROLE_TEXTS else _resolve_role()
    role_text, login_text = ROLE_TEXTS[role_key]
    _log(log, "选择身份", role_text)
    _click_text(browser, role_text, timeout=15, required=False)

    _log(log, "切换登录方式", "短信登录")
    _click_text(browser, "短信登录", timeout=15)

    phone_input = _find_input(
        browser,
        (
            "//input[contains(@placeholder,'手机号')]",
            "//input[@type='tel']",
            "//input[contains(@placeholder,'手机')]",
        ),
    )
    if phone_input is None:
        raise LoginError("LOGIN_PHONE_INPUT_NOT_FOUND", "登录页未找到手机号输入框")
    _log(log, "填写手机号", f"{phone[:3]}****{phone[-4:]}")
    _type_into(browser, phone_input, phone)

    _log(log, "点击发送验证码")
    from rpa_sdk import profiles, OtpClient, RequestsTransport
    if profiles.managed():
        channel=os.getenv("KS_OTP_CHANNEL_ID", "").strip()
        if not channel:
            raise LoginError("LOGIN_OTP_CHANNEL_MISSING", "店铺登录配置缺少短信通道")
        def check_cancelled():
            _raise_if_second_verification(browser)
            return False
        def send_once():
            _click_send_code(browser)
            _raise_if_second_verification(browser)
        code=OtpClient(RequestsTransport(_otp_base_url(), timeout_seconds=15)).send_and_wait_code(
            channel=channel,send_code=send_once,timeout_seconds=120,cancelled=check_cancelled)
    else:
        _click_send_code(browser)
        # 发送后可能立刻弹二次验证（手机号验证/语音验证码）
        _raise_if_second_verification(browser)

        code = (code_provider or SmsCodeProvider(
            log=log,
            abort_check=lambda: _raise_if_second_verification(browser),
        )).fetch(phone)

    code_input = _find_input(
        browser,
        (
            "//input[contains(@placeholder,'验证码')]",
            "//input[@maxlength='6']",
            "//input[@maxlength='4']",
        ),
    )
    if code_input is None:
        raise LoginError("LOGIN_CODE_INPUT_NOT_FOUND", "登录页未找到验证码输入框")
    _log(log, "填写验证码")
    _type_into(browser, code_input, code)

    _log(log, "点击登录", login_text)
    _click_login_button(browser, primary=login_text)

    _raise_if_second_verification(browser)

    _wait_login_success(browser, wait_seconds)
    _log(log, "登录成功")

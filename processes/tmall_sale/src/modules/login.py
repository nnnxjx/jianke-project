"""Login to the merchant workbench and reuse its persistent Chromium session."""

import hashlib
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

import requests
from rpa_sdk import profiles
from rpa_sdk.shop import ShopAccountError, current_account
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    NoSuchFrameException,
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait


WORKBENCH_URL = "https://myseller.taobao.com/home.htm/QnworkbenchHome/"
LOGIN_HOSTS = {
    "havanalogin.taobao.com",
    "login.taobao.com",
    "loginmyseller.taobao.com",
    "login.tmall.com",
    "passport.taobao.com",
    "aq.taobao.com",
    "sec.taobao.com",
}
ACCOUNT = ".//input[@id='fm-login-id' or @autocomplete='username' or @placeholder='账号名/邮箱/手机号']"
PASSWORD = ".//input[@type='password' and (@id='fm-login-password' or @placeholder='请输入登录密码' or @autocomplete='current-password')]"
PASSWORD_TAB = "//*[self::a or self::button or self::div or self::span or @role='tab'][normalize-space(.)='密码登录' and not(.//*[normalize-space(.)='密码登录'])]"
SMS_TAB = PASSWORD_TAB.replace("密码登录", "短信登录")
PHONE = ".//input[@type='tel' or contains(@placeholder,'手机号')]"
CODE = (
    ".//input[@id='fm-smscode' or @autocomplete='one-time-code' or contains(@placeholder,'验证码') "
    "or contains(@placeholder,'校验码')][not(contains(@placeholder,'图片') or "
    "contains(@placeholder,'图形') or contains(@placeholder,'语音'))]"
)
SEND = ".//*[self::button or self::a or self::span or @role='button'][normalize-space(.)='获取验证码' or normalize-space(.)='发送验证码' or normalize-space(.)='获取短信验证码' or normalize-space(.)='发送短信验证码' or normalize-space(.)='获取校验码' or normalize-space(.)='获取短信校验码']"
SMS_SENT = (
    ".//*[text()[contains(.,'验证码已发送') or contains(.,'短信已发送') or "
    "contains(.,'已发送至') or contains(.,'已发送到') or "
    "contains(.,'秒后重发') or contains(.,'秒后重新发送')]]"
)
LOGIN_SUBMIT = ".//button[normalize-space(.)='登录' or normalize-space(.)='登 录'] | .//input[@type='submit' and @value='登录']"
VERIFY_SUBMIT = ".//button[normalize-space(.)='验证' or normalize-space(.)='确认' or normalize-space(.)='确定' or normalize-space(.)='提交' or normalize-space(.)='下一步' or normalize-space(.)='确认登录' or normalize-space(.)='登录']"
VERIFY_CUE = "//*[text()[contains(.,'短信验证') or contains(.,'短信校验') or contains(.,'手机验证') or contains(.,'手机号验证') or contains(.,'验证手机号') or contains(.,'身份验证') or contains(.,'安全验证')]]"
LOGIN_ERROR = "//*[text()[contains(.,'账号或密码错误') or contains(.,'账户或密码错误') or contains(.,'账号或密码不正确') or contains(.,'密码错误') or contains(.,'密码不正确') or contains(.,'账号不存在')]]"
OTP_TIMEOUT_SECONDS = 120
QUEUE_SCAN_INTERVAL_SECONDS = 4
OTP_BRANDS = ("千牛", "天猫", "淘宝")
VERIFICATION_CODE = re.compile(r"(?<![0-9])[0-9]{4,8}(?![0-9])")


class LoginError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class ManualLogin(Exception):
    """The operator must complete the remaining login steps in the browser."""


@dataclass(frozen=True)
class LoginSettings:
    shop_name: str = ""
    phone: str = ""
    channel_id: str = ""
    wait_seconds: int = 300
    account: str = ""
    password: str = field(default="", repr=False)

    @classmethod
    def from_runtime(cls, config):
        spec = profiles.managed()
        if spec is None:
            if os.getenv("RPA_EXECUTION_SOURCE") == "platform":
                raise LoginError("SHOP_CONTEXT_REQUIRED", "天猫平台任务须启用店铺固定并选择店铺")
            return cls.from_input(config)

        shop_name = spec.get("shopName")
        if spec.get("platform") != "tmall" or not isinstance(shop_name, str) or not shop_name.strip():
            raise LoginError("SHOP_LOGIN_CONTEXT_INVALID", "天猫任务缺少有效的店铺身份")
        try:
            account = current_account(required=False)
        except ShopAccountError as exc:
            raise LoginError(exc.code, "无法读取当前店铺的登录配置") from None

        login_config = {"shopName": shop_name, "waitLoginSeconds": config.get("waitLoginSeconds", 300)}
        if account is not None and account.login_method == "PASSWORD":
            login_config.update(
                loginAccount=account.login_account,
                loginPassword=account.password,
                loginPhone=account.login_phone,
                otpChannelId=account.otp_channel_id or "",
            )
        return cls.from_input(login_config, use_local_env=False)

    @classmethod
    def from_input(cls, config, *, use_local_env=True):
        password = config.get("loginPassword", "")
        account = config.get("loginAccount", "")
        phone = config.get("loginPhone") or (os.getenv("TMALL_LOGIN_PHONE", "") if use_local_env else "")
        shop = config.get("shopName", "")
        channel = config.get("otpChannelId") or (os.getenv("TMALL_OTP_CHANNEL_ID", "") if use_local_env else "")
        if not all(isinstance(value, str) for value in (phone, shop, channel, account, password)):
            raise LoginError("LOGIN_CONFIG_INVALID", "登录参数须为字符串")
        account = account.strip()
        if bool(account) != bool(password):
            raise LoginError("LOGIN_CONFIG_INVALID", "登录账号和密码须成对提供")
        phone = phone.strip()
        if phone and not re.fullmatch(r"(?:\+86)?1[3-9][0-9]{9}", phone):
            raise LoginError("LOGIN_CONFIG_INVALID", "登录手机号须为 11 位中国大陆手机号")
        phone = phone.removeprefix("+86")
        wait = config.get("waitLoginSeconds", 300)
        if type(wait) is not int or not 30 <= wait <= 3600:
            raise LoginError("LOGIN_CONFIG_INVALID", "waitLoginSeconds 须为 30 到 3600 的整数")
        return cls(
            shop_name=" ".join(shop.split()),
            phone=phone,
            channel_id=channel.strip(),
            wait_seconds=wait,
            account=account,
            password=password,
        )

    @property
    def profile_name(self):
        identity = self.account or self.phone
        if not (self.shop_name or identity):
            return None
        key = f"{self.shop_name}\0{identity}"
        return "tmall_sale_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


def _trusted_login(url):
    parsed = urlsplit(url)
    return parsed.scheme == "https" and (
        parsed.hostname in LOGIN_HOSTS
        or (parsed.hostname == "myseller.taobao.com" and "/login" in parsed.path.lower())
    )


def _visible(root, by, selector, *, enabled=False):
    for element in root.find_elements(by, selector):
        if element.is_displayed() and (
            not enabled or (element.is_enabled() and element.get_attribute("aria-disabled") != "true")
        ):
            return element
    return None


def _login_document(browser):
    url = urlsplit(browser.current_url)
    return _trusted_login(browser.current_url) or (
        url.scheme == "https" and url.hostname == "myseller.taobao.com"
        and _visible(browser, By.XPATH, PASSWORD_TAB)
    )


def _workbench_ready(browser):
    url = urlsplit(browser.current_url)
    return (
        url.scheme == "https"
        and url.hostname == "myseller.taobao.com"
        and url.path.lower().startswith("/home.htm")
        and not _login_document(browser)
        and not _login_frames(browser)
        and _visible(browser, By.ID, "icestark-container")
    )


def _login_frames(browser):
    url = browser.current_url
    if urlsplit(url).hostname != "myseller.taobao.com" and not _trusted_login(url):
        return []
    return [
        frame for frame in browser.find_elements(By.TAG_NAME, "iframe")
        if frame.is_displayed() and _trusted_login(frame.get_attribute("src") or "")
    ]


def _entry_state(browser):
    if _workbench_ready(browser):
        return "workbench"
    if _login_document(browser) or _login_frames(browser):
        return "login"
    return False


def _in_login_page(browser, find):
    """Search production login controls in the top document or a trusted iframe."""
    browser.switch_to.default_content()
    if _login_document(browser):
        found = find(browser)
        if found:
            return found
    for frame in _login_frames(browser):
        try:
            browser.switch_to.frame(frame)
            if _trusted_login(browser.execute_script("return window.location.href")):
                found = find(browser)
                if found:
                    return found
        except (NoSuchFrameException, StaleElementReferenceException):
            pass
        browser.switch_to.default_content()
    return False


def _require_no_challenge(browser):
    if _visible(
        browser, By.CSS_SELECTOR,
        "#baxia-dialog-content, .nc-container, iframe[src*='captcha'], input[placeholder*='语音验证码']",
    ):
        raise ManualLogin("请在浏览器完成安全验证并登录")
    return True


def _container(browser, element):
    try:
        return element.find_element(By.XPATH, "./ancestor::*[self::form or @role='dialog'][1]")
    except NoSuchElementException:
        return browser


def _password_controls(browser):
    _require_no_challenge(browser)
    password = _visible(browser, By.XPATH, PASSWORD, enabled=True)
    if password:
        form = _container(browser, password)
        account = _visible(form, By.XPATH, ACCOUNT, enabled=True)
        if account:
            return form, account, password
    else:
        tab = _visible(browser, By.XPATH, PASSWORD_TAB, enabled=True)
        if tab:
            tab.click()
    return False


def _verification_scope(browser):
    _require_no_challenge(browser)
    cue = _visible(browser, By.XPATH, VERIFY_CUE)
    if not cue:
        return False
    scope = _container(browser, cue)
    if scope is browser and (
        _visible(browser, By.XPATH, PASSWORD) or _visible(browser, By.XPATH, SMS_TAB)
    ):
        return False
    return scope if _visible(scope, By.XPATH, CODE) else False


def _verification_control(browser, xpath):
    scope = _verification_scope(browser)
    return scope and _visible(scope, By.XPATH, xpath, enabled=True)


def _sms_request_state(browser):
    scope = _verification_scope(browser)
    if not scope:
        return False
    if _visible(scope, By.XPATH, SMS_SENT):
        return "sent"
    return "ready" if _visible(scope, By.XPATH, SEND, enabled=True) else False


def _after_password(browser):
    browser.switch_to.default_content()
    if _workbench_ready(browser):
        return "workbench"

    def check(page):
        _require_no_challenge(page)
        if _visible(page, By.XPATH, LOGIN_ERROR):
            raise LoginError("LOGIN_CREDENTIALS_REJECTED", "千牛未接受登录账号或密码")
        return "sms" if _verification_scope(page) else False

    return _in_login_page(browser, check)


def _otp_request(session, method, url, **kwargs):
    try:
        response = session.request(method, url, timeout=5, allow_redirects=False, **kwargs)
        payload = response.json() if response.status_code != 204 else {}
    except (requests.RequestException, ValueError):
        raise LoginError("LOGIN_OTP_UNAVAILABLE", "平台 OTP 服务请求失败") from None
    if not isinstance(payload, dict):
        raise LoginError("LOGIN_OTP_UNAVAILABLE", "平台 OTP 服务返回格式无效")
    return response.status_code, payload


def _otp_items(session, url, **kwargs):
    status, payload = _otp_request(session, "GET", url, **kwargs)
    items = payload.get("items")
    if status != 200 or not isinstance(items, list):
        raise LoginError("LOGIN_OTP_UNAVAILABLE", "无法读取平台 OTP 列表")
    return (item for item in items if isinstance(item, dict))


def _otp_channels(session, api):
    for queue in _otp_items(session, f"{api}/queues"):
        queue_id = queue.get("queueId")
        if not isinstance(queue_id, str) or not queue_id:
            continue
        for channel in _otp_items(session, f"{api}/queues/{quote(queue_id, safe='')}/channels"):
            if isinstance(channel.get("channelId"), str) and channel["channelId"]:
                yield queue_id, channel


def _china_phone(value):
    digits = re.sub(r"[^0-9]", "", str(value or "")).removeprefix("0086")
    return digits[2:] if len(digits) == 13 and digits.startswith("86") else digits


def _find_otp_channel(session, api, phone):
    phone = _china_phone(phone)
    if not phone:
        raise LoginError("LOGIN_OTP_CHANNEL_MISSING", "缺少短信通道和登录手机号")
    matches = []
    for queue_id, channel in _otp_channels(session, api):
        if _china_phone(channel.get("phoneNumber")) != phone:
            continue
        rules = f"{channel.get('keywordPatterns') or []} {channel.get('senderPattern') or ''}"
        if any(brand in rules for brand in OTP_BRANDS):
            matches.append((channel["channelId"], queue_id))
    if not matches:
        raise LoginError("LOGIN_OTP_CHANNEL_MISSING", "未找到与登录手机号匹配的千牛、天猫或淘宝短信通道")
    if len(matches) > 1:
        raise LoginError("LOGIN_OTP_CHANNEL_AMBIGUOUS", "匹配到多个短信通道，请指定短信通道 ID")
    return matches[0]


def _otp_timestamp(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)


def _otp_code(payload):
    codes = VERIFICATION_CODE.findall(str(payload.get("content") or payload.get("code") or ""))
    return codes[0] if len(codes) == 1 else None


def _scan_otp_queue(session, api, queue_id, channel_id, sent_after):
    url = f"{api}/queues/{quote(queue_id, safe='')}/messages"
    items = _otp_items(session, url, params={"page": 1, "pageSize": 50})
    now = datetime.now(timezone.utc)
    candidates = []
    for item in items:
        if item.get("channelId") != channel_id or item.get("status") != "AVAILABLE":
            continue
        enqueued = _otp_timestamp(item.get("enqueuedAt"))
        expires = _otp_timestamp(item.get("expiresAt"))
        if not enqueued or not sent_after <= enqueued <= now or not expires or expires <= now:
            continue
        message_id = item.get("messageId")
        code = _otp_code(item)
        if isinstance(message_id, str) and message_id and code:
            candidates.append((enqueued, message_id, code))
    for _, message_id, code in sorted(candidates, reverse=True):
        status, _ = _otp_request(session, "POST", f"{api}/messages/{quote(message_id, safe='')}/consume")
        if status == 200:
            return code
        if status not in {404, 409, 410}:
            raise LoginError("LOGIN_OTP_UNAVAILABLE", "无法消费平台 OTP 队列消息")
    return None


def _send_and_fetch_code(settings, send, check_challenge, *, sent_after=None):
    base = next(
        (os.environ[name].strip() for name in ("TMALL_OTP_BASE_URL", "RPA_CENTER_URL", "RPA_PLATFORM_API")
         if os.getenv(name, "").strip()),
        "",
    )
    parsed = urlsplit(base)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise LoginError("LOGIN_OTP_CONFIG_REQUIRED", "短信登录需要配置平台 OTP 地址")
    api = base.rstrip("/") + "/api/v1/otp"
    url = f"{api}/sessions"
    with requests.Session() as session:
        channel_id, queue_id = (settings.channel_id, None) if settings.channel_id else _find_otp_channel(
            session, api, settings.phone,
        )
        from rpa_sdk import OtpClient, RequestsTransport
        if profiles.managed():
            def check_cancelled():
                check_challenge()
                return False
            try:
                return OtpClient(RequestsTransport(base, timeout_seconds=15, session=session)).send_and_wait_code(
                    channel=channel_id, send_code=send if sent_after is None else lambda: None,
                    timeout_seconds=OTP_TIMEOUT_SECONDS, cancelled=check_cancelled)
            except ManualLogin:
                raise
            except Exception as error:
                raise LoginError("LOGIN_OTP_TIMEOUT" if "TIMEOUT" in str(error) else "LOGIN_OTP_UNAVAILABLE", "平台短信会话取码失败，请核对登录状态") from None
        status, payload = _otp_request(session, "POST", url, json={
            "channelId": channel_id,
            "executionId": os.getenv("RPA_EXECUTION_ID") or "tmall-sale",
            "timeoutSeconds": OTP_TIMEOUT_SECONDS,
        })
        if status == 409:
            raise LoginError("LOGIN_OTP_BUSY", "OTP 通道或手机号正在使用")
        session_id = payload.get("sessionId")
        if status not in {200, 201} or not session_id:
            raise LoginError("LOGIN_OTP_UNAVAILABLE", "无法创建平台 OTP 会话")
        session_url = f"{url}/{quote(str(session_id), safe='')}"
        closed = False
        try:
            deadline = time.monotonic() + OTP_TIMEOUT_SECONDS
            next_scan = 0
            if sent_after is None:
                sent_after = datetime.now(timezone.utc)
                send()
            while time.monotonic() < deadline:
                check_challenge()
                try:
                    status, payload = _otp_request(session, "GET", session_url + "/code")
                except LoginError:
                    status, payload = 503, {}
                if status == 200:
                    closed = True
                    code = _otp_code(payload)
                    if not code:
                        raise LoginError("LOGIN_OTP_CODE_INVALID", "短信中未找到唯一的验证码")
                    return code
                if status == 410 and payload.get("code") == "OTP_SESSION_EXPIRED":
                    closed = True
                    break
                if status != 408 and status < 500:
                    raise LoginError("LOGIN_OTP_UNAVAILABLE", "读取平台 OTP 会话失败")
                if time.monotonic() >= next_scan and time.monotonic() < deadline:
                    next_scan = time.monotonic() + QUEUE_SCAN_INTERVAL_SECONDS
                    try:
                        if queue_id is None:
                            queue_id = next(
                                (key for key, channel in _otp_channels(session, api) if channel["channelId"] == channel_id),
                                "",
                            )
                        if queue_id:
                            code = _scan_otp_queue(session, api, queue_id, channel_id, sent_after)
                            if code:
                                return code
                    except LoginError:
                        # The next poll can still obtain the code through the session.
                        pass
                time.sleep(min(1, max(0, deadline - time.monotonic())))
            raise LoginError("LOGIN_OTP_TIMEOUT", "等待天猫短信验证码超时")
        finally:
            if not closed:
                try:
                    _otp_request(session, "DELETE", session_url)
                except LoginError:
                    pass  # The platform also releases the session when it expires.


def _complete_sms_verification(browser, settings, wait, trace, password_submitted_at):
    scope = wait.until(lambda _: _in_login_page(browser, _verification_scope))
    phone = _visible(scope, By.XPATH, PHONE, enabled=True)
    if phone and not phone.get_dom_attribute("readonly") and not phone.get_attribute("value"):
        if not settings.phone:
            raise ManualLogin("验证页要求填写手机号，请在浏览器完成短信验证")
        phone.send_keys(settings.phone)
    request_state = wait.until(lambda _: _in_login_page(browser, _sms_request_state))

    def send():
        button = _in_login_page(browser, lambda page: _verification_control(page, SEND))
        if not button:
            raise ManualLogin("短信验证发送按钮不可用，请在浏览器完成验证")
        button.click()

    def check_challenge():
        if not _in_login_page(browser, _verification_scope):
            raise ManualLogin("短信验证页面已切换，请在浏览器核对登录状态")

    trace("密码已提交，千牛要求短信验证")
    try:
        code = _send_and_fetch_code(
            settings, send, check_challenge,
            sent_after=password_submitted_at if request_state == "sent" else None,
        )
    except LoginError as exc:
        if exc.code in {"LOGIN_OTP_CONFIG_REQUIRED", "LOGIN_OTP_CHANNEL_MISSING", "LOGIN_OTP_CHANNEL_AMBIGUOUS"}:
            raise ManualLogin(f"{exc}，请在浏览器完成短信验证") from None
        raise
    field = wait.until(lambda _: _in_login_page(browser, lambda page: _verification_control(page, CODE)))
    field.clear()
    field.send_keys(code)
    submit = wait.until(lambda _: _in_login_page(browser, lambda page: _verification_control(page, VERIFY_SUBMIT)))
    submit.click()
    trace("已提交短信验证，等待进入工作台")


def _automatic_login(browser, settings, wait, trace):
    controls = WebDriverWait(browser, 15, ignored_exceptions=(StaleElementReferenceException,))
    try:
        try:
            form, account, password = controls.until(lambda _: _in_login_page(browser, _password_controls))
            account.clear()
            account.send_keys(settings.account)
            password.clear()
            password.send_keys(settings.password)
            submit = controls.until(lambda _: _visible(form, By.XPATH, LOGIN_SUBMIT, enabled=True))
            password_submitted_at = datetime.now(timezone.utc)
            submit.click()
        except TimeoutException:
            raise ManualLogin("密码登录表单不可用，请在浏览器完成登录") from None
        trace("已提交千牛账号密码")
        if wait.until(_after_password) == "sms":
            try:
                _complete_sms_verification(browser, settings, controls, trace, password_submitted_at)
            except TimeoutException:
                raise ManualLogin("短信验证表单不可用，请在浏览器完成验证") from None
    except (ElementClickInterceptedException, ElementNotInteractableException):
        raise ManualLogin("请在浏览器完成千牛登录或安全验证") from None
    finally:
        browser.switch_to.default_content()


def ensure_logged_in(browser, settings, trace):
    browser.get(WORKBENCH_URL)
    wait = WebDriverWait(browser, settings.wait_seconds, ignored_exceptions=(StaleElementReferenceException,))
    try:
        if not settings.account:
            if not _workbench_ready(browser):
                trace("等待人工登录千牛")
                wait.until(_workbench_ready)
            return
        if wait.until(_entry_state) == "workbench":
            trace("复用千牛登录态")
            return
        try:
            _automatic_login(browser, settings, wait, trace)
        except ManualLogin as exc:
            trace(str(exc))
        wait.until(_workbench_ready)
    except TimeoutException:
        raise LoginError("LOGIN_TIMEOUT", "等待千牛工作台登录超时") from None

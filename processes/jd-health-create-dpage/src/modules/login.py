# -*- coding: utf-8 -*-
"""京东商家后台店铺会话、密码登录与按需短信验证。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
import re
import time
from typing import Any, Callable
from urllib.parse import urlsplit

from .accounts import ShopProfile
from .otp import OtpError, SmsCodeProvider, normalize_phone
from .selectors import HOME_URL, SHOP_NAME_LOC

LOGIN_URL = "https://passport.shop.jd.com/login/index.action/jdm"
PAGE_LOAD_TIMEOUT = float(os.getenv("JD_PAGE_LOAD_TIMEOUT", "60"))
CAPTCHA_WAIT_SECONDS = float(os.getenv("JD_LOGIN_CAPTCHA_WAIT", "120"))

STATE_VALID_SAME = "VALID_SAME"
STATE_VALID_OTHER = "VALID_OTHER"
STATE_EXPIRED = "EXPIRED_RELOGIN"
STATE_BROKEN = "BROKEN_RECOVERED"

# 登录页判定：域名或表单元素
LOGIN_HOSTS = ("passport.shop.jd.com", "passport.jd.com", "login.jd.com")
SHOP_HOST = "shop.jd.com"
LOGIN_FORM_LOCATORS = (
    'css:input[placeholder*="手机号"]',
    "css:#loginname",
    "css:input[name=loginname]",
)
ACCOUNT_LOCATORS = (
    "css:#loginname", "css:input[name=loginname]", "css:input[autocomplete=username]",
    'css:input[placeholder*="账号"]', 'css:input[placeholder*="账户"]',
    'css:input[placeholder*="用户名"]', 'css:input[placeholder*="手机号"]',
)
PASSWORD_LOCATORS = ("css:input[type=password]",)
PHONE_LOCATORS = ('css:input[placeholder*="手机号"]', 'css:input[name="mobile"]')
SMS_CODE_LOCATORS = (
    'css:input[name="smsCode"]', 'css:input[placeholder="请输入验证码"]',
    'css:input[placeholder*="短信验证码"]',
)
SEND_LOCATORS = ("text=获取验证码", "text=发送验证码")
SMS_CHALLENGE_MARKERS = (
    "text=短信验证", "text=手机短信验证", "text:请完成短信验证", "text:请进行短信验证",
    "text:请先完成短信验证", "text:请使用短信登录", "text:请使用短信验证码登录",
    "text:请切换至短信登录", "text:请通过短信验证",
)
REJECTED_LOCATORS = tuple(f"text:{message}" for message in (
    "账号或密码错误", "账户或密码错误", "账号密码错误", "账号或密码不正确",
    "用户名或密码错误", "密码错误", "密码不正确", "请输入正确的密码", "登录失败次数过多",
))
PASSWORD_SUBMIT = ("xpath://button[normalize-space(.)='登录' or normalize-space(.)='立即登录' or normalize-space(.)='登 录']",)
SMS_SUBMIT = (
    "xpath://button[normalize-space(.)='确认' or normalize-space(.)='继续登录' "
    "or normalize-space(.)='验证并登录' or normalize-space(.)='立即登录' "
    "or normalize-space(.)='登录' or normalize-space(.)='登 录']",
)
# 京东要求的安全校验由操作员在浏览器完成。
CAPTCHA_LOCATORS = (
    "css:#JDJRV-wrap",
    "css:#passwordLoginSlideValidate",
    'css:[class*="JDJRV"]',
    'css:[class*="slide-verify"]',
    "css:.verify-wrap",
)

LogFn = Callable[..., None]


class LoginError(RuntimeError):
    """登录/会话失败：带稳定错误码。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class LoginCredentials:
    account: str = field(default="", repr=False)
    password: str = field(default="", repr=False)

    @classmethod
    def from_input(cls, inputs: dict) -> LoginCredentials:
        account = inputs.get("loginAccount", "")
        password = inputs.get("loginPassword", "")
        if account == "" and password == "":
            account = os.getenv("JD_LOGIN_ACCOUNT", "")
            password = os.getenv("JD_LOGIN_PASSWORD", "")
        if not isinstance(account, str) or not isinstance(password, str):
            raise LoginError("LOGIN_CREDENTIALS_INVALID", "账号和密码须为文本")
        account = account.strip()
        if bool(account) != bool(password):
            raise LoginError("LOGIN_CREDENTIALS_INVALID", "账号和密码须成对填写")
        return cls(account, password)


def _log(log: LogFn | None, stage: str, detail: str = "") -> None:
    if log is None:
        return
    try:
        log(stage, detail)
    except TypeError:
        log(stage)


# --------------------------------------------------------------------- 页面判定
def _url(page: Any) -> str:
    try:
        return str(getattr(page, "url", "") or "")
    except Exception:
        return ""


def _ele(page: Any, locator: str, timeout: float = 1):
    try:
        element = page.ele(locator, timeout=timeout)
    except Exception:
        return None
    if not element or not getattr(getattr(element, "states", None), "is_displayed", True):
        return None
    return element


def _first(page: Any, locators: tuple[str, ...], timeout: float = 0):
    return next((element for loc in locators if (element := _ele(page, loc, timeout))), None)


def _host(page: Any) -> str:
    try:
        address = urlsplit(_url(page))
        if address.scheme == "https" and not address.username and not address.password and address.port in (None, 443):
            return address.hostname or ""
    except ValueError:
        pass
    return ""


def _require_host(page: Any, hosts: tuple[str, ...]) -> None:
    if _host(page) not in hosts:
        raise LoginError("LOGIN_UNTRUSTED_PAGE", "京东登录跳转到了未识别的地址，已停止输入")


def login_surface_present(page: Any) -> bool:
    """当前页面是不是京东登录页（域名或登录表单）。"""
    return _host(page) in LOGIN_HOSTS or (
        _host(page) == SHOP_HOST and bool(_first(page, LOGIN_FORM_LOCATORS))
    )


def captcha_present(page: Any) -> bool:
    return bool(_first(page, CAPTCHA_LOCATORS))


def read_shop_name(page: Any, timeout: float = 1) -> str:
    element = _ele(page, SHOP_NAME_LOC, timeout)
    if not element:
        return ""
    try:
        return (element.text or "").strip()
    except Exception:
        return ""


# --------------------------------------------------------------------- 状态判定
def detect_shop_state(
    page: Any,
    target: str,
    *,
    read_shop: Callable[[], str] | None = None,
    timeout: float = 25,
) -> str:
    """打开商家首页并判定缓存状态。

    顺序：先判登录页（避免读到上一次残留的 DOM），再判店名。
    """
    read_shop = read_shop or (lambda: read_shop_name(page))
    try:
        page.get(HOME_URL)
    except Exception as exc:
        raise LoginError("LOGIN_PAGE_UNREACHABLE", f"打开京东商家后台失败：{exc}") from exc
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if login_surface_present(page):
            return STATE_EXPIRED
        name = read_shop()
        if name and _host(page) == SHOP_HOST:
            if not target or name == target:
                return STATE_VALID_SAME
            return STATE_VALID_OTHER
        time.sleep(0.5)
    return STATE_BROKEN


# --------------------------------------------------------------------- 登录动作
def _clear_cookies(page: Any) -> None:
    for action in (
        lambda: page.run_cdp("Network.clearBrowserCookies"),
        lambda: page.set.cookies.clear(),
    ):
        try:
            action()
            return
        except Exception:
            continue


def _wait_captcha_gone(page: Any, seconds: float, log: LogFn | None) -> None:
    if not captcha_present(page):
        return
    _log(log, "登录触发滑块/人机校验", f"请在 {int(seconds)} 秒内手动完成")
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not captcha_present(page):
            _log(log, "人机校验已通过")
            return
        time.sleep(1)
    raise LoginError(
        "LOGIN_CAPTCHA_REQUIRED",
        f"京东登录触发滑块或人机校验，{int(seconds)} 秒内未完成，需人工处理",
    )


def _click(page: Any, locators: tuple[str, ...], *, what: str, timeout: float = 10, required: bool = True):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for locator in locators:
            element = _ele(page, locator, 0.5)
            if element is None:
                continue
            try:
                if element.click() is not False:
                    return True
            except Exception:
                continue
        time.sleep(0.5)
    if required:
        raise LoginError(
            "LOGIN_ELEMENT_NOT_FOUND", f"登录页未找到可点击元素：{what}（已尝试 {list(locators)}）"
        )
    return False


def _input(page: Any, locators: tuple[str, ...], value: str, *, what: str, timeout: float = 10) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for locator in locators:
            element = _ele(page, locator, 0.5)
            if element is None:
                continue
            try:
                element.input(value, clear=True)
                return
            except Exception:
                try:
                    element.clear()
                    element.input(value)
                    return
                except Exception:
                    continue
        time.sleep(0.5)
    raise LoginError(
        "LOGIN_ELEMENT_NOT_FOUND", f"登录页未找到输入框：{what}（已尝试 {list(locators)}）"
    )


def _open_login(page: Any, *, force: bool = False) -> None:
    if force or _host(page) not in LOGIN_HOSTS:
        try:
            page.get(LOGIN_URL)
        except Exception:
            raise LoginError("LOGIN_PAGE_UNREACHABLE", "打开京东登录页失败") from None
    _require_host(page, LOGIN_HOSTS)


def _signed_in_shop(page: Any) -> str:
    if _host(page) == SHOP_HOST and not login_surface_present(page):
        return read_shop_name(page, 0)
    return ""


def _wait_for_shop(page: Any, deadline: float, log: LogFn | None) -> str:
    while time.monotonic() < deadline:
        if name := _signed_in_shop(page):
            return name
        _require_host(page, (*LOGIN_HOSTS, SHOP_HOST))
        _wait_captcha_gone(page, min(CAPTCHA_WAIT_SECONDS, max(0, deadline - time.monotonic())), log)
        time.sleep(0.5)
    raise LoginError("LOGIN_TIMEOUT", "等待京东登录完成超时")


def _find_sms_form(page: Any) -> bool:
    return bool(_first(page, SMS_CODE_LOCATORS))


def _sms_required(page: Any) -> bool:
    if _first(page, SMS_CHALLENGE_MARKERS):
        return True
    return (
        not _first(page, PASSWORD_LOCATORS)
        and _find_sms_form(page)
        and bool(_first(page, PHONE_LOCATORS) or _first(page, SEND_LOCATORS))
    )


def login_by_sms(
    page: Any,
    phone: str,
    *,
    submitted_at: datetime,
    deadline: float,
    provider: SmsCodeProvider | None = None,
    log: LogFn | None = None,
) -> str:
    """完成密码提交后出现的短信验证，保留当前页面状态。"""
    if not phone:
        raise LoginError("LOGIN_PHONE_REQUIRED", "京东要求短信验证，任务未配置收信手机号")
    trusted = (*LOGIN_HOSTS, SHOP_HOST)
    _require_host(page, trusted)
    if not _find_sms_form(page):
        _click(page, ("text=短信登录",), what="短信登录", timeout=5, required=False)
    if not _first(page, SMS_CODE_LOCATORS, 2):
        raise LoginError("LOGIN_SMS_FORM_UNAVAILABLE", "京东要求短信验证，但未找到验证码输入框")
    _require_host(page, trusted)
    if field := _first(page, PHONE_LOCATORS):
        displayed = str(field.attr("value") or "").strip()
        masked = re.search(r"(1[3-9]\d)[*＊•·Xx]{2,}(\d{4})$", displayed.replace(" ", ""))
        expected = normalize_phone(phone)
        if masked:
            if expected[-11:-8] != masked.group(1) or not expected.endswith(masked.group(2)):
                raise LoginError("LOGIN_PHONE_MISMATCH", "京东验证页显示的手机号与任务手机号不一致")
        elif displayed and normalize_phone(displayed) != expected:
            raise LoginError("LOGIN_PHONE_MISMATCH", "京东验证页显示的手机号与任务手机号不一致")
        elif not displayed:
            local_number = expected[3:] if len(expected) == 14 and expected.startswith("+86") else phone
            _input(page, PHONE_LOCATORS, local_number, what="手机号")

    def check_page():
        _require_host(page, trusted)
        _wait_captcha_gone(page, min(CAPTCHA_WAIT_SECONDS, max(0, deadline - time.monotonic())), log)

    def send():
        check_page()
        if button := _first(page, SEND_LOCATORS):
            if getattr(getattr(button, "states", None), "is_enabled", True) and button.attr("aria-disabled") != "true":
                _click(page, SEND_LOCATORS, what="获取验证码")
                _log(log, "点击获取验证码")
        check_page()

    provider = provider or SmsCodeProvider(
        log=log, abort_check=check_page,
        timeout=min(float(os.getenv("JD_SMS_CODE_TIMEOUT", "120")), max(0, deadline - time.monotonic())),
    )
    try:
        code = provider.fetch(phone, send=send, since=submitted_at)
    except OtpError as exc:
        raise LoginError(exc.code, exc.message) from exc
    check_page()
    _log(log, "填写短信验证码")
    _input(page, SMS_CODE_LOCATORS, code, what="验证码")
    _require_host(page, trusted)
    _click(page, SMS_SUBMIT, what="提交短信验证码")
    return _wait_for_shop(page, deadline, log)


def login_with_password(
    page: Any, credentials: LoginCredentials, phone: str, *,
    deadline: float, provider: SmsCodeProvider | None = None, log: LogFn | None = None,
) -> str:
    """提交一次密码，按京东返回的状态决定是否需要短信续验。"""
    _require_host(page, LOGIN_HOSTS)
    if not _first(page, PASSWORD_LOCATORS):
        _click(page, ("text=密码登录", "text=账号密码登录", "text=账号登录"), what="密码登录")
    if not _first(page, PASSWORD_LOCATORS, 5):
        raise LoginError("LOGIN_ELEMENT_NOT_FOUND", "京东密码登录表单未出现")
    _require_host(page, LOGIN_HOSTS)
    _input(page, ACCOUNT_LOCATORS, credentials.account, what="账号")
    _require_host(page, LOGIN_HOSTS)
    _input(page, PASSWORD_LOCATORS, credentials.password, what="密码")
    _require_host(page, LOGIN_HOSTS)
    submitted_at = datetime.now(timezone.utc)
    _click(page, PASSWORD_SUBMIT, what="提交账号密码")
    _log(log, "已提交京东账号密码")
    while time.monotonic() < deadline:
        if name := _signed_in_shop(page):
            return name
        _require_host(page, (*LOGIN_HOSTS, SHOP_HOST))
        if _first(page, REJECTED_LOCATORS):
            raise LoginError("LOGIN_PASSWORD_REJECTED", "京东拒绝了账号密码登录")
        if captcha_present(page):
            _wait_captcha_gone(page, min(CAPTCHA_WAIT_SECONDS, max(0, deadline - time.monotonic())), log)
            continue
        if _sms_required(page):
            _log(log, "京东要求短信验证")
            return login_by_sms(page, phone, submitted_at=submitted_at, deadline=deadline, provider=provider, log=log)
        time.sleep(0.5)
    raise LoginError("LOGIN_TIMEOUT", "提交密码后等待京东登录超时")


# --------------------------------------------------------------------- 会话编排
def ensure_shop_session(
    page: Any,
    profile: ShopProfile,
    *,
    credentials: LoginCredentials = LoginCredentials(),
    log: LogFn | None = None,
    wait_seconds: float = 600,
    detect_timeout: float = 25,
    provider: SmsCodeProvider | None = None,
    read_shop: Callable[[], str] | None = None,
) -> tuple[str, str]:
    """保证当前浏览器停在目标店铺，返回 (缓存状态, 店铺名)。

    - 缓存命中：不登录；
    - 需要登录：先使用账号密码，按京东提示续验，登录后复核店名；
    - 店名与目标不符：SHOP_MISMATCH 直接失败，绝不带着错店继续建品。
    """
    target = (profile.shop_name or "").strip()
    state = detect_shop_state(page, target, read_shop=read_shop, timeout=detect_timeout)
    _log(log, "缓存状态", state)

    if state == STATE_VALID_SAME:
        confirmed = target or read_shop_name(page)
        _log(log, "缓存命中", f"店铺={confirmed}")
        return STATE_VALID_SAME, confirmed

    if state == STATE_VALID_OTHER:
        current = read_shop_name(page)
        raise LoginError(
            "SHOP_MISMATCH",
            f"当前登录店铺为「{current}」，与目标店铺「{target}」不一致，已终止执行",
        )

    if state == STATE_BROKEN:
        from rpa_sdk import profiles
        if profiles.managed():
            raise LoginError("SHOP_PROFILE_MAINTENANCE_REQUIRED", "共享登录目录异常，请排空后维护")
        _log(log, "缓存损坏", "清理 cookie 后重新登录")
        _clear_cookies(page)

    deadline = time.monotonic() + wait_seconds
    _open_login(page, force=state == STATE_BROKEN)
    if credentials.account:
        name = login_with_password(page, credentials, profile.phone, deadline=deadline, provider=provider, log=log)
    else:
        _log(log, "请在浏览器完成京东登录")
        name = _wait_for_shop(page, deadline, log)

    if not target:
        _log(log, "店铺校验跳过", f"未指定目标店铺，沿用当前店铺：{name}")
        return state, name
    if name != target:
        raise LoginError(
            "SHOP_MISMATCH",
            f"登录后店铺为「{name}」，与目标店铺「{target}」不一致，已终止执行",
        )
    _log(log, "店铺校验通过", name)
    return state, name

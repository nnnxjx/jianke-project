# -*- coding: utf-8 -*-
"""京东商家后台登录与店铺会话（对齐 kuaishou_sale/login.py + session.py）。

流程：

    ensure_shop_session()
      ├─ 打开 shop.jd.com/jdm/home/
      ├─ VALID_SAME   → 缓存命中，直接返回
      ├─ VALID_OTHER  → 登录态是别的店 → SHOP_MISMATCH 退出（不猜）
      ├─ EXPIRED      → 短信登录（验证码走平台 OTP）
      └─ BROKEN       → 清 cookie 后短信登录，仍失败 SHOP_CACHE_BROKEN

登录只用「短信登录」：京东密码登录必过滑块，硬解会把账号搞脏；短信验证码
可以由安卓短信接收器自动上报，和快手链路一致。
"""
from __future__ import annotations

import os
import time
from typing import Any, Callable

from .accounts import ShopProfile
from .otp import OtpError, SmsCodeProvider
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
LOGIN_FORM_LOCATORS = (
    'css:input[placeholder*="手机号"]',
    "css:#loginname",
    "css:input[name=loginname]",
)
# 二次验证/滑块容器（出现即视为需要人工或打码）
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
    return element if element else None


def login_surface_present(page: Any) -> bool:
    """当前页面是不是京东登录页（域名或登录表单）。"""
    if any(host in _url(page) for host in LOGIN_HOSTS):
        return True
    return any(_ele(page, locator, 0.3) for locator in LOGIN_FORM_LOCATORS)


def captcha_present(page: Any) -> bool:
    return any(_ele(page, locator, 0.3) for locator in CAPTCHA_LOCATORS)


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
        if name:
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
                element.click()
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


def login_by_sms(
    page: Any,
    phone: str,
    *,
    provider: SmsCodeProvider | None = None,
    log: LogFn | None = None,
    wait_seconds: float = 600,
    captcha_wait: float | None = None,
) -> str:
    """京东商家后台短信登录，返回登录后的店铺名。"""
    if not phone:
        raise LoginError("LOGIN_PHONE_REQUIRED", "缺少登录手机号，无法短信登录")
    captcha_wait = CAPTCHA_WAIT_SECONDS if captcha_wait is None else float(captcha_wait)
    _log(log, "打开京东登录页", LOGIN_URL)
    try:
        page.get(LOGIN_URL)
    except Exception as exc:
        raise LoginError("LOGIN_PAGE_UNREACHABLE", f"打开京东登录页失败：{exc}") from exc

    # 切到「短信登录」；已经是短信表单时这一步会落空，忽略即可
    if _ele(page, 'css:input[placeholder*="手机号"]', 1) is None:
        _click(page, ("text:短信登录", 'css:[class*="tab"]:not([class*="active"])'), what="短信登录", required=False)
        _click(page, ("text:短信登录",), what="短信登录", timeout=5, required=False)

    _input(page, ('css:input[placeholder*="手机号"]', 'css:input[name="mobile"]'), phone, what="手机号")
    _log(log, "填写登录手机号", _mask(phone))
    from rpa_sdk import profiles, OtpClient, RequestsTransport
    if profiles.managed():
        channel=os.getenv("JD_OTP_CHANNEL_ID", "").strip()
        if not channel:
            raise LoginError("LOGIN_OTP_CHANNEL_MISSING", "店铺登录配置缺少短信通道")
        from .otp import otp_base_url
        def send_once():
            _click(page, ("text:获取验证码", "text:发送验证码"), what="获取验证码")
            _wait_captcha_gone(page, captcha_wait, log)
        try:
            code=OtpClient(RequestsTransport(otp_base_url(), timeout_seconds=15)).send_and_wait_code(
                channel=channel,send_code=send_once,timeout_seconds=120)
        except Exception as error:
            raise LoginError("LOGIN_SMS_CODE_TIMEOUT" if "TIMEOUT" in str(error) else "LOGIN_OTP_UNAVAILABLE", "平台短信会话取码失败") from None
    else:
        _click(page, ("text:获取验证码", "text:发送验证码"), what="获取验证码")
        _log(log, "点击获取验证码")

        _wait_captcha_gone(page, captcha_wait, log)

        provider = provider or SmsCodeProvider(log=log)
        try:
            code = provider.fetch(phone)
        except OtpError as exc:
            raise LoginError(exc.code, exc.message) from exc
    _log(log, "填写短信验证码")
    _input(page, ('css:input[placeholder*="验证码"]', 'css:input[name="smsCode"]'), code, what="验证码")
    _click(page, ("text:立即登录", "text:登 录", "css:button[type=submit]"), what="立即登录")
    _log(log, "提交登录")

    # 等登录完成：离开 passport 域且读到店铺名
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if captcha_present(page):
            _wait_captcha_gone(page, captcha_wait, log)
        name = read_shop_name(page, 1)
        if name:
            _log(log, "登录成功", name)
            return name
        time.sleep(1)
    raise LoginError(
        "LOGIN_TIMEOUT",
        f"等待京东登录完成超时（{int(wait_seconds)}s），当前地址：{_url(page)[:120]}",
    )


def _mask(phone: str) -> str:
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if len(digits) < 7:
        return digits
    return f"{digits[:3]}****{digits[-4:]}"


# --------------------------------------------------------------------- 会话编排
def ensure_shop_session(
    page: Any,
    profile: ShopProfile,
    *,
    log: LogFn | None = None,
    wait_seconds: float = 600,
    detect_timeout: float = 25,
    provider: SmsCodeProvider | None = None,
    read_shop: Callable[[], str] | None = None,
) -> tuple[str, str]:
    """保证当前浏览器停在目标店铺，返回 (缓存状态, 店铺名)。

    - 缓存命中：不登录；
    - 需要登录：短信登录（验证码走平台 OTP），登录后复核店名；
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

    _log(log, "缓存失效，开始短信登录", f"店铺={target or '(未指定)'} 手机号={profile.phone_masked}")
    name = login_by_sms(
        page, profile.phone, provider=provider, log=log, wait_seconds=wait_seconds
    )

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

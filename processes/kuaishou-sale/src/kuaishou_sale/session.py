"""一次执行对应一个店铺会话：缓存判定 → 必要时登录 / 切店 → 校验店名。

状态含义：
- ``VALID_SAME``        缓存命中且就是目标店，直接跑；
- ``EXPIRED_RELOGIN``   缓存失效，已用短信验证码重新登录；
- ``SWITCHED``          已登录但是别的店，已切到目标店；
- ``BROKEN_RECOVERED``  缓存异常，清 cookie 后恢复。
"""

from __future__ import annotations

import time
from typing import Any, Callable

from selenium.common.exceptions import WebDriverException

from common.utils.driver import set_page_zoom

from .login import (
    HOME_URL,
    LoginError,
    _current_url,
    _login_surface_present,
    _open_page,
    ensure_logged_in,
)
from .shop_switch import (
    ShopSwitchError,
    select_shop_from_dialog,
    shop_selection_present,
    switch_shop,
)
from .shops import ShopConfigError, ShopProfile

STATE_VALID_SAME = "VALID_SAME"
STATE_EXPIRED = "EXPIRED_RELOGIN"
STATE_SWITCHED = "SWITCHED"
STATE_BROKEN = "BROKEN_RECOVERED"
STATE_BROKEN_UNRECOVERABLE = "BROKEN_UNRECOVERABLE"

LogFn = Callable[..., None]


def _log(log: LogFn | None, stage: str, detail: str = "") -> None:
    if log is None:
        return
    try:
        log(stage, detail) if detail else log(stage)
    except TypeError:
        log(f"{stage}: {detail}" if detail else stage)


def detect_shop_state(
    browser: Any,
    shop_name: str,
    *,
    read_shop_name: Callable[[], str],
    timeout: float = 20,
) -> str:
    """判定缓存状态。先判登录页，再读店名——缓存过期时旧 DOM 可能残留。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _login_surface_present(browser):
            return "EXPIRED"
        name = read_shop_name()
        if name:
            # 单账号模式（没传 shopName）不比较店名，读到什么就是什么
            if not shop_name or name == shop_name:
                return STATE_VALID_SAME
            return "VALID_OTHER"
        time.sleep(1.0)
    if _current_url(browser).startswith("https://s.kwaixiaodian.com/zone/"):
        from rpa_sdk import profiles
        if profiles.managed():
            raise ShopSwitchError("SHOP_NAME_UNAVAILABLE", "未能确认快手工作台店铺，请检查首页加载情况和选店弹窗")
    return "BROKEN"


def ensure_shop_session(
    browser: Any,
    *,
    profile: ShopProfile,
    wait_seconds: float = 300,
    read_shop_name: Callable[[], str],
    log: LogFn | None = None,
    detect_timeout: float = 20,
) -> tuple[str, str]:
    """确保浏览器当前登录态停在目标店铺，返回 (缓存状态, 店铺名)。"""
    target = profile.shop_name
    _log(log, "打开商家首页", HOME_URL)
    _open_page(browser, HOME_URL, log=log)
    set_page_zoom(browser, 90, log=lambda message: _log(log, "页面缩放", message))

    state = detect_shop_state(
        browser, target, read_shop_name=read_shop_name, timeout=detect_timeout
    )
    _log(log, "缓存状态", state)

    if state == STATE_VALID_SAME:
        # 单账号模式没有目标店名，用页面上的实际店铺
        confirmed = target or read_shop_name()
        _log(log, "缓存命中", f"店铺={confirmed}")
        return STATE_VALID_SAME, confirmed

    if state == "BROKEN":
        from rpa_sdk import profiles
        if profiles.managed():
            raise ShopConfigError("SHOP_PROFILE_MAINTENANCE_REQUIRED", "共享登录目录异常，请排空后维护，禁止自动清理")
        _log(log, "缓存异常", "清除登录缓存后重试")
        try:
            browser.delete_all_cookies()
        except WebDriverException:
            pass
        _open_page(browser, HOME_URL, log=log)
        state = detect_shop_state(
            browser, target, read_shop_name=read_shop_name, timeout=detect_timeout
        )
        _log(log, "缓存状态", state)
        if state == STATE_VALID_SAME:
            return STATE_BROKEN, target or read_shop_name()
        if state != "EXPIRED":
            raise ShopConfigError(
                "SHOP_CACHE_BROKEN",
                "浏览器缓存异常且清理 cookie 后仍未恢复，请删除该店铺缓存目录后重试",
            )

    if state == "EXPIRED":
        _log(log, "触发员工短信验证码登录")
        ensure_logged_in(
            browser,
            wait_seconds=wait_seconds,
            log=log,
            phone=profile.phone,
            channel_id=profile.channel_id,
            manual_sms=profile.manual_sms,
        )
        # 保留登录回调页，刷新可能中断会话建立或丢失选店弹窗。
        return STATE_EXPIRED, _verify_shop(browser, target, read_shop_name, log, timeout=detect_timeout)

    # VALID_OTHER：已登录但不是目标店
    switch_shop(browser, target, read_shop_name=read_shop_name, log=log)
    return STATE_SWITCHED, _verify_shop(browser, target, read_shop_name, log)


def _verify_shop(
    browser: Any,
    target: str,
    read_shop_name: Callable[[], str],
    log: LogFn | None,
    *,
    timeout: float = 20,
) -> str:
    """只在取得实际店名后比较，允许登录回调和选店弹层异步加载。"""
    deadline = time.monotonic() + timeout
    selected = False
    while True:
        if _login_surface_present(browser):
            raise LoginError("LOGIN_REDIRECTED", "快手返回了登录页，请确认已完成短信登录及安全验证")
        if target and shop_selection_present(browser):
            if not selected:
                selected = select_shop_from_dialog(browser, target, timeout=120, log=log)
                if selected:
                    deadline = time.monotonic() + timeout
            name = ""
        else:
            name = read_shop_name()
            if name and not _login_surface_present(browser):
                break
        if time.monotonic() >= deadline:
            raise ShopSwitchError("SHOP_NAME_UNAVAILABLE", "未能确认快手当前店铺，请检查首页或选店弹窗，已停止上架")
        time.sleep(0.5)
    if not target:
        # 没传 shopName：单账号模式，采用页面上的店铺，不做一致性校验
        _log(log, "店铺校验跳过", f"未指定目标店铺，沿用当前店铺：{name or '未知'}")
        return name
    if name != target:
        raise ShopSwitchError(
            "SHOP_MISMATCH",
            f"当前登录店铺为「{name}」，与目标店铺「{target}」不一致，已终止执行",
        )
    _log(log, "店铺校验通过", name)
    return name

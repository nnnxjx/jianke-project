"""快手的店铺选择与切换。

对齐抖音的实现思路：
- 选店是「轮询 + 精确匹配 + 明确失败」，列表没渲染就继续等，名字都出来了
  还没命中就报错，绝不点第一项；
- 切换店前先比当前店名，相同就不动；
- 找不到切换入口时报错，不做静默放过（快手串店上架的代价太大）。

快手和抖音的差异：切换入口是 hover「员工昵称/ID」之后才出现的，所以这里
多一个 :func:`open_user_entry` 负责把入口「打开」。
"""

from __future__ import annotations

import time
from typing import Any, Callable

from selenium.common.exceptions import WebDriverException
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By

from .login import _click_text, _current_url, _find_text_elements

# 店铺选择弹层 / 切换入口的文案
SHOP_SELECTION_HINTS = ("请选择店铺", "选择店铺")
SHOP_SWITCHER_HINT = "切换店铺"

# 店铺卡片列表的候选选择器（不同版本类名不一样，按顺序尝试）
SHOP_ITEM_SELECTORS = (
    "[class*='roleList'] [class*='roleItem']",
    "[class*='shopList'] [class*='shopItem']",
    "[class*='shop-list'] [class*='shop-item']",
    "[class*='shopCard']",
    "[class*='shop-item']",
)
SHOP_ITEM_NAME_SELECTORS = (
    "[class*='introName']",
    "[class*='shopName']",
    "[class*='shop-name']",
    "[class*='name']",
)

# 右上角头像入口：弹层是 hover 才渲染的，先找出可悬停目标。
USER_ENTRY_JS = r"""
const out = [];
const vw = window.innerWidth || 1920;
const seen = new Set();
const selectors = 'img, header [class*="avatar"], header [class*="user"], ' +
  '[class*="header"] [class*="avatar"], img[class*="avatar"], img[class*="head"], ' +
  '[class*="avatar"], [class*="userInfo"], [class*="head-url"]';
for (const node of document.querySelectorAll(selectors)) {
  if (seen.has(node)) continue;
  seen.add(node);
  const rect = node.getBoundingClientRect();
  if (rect.width < 12 || rect.height < 12) continue;
  if (rect.top > 160) continue;
  if (rect.left < vw * 0.5) continue;
  out.push(node);
}
out.sort((a, b) => b.getBoundingClientRect().left - a.getBoundingClientRect().left);
return out.slice(0, 6);
"""

LogFn = Callable[..., None]


class ShopSwitchError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _log(log: LogFn | None, stage: str, detail: str = "") -> None:
    if log is None:
        return
    try:
        log(stage, detail) if detail else log(stage)
    except TypeError:
        log(f"{stage}: {detail}" if detail else stage)


def _item_name(node: Any) -> str:
    for selector in SHOP_ITEM_NAME_SELECTORS:
        try:
            children = node.find_elements(By.CSS_SELECTOR, selector)
        except WebDriverException:
            continue
        for child in children:
            try:
                text = (child.text or "").strip()
            except WebDriverException:
                continue
            if text:
                return text
    try:
        lines = [line.strip() for line in (node.text or "").splitlines() if line.strip()]
    except WebDriverException:
        return ""
    return lines[0] if lines else ""


def shop_items(browser: Any) -> list[tuple[str, Any]]:
    """返回当前可见的店铺卡片 [(店名, 元素)]。"""
    for selector in SHOP_ITEM_SELECTORS:
        try:
            nodes = browser.find_elements(By.CSS_SELECTOR, selector)
        except WebDriverException:
            continue
        items: list[tuple[str, Any]] = []
        for node in nodes:
            try:
                if not node.is_displayed():
                    continue
            except WebDriverException:
                continue
            name = _item_name(node)
            if name:
                items.append((name, node))
        if items:
            return items
    return []


def shop_selection_present(browser: Any) -> bool:
    """是否出现店铺选择界面（弹层或整页卡片列表）。"""
    return bool(_find_text_elements(browser, SHOP_SELECTION_HINTS[0])) or bool(
        _find_text_elements(browser, SHOP_SELECTION_HINTS[1])
    ) or bool(shop_items(browser))


def select_shop_from_dialog(
    browser: Any, target: str, *, timeout: float = 120, log: LogFn | None = None
) -> bool:
    """在店铺选择界面里按名字精确点选。

    返回 ``True`` 表示已选中；列表还没渲染时返回 ``False`` 让调用方继续轮询；
    名字都出来了但没有目标店则抛 ``SHOP_NOT_AVAILABLE``。
    """
    deadline = time.monotonic() + timeout
    saw_names = False
    while time.monotonic() < deadline:
        if not shop_selection_present(browser):
            return False
        items = shop_items(browser)
        if not items:
            time.sleep(0.5)
            continue
        saw_names = True
        for name, element in items:
            if name != target:
                continue
            _log(log, "选择店铺", target)
            try:
                element.click()
            except WebDriverException:
                browser.execute_script("arguments[0].click();", element)
            _wait_selection_closed(browser)
            return True
        time.sleep(0.5)
    if saw_names:
        raise ShopSwitchError(
            "SHOP_NOT_AVAILABLE", f"店铺选择列表里没有目标店铺：{target}"
        )
    raise ShopSwitchError("SHOP_LIST_NOT_RENDERED", "店铺选择列表未渲染完成")


def _wait_selection_closed(browser: Any, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not shop_selection_present(browser):
            return
        time.sleep(0.5)


def open_user_entry(
    browser: Any,
    *,
    is_open: Callable[[], bool] | None = None,
    timeout: float = 12,
    log: LogFn | None = None,
) -> bool:
    """悬停（必要时点击）右上角头像，让弹层渲染出来。"""
    nodes: list[Any] = []
    deadline = time.monotonic() + timeout
    while not nodes and time.monotonic() < deadline:
        try:
            nodes = [
                node
                for node in (browser.execute_script(USER_ENTRY_JS) or [])
                if node is not None
            ]
        except WebDriverException:
            nodes = []
        if not nodes:
            time.sleep(1.0)
    if not nodes:
        _log(log, "头像入口未找到", "等待渲染超时")
        return False
    for node in nodes[:5]:
        try:
            ActionChains(browser).move_to_element(node).perform()
        except WebDriverException:
            continue
        time.sleep(0.8)
        if is_open is None or is_open():
            return True
    for node in nodes[:2]:
        try:
            node.click()
        except WebDriverException:
            try:
                browser.execute_script("arguments[0].click();", node)
            except WebDriverException:
                continue
        time.sleep(1.0)
        if is_open is None or is_open():
            return True
    return False


def open_shop_switcher(browser: Any, *, log: LogFn | None = None, timeout: float = 15) -> None:
    """打开「切换店铺」入口：先直接找，找不到再悬停头像。"""
    if _click_text(browser, SHOP_SWITCHER_HINT, timeout=2, required=False):
        return
    open_user_entry(
        browser,
        is_open=lambda: bool(_find_text_elements(browser, SHOP_SWITCHER_HINT)),
        log=log,
    )
    if _click_text(browser, SHOP_SWITCHER_HINT, timeout=timeout, required=False):
        return
    raise ShopSwitchError(
        "SHOP_SWITCHER_NOT_FOUND",
        f"未找到「{SHOP_SWITCHER_HINT}」入口（当前地址：{_current_url(browser)}）",
    )


def switch_shop(
    browser: Any,
    target: str,
    *,
    read_shop_name: Callable[[], str],
    timeout: float = 30,
    log: LogFn | None = None,
) -> None:
    """把当前登录态切到目标店铺，并等页面店名真正变成目标店。"""
    current = read_shop_name()
    if current == target:
        _log(log, "店铺一致", target)
        return
    _log(log, "切换店铺", f"{current} → {target}")
    open_shop_switcher(browser, log=log)
    if shop_selection_present(browser):
        if not select_shop_from_dialog(browser, target, timeout=timeout, log=log):
            raise ShopSwitchError(
                "SHOP_SWITCH_FAILED", f"店铺选择界面未出现，无法切到：{target}"
            )
    else:
        # 部分版本是下拉菜单，直接在展开后的菜单里精确点店名
        if not _click_text(browser, target, timeout=timeout, exact=True, required=False):
            raise ShopSwitchError(
                "SHOP_NOT_AVAILABLE", f"切换菜单里没有目标店铺：{target}"
            )
    wait_shop_name(browser, target, read_shop_name=read_shop_name, timeout=timeout, log=log)


def wait_shop_name(
    browser: Any,
    target: str,
    *,
    read_shop_name: Callable[[], str],
    timeout: float = 30,
    log: LogFn | None = None,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if read_shop_name() == target:
            return
        time.sleep(1.0)
    raise ShopSwitchError("SHOP_SWITCH_FAILED", f"切换后店铺名仍未变成：{target}")

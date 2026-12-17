"""快手商家员工短信验证码登录，二次验证交由人工处理。"""

from __future__ import annotations

import os
import re
import time
from typing import Any, Callable
from urllib.parse import parse_qs, quote, urlsplit

from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

from common.utils.driver import set_page_zoom

HOME_URL = "https://s.kwaixiaodian.com/zone/home"
LOGIN_ENTRY_URL = os.getenv(
    "KS_LOGIN_ENTRY_URL",
    "https://login.kwaixiaodian.com/?biz=zone&redirect_url=" + quote(HOME_URL, safe=""),
)
LOGIN_HOST = "login.kwaixiaodian.com"
PAGE_LOAD_TIMEOUT_SECONDS = float(os.getenv("KS_PAGE_LOAD_TIMEOUT", "60"))
SECOND_VERIFICATION_HINTS = ("语音验证码", "手机号码验证", "获取语音验证码", "安全验证")
LOGIN_ERROR_HINTS = ("验证码错误", "验证码不正确", "验证码已失效", "验证码已过期", "手机号未注册")
PHONE_INPUTS = (
    "//input[contains(@placeholder,'验证码')]/ancestor::div[.//input[@placeholder='请输入手机号']][1]//input[@placeholder='请输入手机号']",
    "//form[.//input[contains(@placeholder,'验证码')]]//input[contains(@placeholder,'手机号')]",
)
CODE_INPUTS = ("//input[contains(@placeholder,'验证码')]",)
PASSWORD_INPUTS = ("//input[@id='password']", "//input[@type='password']")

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
        if time.monotonic() + 0.3 >= deadline:
            break
        time.sleep(0.3)
    if required:
        raise LoginError("LOGIN_ELEMENT_NOT_FOUND", f"登录页未找到可点击元素：{text}")
    return False


def _submit_sms(browser: Any) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        for button in browser.find_elements(By.XPATH, "//button | //*[@role='button']"):
            if not _is_displayed(button) or not button.is_enabled():
                continue
            if "".join(button.text.split()) in ("登录", "快手商家账号登录"):
                button.click()
                return
        time.sleep(0.3)
    raise LoginError("LOGIN_BUTTON_NOT_FOUND", "快手验证码登录页未找到登录按钮")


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
    if _find_input(browser, PASSWORD_INPUTS) or _find_text_elements(browser, "密码登录") or _find_text_elements(browser, "我是员工"):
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


def _sms_channel(transport, phone, channel_id):
    def items(path):
        status, payload = transport.get(path)
        if status != 200:
            raise LoginError("LOGIN_OTP_UNAVAILABLE", "读取短信通道失败")
        return payload["items"]

    matches = set()
    for queue in items("/api/v1/otp/queues"):
        if queue.get("status", "ACTIVE") != "ACTIVE":
            continue
        queue_id = quote(queue["queueId"], safe="")
        for channel in items(f"/api/v1/otp/queues/{queue_id}/channels"):
            if channel_id and channel["channelId"] != channel_id:
                continue
            number = re.sub(r"^\+?86", "", channel["phoneNumber"].strip())
            if number == phone and any("快手" in k for k in channel.get("keywordPatterns") or []):
                matches.add(channel["channelId"])
    if not matches:
        raise LoginError("LOGIN_OTP_CHANNEL_MISSING", "请核对快手短信通道、手机号及快手关键字")
    if len(matches) != 1:
        raise LoginError("LOGIN_OTP_CHANNEL_AMBIGUOUS", "同一号码存在多个快手短信通道，请指定接收设备对应的通道")
    return matches.pop()


def _employee_selected(browser):
    # 小店的身份标签常驻，切换身份后不能再按文字是否存在判断。
    if parse_qs(urlsplit(_current_url(browser)).query).get("biz") != ["zone"]:
        return True
    tabs = _find_text_elements(browser, "我是员工", exact=True)
    if not tabs:
        return False
    try:
        return browser.execute_script(
            "return arguments[0].parentElement.className.includes('activeRight')", tabs[0]
        )
    except WebDriverException:
        return False


def _check_login_page(browser):
    url = urlsplit(_current_url(browser))
    if url.scheme != "https" or url.hostname not in (LOGIN_HOST, "s.kwaixiaodian.com"):
        raise LoginError("LOGIN_PAGE_INVALID", "当前页面不是快手商家登录页")
    if not _employee_selected(browser):
        raise LoginError("LOGIN_PAGE_INVALID", "快手小店未选中员工身份")


def _request_code(browser, phone, channel_id, wait_seconds):
    from rpa_sdk import OtpClient, RequestsTransport, profiles
    from rpa_sdk.otp import OtpTimeout, OtpSessionExpired

    base = os.getenv("RPA_CENTER_URL", "").strip()
    if not profiles.managed() and not base:
        base = os.getenv("KS_OTP_BASE_URL", "").strip()
    if not base:
        raise LoginError("LOGIN_OTP_CONFIG_REQUIRED", "缺少短信服务地址")

    def check():
        _raise_if_second_verification(browser)
        return False

    def send_once():
        check()
        _check_login_page(browser)
        current = _find_input(browser, PHONE_INPUTS)
        if not current or current.get_attribute("value") != phone:
            raise LoginError("LOGIN_PHONE_CHANGED", "等待通道时登录手机号已变化，请重新核对")
        buttons = _find_text_elements(browser, "发送验证码", exact=True)
        if len(buttons) != 1:
            raise LoginError("LOGIN_ELEMENT_NOT_FOUND", "无法确定快手发送验证码按钮")
        # 发送操作不使用通用点击重试，避免页面响应超时后重复发送。
        buttons[0].click()
        check()

    try:
        transport = RequestsTransport(base.rstrip("/"), timeout_seconds=130)
        channel = _sms_channel(transport, phone, channel_id)
        return OtpClient(transport).send_and_wait_code(
            channel=channel, send_code=send_once, cancelled=check,
            timeout_seconds=min(120, int(wait_seconds)), acquire_timeout=min(180, wait_seconds))
    except LoginError:
        raise
    except (OtpTimeout, OtpSessionExpired):
        raise LoginError("LOGIN_OTP_TIMEOUT", "快手短信会话超时，请核对接收设备和通道") from None
    except Exception:
        raise LoginError("LOGIN_OTP_UNAVAILABLE", "快手短信服务不可用或未能提取验证码") from None


def _wait_manual_sms(browser, wait_seconds, log):
    """人工接管期间只观察跳转，不读取验证码或重复操作登录页。"""
    _log(log, "等待手动登录", f"请在快手页面点击「发送验证码」，输入手机收到的验证码并点击登录（等待 {int(wait_seconds)} 秒）")
    deadline = time.monotonic() + wait_seconds
    arrived = None
    while time.monotonic() < deadline:
        url = urlsplit(_current_url(browser))
        if (url.scheme == "https" and url.hostname in ("s.kwaixiaodian.com", "syt.kwaixiaodian.com")
                and url.path.startswith(("/zone/", "/zones/")) and not _login_surface_present(browser)):
            if arrived is None:
                arrived = time.monotonic()
            if time.monotonic() - arrived >= 3:
                _log(log, "已返回快手后台，继续核对店铺")
                return
        else:
            if arrived is not None:
                _log(log, "快手登录跳转未稳定，继续等待手动登录")
            arrived = None
        time.sleep(0.5)
    raise LoginError("LOGIN_TIMEOUT", "等待快手手动短信登录超时，请在机器人浏览器完成登录")


def ensure_logged_in(
    browser: Any,
    *,
    wait_seconds: float = 300,
    log: LogFn | None = None,
    phone: str = "",
    channel_id: str = "",
    manual_sms: bool = False,
) -> None:
    """缓存失效时只允许员工短信验证码登录。"""
    if is_logged_in(browser):
        return
    if not _login_surface_present(browser):
        _open_page(browser, LOGIN_ENTRY_URL, log=log)
        set_page_zoom(browser, 90, log=lambda message: _log(log, "页面缩放", message))
    if not _wait_login_page(browser, wait_seconds, log=log):
        return
    _raise_if_second_verification(browser)
    if not re.fullmatch(r"1[0-9]{10}", phone):
        if manual_sms:
            raise LoginError("LOGIN_PHONE_REQUIRED", "请在店铺「账号密码」的「登录账号」中填写 11 位快手员工手机号")
        raise LoginError("LOGIN_PHONE_REQUIRED", "登录已失效，请配置快手短信验证码登录和 11 位员工手机号")
    deadline = time.monotonic() + wait_seconds
    next_click = 0.0
    stage = "等待员工入口或短信登录表单"
    logged_stage = None
    while time.monotonic() < deadline:
        _raise_if_second_verification(browser)
        phone_input = _find_input(browser, PHONE_INPUTS)
        code_input = _find_input(browser, CODE_INPUTS)
        employee_ready = _employee_selected(browser)
        if employee_ready and phone_input and code_input and not _find_input(browser, PASSWORD_INPUTS):
            break
        if is_logged_in(browser):
            return
        if time.monotonic() >= next_click:
            if code_input and employee_ready:
                stage = "已找到验证码框，等待手机号框"
            else:
                labels = ("短信登录", "验证码登录", "我是员工") if employee_ready else ("我是员工",)
                for label in labels:
                    if _click_text(browser, label, exact=True, timeout=0.1, required=False):
                        stage = f"已点击「{label}」，等待短信验证码表单"
                        next_click = time.monotonic() + 3
                        break
            if stage != logged_stage:
                _log(log, "登录页面", stage)
                logged_stage = stage
            next_click = max(next_click, time.monotonic() + 1)
        time.sleep(0.3)
    else:
        raise LoginError("LOGIN_ELEMENT_NOT_FOUND", f"未找到快手员工短信验证码输入框（{stage}）")

    _check_login_page(browser)
    try:
        _type_into(browser, phone_input, phone)
        if manual_sms:
            _wait_manual_sms(browser, wait_seconds, log)
            return
        code = _request_code(browser, phone, channel_id, wait_seconds)
        _raise_if_second_verification(browser)
        _check_login_page(browser)
        code_input = _find_input(browser, CODE_INPUTS)
        if not code_input:
            raise LoginError("LOGIN_CODE_INPUT_NOT_FOUND", "验证码输入框已关闭")
        _type_into(browser, code_input, code)
        _submit_sms(browser)
    except WebDriverException:
        raise LoginError("LOGIN_FAILED", "快手短信登录提交失败") from None
    _wait_login_success(browser, wait_seconds)

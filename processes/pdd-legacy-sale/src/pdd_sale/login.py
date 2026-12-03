"""拼多多商家后台的账号登录和按需短信验证。"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
import os
import re
import time
from urllib.parse import urlsplit

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait

from common.service.banned_channel import normalize_shop_name, read_shop_name
from pdd_sale.otp import OtpError, get_sms_code, normalize_phone


HOME_URL = "https://mms.pinduoduo.com/home"
ACCOUNT_TAB = "[data-tracking-click-viewid='password_log']"
ACCOUNT_FIELD = "#usernameId"
PASSWORD_FIELD = "#passwordId[type='password']"
PASSWORD_SUBMIT = "//button[@data-tracking-click-viewid='account_login_confirmation' and normalize-space(.)='登录']"
SMS_FIELD = ".vertify-code input[placeholder='请输入短信验证码'], .msg-input input[placeholder='请输入短信验证码']"
SMS_SUBMIT = "button[normalize-space(.)='确认' or normalize-space(.)='继续登录' or normalize-space(.)='验证并登录']"
CAPTCHA_FIELD = ".modal-operate input[placeholder='请输入验证码'], input[placeholder*='图形验证码']"
LOGIN_KEY_INTERVAL_SECONDS = 0.2
LOGIN_FIELD_SETTLE_SECONDS = 0.3
REJECTED_TEXT = (
    "账号或密码错误", "帐号或密码错误", "用户名或密码错误", "账号或密码不正确",
    "账号密码错误", "密码输入错误", "密码错误", "登录失败过多",
)


class LoginError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class LoginSettings:
    account: str = field(default="", repr=False)
    password: str = field(default="", repr=False)
    phone: str = field(default="", repr=False)
    shop: str = ""

    @classmethod
    def from_input(cls, inputs):
        account = inputs.get("loginAccount", "")
        password = inputs.get("loginPassword", "")
        if account == "" and password == "":
            account = os.getenv("PDD_LOGIN_ACCOUNT", "")
            password = os.getenv("PDD_LOGIN_PASSWORD", "")
        if not isinstance(account, str) or not isinstance(password, str):
            raise ValueError("登录账号和登录密码须为文本")
        account = account.strip()
        if bool(account) != bool(password):
            raise ValueError("登录账号和登录密码须成对填写")
        raw_phone = inputs.get("loginPhone", "")
        if raw_phone == "":
            raw_phone = os.getenv("PDD_LOGIN_PHONE", "")
        if not isinstance(raw_phone, str) or (
            raw_phone and not re.fullmatch(r"(?:\+86)?1[3-9][0-9]{9}", raw_phone.strip())
        ):
            raise ValueError("短信验证手机号须为 11 位中国大陆手机号，可带 +86")
        shop = inputs.get("shopName", "")
        if not isinstance(shop, str):
            raise ValueError("店铺名称须为文本")
        return cls(account, password, normalize_phone(raw_phone), normalize_shop_name(shop))

    def profile_name(self):
        if not self.account:
            return None
        key = sha256(f"{self.account}\0{self.shop}".encode("utf-8")).hexdigest()[:24]
        return f"PddLegacy-{key}"


def _merchant_url(browser):
    url = urlsplit(browser.current_url)
    if url.scheme == "https" and url.netloc == "mms.pinduoduo.com":
        return url
    return None


def _login_page(browser):
    url = _merchant_url(browser)
    return bool(url and (url.path == "/login" or url.path.startswith("/login/")))


def _visible(root, selector, by=By.CSS_SELECTOR):
    return next((element for element in root.find_elements(by, selector) if element.is_displayed()), None)


def _find_shop(browser, settings):
    if not _merchant_url(browser) or _login_page(browser):
        return None
    try:
        shop = read_shop_name(browser, "pdd", timeout=0)
    except TimeoutException:
        return None
    if settings.shop and settings.shop != shop:
        raise LoginError("LOGIN_SHOP_MISMATCH", "拼多多当前登录店铺与任务店铺不一致")
    return shop


def _wait(browser, deadline, condition, message):
    try:
        return WebDriverWait(
            browser, max(0, deadline - time.monotonic()),
            ignored_exceptions=(StaleElementReferenceException,),
        ).until(condition)
    except TimeoutException:
        raise LoginError("LOGIN_TIMEOUT", message) from None


def _replace_login_text(element, value):
    """Type once at a measured pace, then check the final controlled input value."""
    element.click()
    element.send_keys(Keys.CONTROL, "a")
    element.send_keys(Keys.BACKSPACE)
    time.sleep(LOGIN_FIELD_SETTLE_SECONDS)
    if element.get_attribute("value") != "":
        raise LoginError("LOGIN_INPUT_MISMATCH", "拼多多登录输入框未能清空，已停止提交")

    for character in value:
        element.send_keys(character)
        time.sleep(LOGIN_KEY_INTERVAL_SECONDS)
    if element.get_attribute("value") != value:
        raise LoginError("LOGIN_INPUT_MISMATCH", "拼多多登录输入框内容校验失败，已停止提交")


def _enter_account_form(browser):
    if not _login_page(browser):
        return None
    notice = _visible(browser, "[data-testid='beast-core-modal-close-button']")
    if notice and notice.text.strip() == "已安装去使用":
        try:
            notice.click()
        except ElementClickInterceptedException:
            pass
        return None
    account = _visible(browser, ACCOUNT_FIELD)
    password = _visible(browser, PASSWORD_FIELD)
    if account and password:
        return account, password
    tab = _visible(browser, ACCOUNT_TAB)
    if tab:
        try:
            tab.click()
        except ElementClickInterceptedException:
            pass
    return None


def _captcha_visible(browser):
    return bool(_visible(browser, CAPTCHA_FIELD) or _visible(
        browser, "//*[normalize-space(text())='请完成安全验证' or normalize-space(text())='请完成滑块验证']",
        By.XPATH,
    ))


def _sms_form(browser):
    if not _login_page(browser):
        return None
    code = _visible(browser, SMS_FIELD)
    if not code:
        return None
    scope = _visible(code, f"./ancestor::*[.//{SMS_SUBMIT}][1]", By.XPATH)
    return (scope, code) if scope else None


def _after_password(browser, settings):
    shop = _find_shop(browser, settings)
    if shop:
        return "shop", shop
    if not _login_page(browser):
        return None
    if _captcha_visible(browser):
        return "captcha", None
    if _sms_form(browser):
        return "sms", None
    for text in REJECTED_TEXT:
        if _visible(browser, f"//*[contains(normalize-space(text()), '{text}')]", By.XPATH):
            raise LoginError("LOGIN_PASSWORD_REJECTED", "拼多多拒绝了账号密码登录，请核对凭据或登录限制")
    return None


def _confirm_sms_phone(scope, phone):
    for field in scope.find_elements(By.CSS_SELECTOR, "input"):
        if not field.is_displayed():
            continue
        value = str(field.get_attribute("value") or "")
        masked = re.search(r"(1[3-9][0-9])[*＊•·Xx]{2,}([0-9]{4})$", value.replace(" ", ""))
        digits = re.sub(r"[^0-9]", "", value)
        is_full_phone = re.fullmatch(r"(?:0086|86)?1[3-9][0-9]{9}", digits)
        if masked and not (phone.startswith(masked.group(1)) and phone.endswith(masked.group(2))):
            raise OtpError("验证页面显示的手机号与任务手机号不符")
        if is_full_phone:
            page_phone = normalize_phone(digits)
            if page_phone[:3] != phone[:3] or page_phone[-4:] != phone[-4:]:
                raise OtpError("验证页面显示的手机号与任务手机号不符")


def _complete_sms(browser, settings, deadline, submitted_at):
    if not settings.phone:
        raise OtpError("任务未配置短信验证手机号")

    captcha_announced = False

    def needs_captcha():
        nonlocal captcha_announced
        visible = _login_page(browser) and _captcha_visible(browser)
        if visible and not captcha_announced:
            print("请在拼多多浏览器窗口完成安全验证", flush=True)
        captcha_announced = visible
        return visible

    def active():
        return needs_captcha() or bool(_sms_form(browser))

    def send(lease_deadline):
        """Try the send button once. None means it can be checked again."""
        if time.monotonic() >= lease_deadline:
            return None
        try:
            if needs_captcha():
                return None
            current = _sms_form(browser)
            if not current:
                return None
            scope, _ = current
            _confirm_sms_phone(scope, settings.phone)
            if _visible(scope, ".//button[contains(normalize-space(.), '秒') or contains(normalize-space(.), '重新发送')]",
                        By.XPATH):
                return False
            button = _visible(scope, ".//button[normalize-space(.)='获取验证码' or normalize-space(.)='发送验证码']",
                              By.XPATH)
            if button and button.is_enabled():
                button.click()
                return True
        except (ElementClickInterceptedException, ElementNotInteractableException, StaleElementReferenceException):
            pass
        return None

    form = _sms_form(browser)
    if not form:
        return
    _confirm_sms_phone(form[0], settings.phone)
    print("已进入拼多多短信验证，开始从平台短信通道等待验证码", flush=True)
    code = get_sms_code(settings.phone, deadline, send=send, is_active=active, submitted_at=submitted_at)
    if not code:
        return
    if needs_captcha():
        _wait(browser, deadline, lambda _page: not needs_captcha(), "等待拼多多安全验证超时")
    form = _sms_form(browser)
    if not form:
        return
    scope, code_field = form
    _confirm_sms_phone(scope, settings.phone)
    if code_field.get_attribute("value"):
        raise OtpError("验证码输入框已填写")
    code_field.send_keys(code)

    def sms_submit(page):
        current = _sms_form(page)
        if not current:
            return "completed"
        button = _visible(current[0], f".//{SMS_SUBMIT}", By.XPATH)
        return button if button and button.is_enabled() else None

    submit = _wait(browser, deadline, sms_submit, "等待拼多多短信确认按钮超时")
    if submit != "completed":
        submit.click()


def ensure_logged_in(browser, settings, wait_seconds):
    browser.get(HOME_URL)
    deadline = time.monotonic() + wait_seconds
    login_page = object()
    current = _wait(browser, deadline, lambda page: _find_shop(page, settings) or (
        login_page if _login_page(page) else None
    ), "等待拼多多商家后台或登录页超时")
    if current is not login_page:
        return current
    if settings.account:
        def password_submit(page):
            button = _visible(page, PASSWORD_SUBMIT, By.XPATH) if _login_page(page) else None
            return button if button and button.is_enabled() else None

        try:
            account, password = _wait(browser, deadline, _enter_account_form, "等待拼多多账号登录表单超时")
            _replace_login_text(account, settings.account)
            _replace_login_text(password, settings.password)
            submit = _wait(browser, deadline, password_submit, "等待拼多多账号登录按钮超时")
            submitted_at = datetime.now(timezone.utc)
            submit.click()
        except (ElementClickInterceptedException, ElementNotInteractableException, StaleElementReferenceException):
            raise LoginError("LOGIN_FORM_UNAVAILABLE", "拼多多账号登录表单暂不可操作") from None
        print("已提交拼多多账号密码，若页面出现额外安全验证，请在浏览器完成", flush=True)
        state, shop = _wait(browser, deadline, lambda page: _after_password(page, settings),
                            "账号密码提交后等待拼多多验证或后台超时")
        if state == "captcha":
            print("请在拼多多浏览器窗口完成安全验证", flush=True)
            _wait(browser, deadline, lambda page: not _login_page(page) or not _captcha_visible(page),
                  "等待拼多多安全验证超时")
            state, shop = _wait(browser, deadline, lambda page: _after_password(page, settings),
                                "安全验证后等待拼多多登录超时")
        if state == "shop":
            return shop
        if state == "sms":
            try:
                _complete_sms(browser, settings, deadline, submitted_at)
            except (OtpError, ElementClickInterceptedException, ElementNotInteractableException,
                    StaleElementReferenceException) as exc:
                detail = str(exc) if isinstance(exc, OtpError) else "短信表单暂不可操作"
                print(f"自动短信验证未完成（{detail}），请在浏览器完成本次验证", flush=True)
    else:
        print("请在浏览器登录拼多多商家后台", flush=True)
    return _wait(browser, deadline, lambda page: _find_shop(page, settings), "等待拼多多商家后台登录超时")

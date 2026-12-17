"""Email/password login for a managed Douyin shop."""

import re
from urllib.parse import urlsplit

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from common.service.banned_channel import normalize_shop_name


EMAIL = "input[fieldname='item_label_email'], input[type='email'], input[name='email']"
PASSWORD = "input[fieldname='item_label_pwd'], input[type='password']"
EMAIL_TAB = ".switch-type-switch .email"
POLICY = "[class*='policyWrapper'] label.auxo-checkbox-wrapper"
SHOP_CARD = "[class*='roleList'] [class*='roleItem']"
SHOP_NAME = "[class*='introName']"
REJECTION = re.compile(r"^(?:账号或密码|邮箱或密码|用户名或密码|密码)(?:输入)?错误[。！!]*$")


class LoginError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _trusted(browser):
    url = urlsplit(browser.current_url)
    return url.scheme == "https" and url.netloc == "fxg.jinritemai.com"


def _login_page(browser):
    return _trusted(browser) and urlsplit(browser.current_url).path == "/login/common"


def _visible(root, selector, by=By.CSS_SELECTOR):
    return [element for element in root.find_elements(by, selector) if element.is_displayed()]


def _first_enabled(browser, selector, by=By.CSS_SELECTOR):
    return next((element for element in _visible(browser, selector, by) if element.is_enabled()), None)


def _submit_credentials(browser, submit_xpath):
    policy = _first_enabled(browser, POLICY)
    checkbox = policy.find_elements(By.CSS_SELECTOR, "input[type='checkbox']") if policy else []
    must_agree = bool(checkbox and not checkbox[0].is_selected())
    submit = None if must_agree else _first_enabled(browser, submit_xpath, By.XPATH)
    if not must_agree and not submit:
        return False

    if must_agree:
        # The observed common login page submits when the policy is accepted.
        policy.click()
    else:
        submit.click()
    return True


def ensure_account_login(browser, account, *, target_shop, timeout, home_xpath, submit_xpath, log):
    """Wait for the homepage, including operator-driven security verification."""
    target = normalize_shop_name(target_shop)
    if not target:
        raise LoginError("SHOP_MISMATCH", "未配置目标店铺，无法核对抖店登录身份")
    submitted = False
    selected = False
    saw_picker = False
    matching_shop = False
    switched = False
    filled = False

    def ready(current):
        nonlocal submitted, selected, saw_picker, matching_shop, switched, filled
        if not _trusted(current):
            return False
        if _visible(current, home_xpath, By.XPATH):
            if not submitted and not selected:
                log("复用登录态", "已进入抖店后台")
            return True
        cards = _visible(current, SHOP_CARD)
        if cards:
            saw_picker = True
            matches = [
                card for card in cards
                if any(normalize_shop_name(node.text) == target for node in _visible(card, SHOP_NAME))
            ]
            if len(matches) > 1:
                raise LoginError("SHOP_MISMATCH", "抖店选店页存在多个同名目标店铺")
            matching_shop = bool(matches)
            if not selected and matches and matches[0].is_enabled():
                selected = True
                matches[0].click()
            return False
        if not _login_page(current):
            return False
        if submitted:
            errors = _visible(current, "[role='alert'], [class*='error'], [class*='Error']")
            if any(REJECTION.fullmatch(element.text.strip()) for element in errors):
                raise LoginError("LOGIN_CREDENTIALS_REJECTED", "抖店拒绝了登录账号或密码")
            return False
        email = _first_enabled(current, EMAIL)
        password = _first_enabled(current, PASSWORD)
        if not email or not password:
            if not email and not switched:
                switch = _first_enabled(current, EMAIL_TAB) or _first_enabled(
                    current, "//*[normalize-space(.)='邮箱登录']", By.XPATH
                )
                if switch:
                    switch.click()
                    switched = True
            return False
        if not filled:
            email.clear()
            email.send_keys(account.login_account)
            password.clear()
            password.send_keys(account.password)
            filled = True
        submitted = _submit_credentials(current, submit_xpath)
        if submitted:
            log("已提交抖店账号登录", "如页面要求安全验证，请在浏览器中完成")
        return False

    try:
        WebDriverWait(browser, timeout, ignored_exceptions=(StaleElementReferenceException,)).until(ready)
    except TimeoutException:
        if saw_picker and not matching_shop and not selected:
            raise LoginError("SHOP_MISMATCH", "抖店选店页未找到目标店铺") from None
        if not submitted and not saw_picker:
            raise LoginError("LOGIN_FORM_UNAVAILABLE", "抖店邮箱密码表单不可用或登录超时") from None
        raise LoginError("LOGIN_TIMEOUT", "等待抖店后台或人工安全验证超时") from None

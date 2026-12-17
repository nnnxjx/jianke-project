"""店铺会话状态机测试（不启动浏览器）。"""

import re

import pytest
from selenium.webdriver.common.by import By

from kuaishou_sale import session
from kuaishou_sale.shops import ShopProfile


class FakeElement:
    def __init__(self, text="", children=()):
        self.text = text
        self.children = list(children)
        self.clicked = 0

    def is_displayed(self):
        return True

    def click(self):
        self.clicked += 1

    def find_elements(self, by, value):
        needle = _needle(value)
        return [child for child in self.children if needle and needle in (child.text or "")]

    def get_attribute(self, name):
        return ""


class FakeBrowser:
    def __init__(self, url="https://syt.kwaixiaodian.com/zones/home", elements=(), css=None,
                 inputs=(), redirect_login=False):
        self.current_url = url
        self.redirect_login = redirect_login
        self.title = ""
        self.elements = list(elements)
        self.css = css or {}
        self.inputs = list(inputs)
        self.visited = []
        self.deleted_cookies = False

    def find_elements(self, by, value):
        if by == By.CSS_SELECTOR:
            return list(self.css.get(value, []))
        needle = _needle(value)
        if "@placeholder" in value:
            return [element for element, placeholder in self.inputs if needle in placeholder]
        return [element for element in self.elements if needle and needle in (element.text or "")]

    def execute_script(self, script, *args):
        return None

    def get(self, url):
        self.visited.append(url)
        # 模拟缓存失效：访问首页被重定向到登录页
        self.current_url = "https://login.kwaixiaodian.com/?biz=zone" if self.redirect_login else url

    def set_page_load_timeout(self, timeout):
        return None

    def delete_all_cookies(self):
        self.deleted_cookies = True

    def quit(self):
        return None


def _needle(xpath):
    match = re.search(r"""['"]([^'"]*)['"]""", xpath)
    return match.group(1) if match else ""


def _profile(shop_name="健客方舟大药房旗舰店", phone="18600000000", role="staff", tmp="/tmp/ks"):
    return ShopProfile(shop_name=shop_name, phone=phone, role=role, profile_dir=tmp, channel_id="ks-test")


@pytest.fixture(autouse=True)
def _no_zoom(monkeypatch):
    monkeypatch.setattr(session, "set_page_zoom", lambda *a, **k: True)
    monkeypatch.setattr(session, "_open_page", lambda browser, url, log=None: browser.get(url))


def test_detect_same_shop():
    browser = FakeBrowser()
    state = session.detect_shop_state(browser, "A店", read_shop_name=lambda: "A店", timeout=1)
    assert state == "VALID_SAME"


def test_detect_other_shop():
    browser = FakeBrowser()
    state = session.detect_shop_state(browser, "A店", read_shop_name=lambda: "B店", timeout=1)
    assert state == "VALID_OTHER"


def test_detect_expired_when_redirected_to_login():
    browser = FakeBrowser(url="https://login.kwaixiaodian.com/?biz=zone")
    state = session.detect_shop_state(browser, "A店", read_shop_name=lambda: "", timeout=1)
    assert state == "EXPIRED"


def test_detect_broken_when_shop_name_never_appears():
    browser = FakeBrowser()
    state = session.detect_shop_state(browser, "A店", read_shop_name=lambda: "", timeout=0.3)
    assert state == "BROKEN"


def test_session_valid_same_skips_login_and_switch(monkeypatch):
    called = {"login": 0, "switch": 0}
    monkeypatch.setattr(session, "ensure_logged_in", lambda *a, **k: called.__setitem__("login", called["login"] + 1))
    monkeypatch.setattr(session, "switch_shop", lambda *a, **k: called.__setitem__("switch", called["switch"] + 1))
    browser = FakeBrowser()
    status, name = session.ensure_shop_session(
        browser, profile=_profile("A店"), read_shop_name=lambda: "A店"
    )
    assert (status, name) == ("VALID_SAME", "A店")
    assert called == {"login": 0, "switch": 0}
    assert browser.visited == [session.HOME_URL]
    assert session.HOME_URL == "https://s.kwaixiaodian.com/zone/home"


def test_session_switches_when_logged_into_other_shop(monkeypatch):
    calls = []

    def fake_switch(browser, target, **kwargs):
        calls.append(target)

    monkeypatch.setattr(session, "switch_shop", fake_switch)
    states = iter(["B店", "A店"])
    browser = FakeBrowser()
    status, name = session.ensure_shop_session(
        browser, profile=_profile("A店"), read_shop_name=lambda: next(states)
    )
    assert status == "SWITCHED"
    assert name == "A店"
    assert calls == ["A店"]


def test_session_logs_in_when_cache_expired(monkeypatch):
    logins = []

    def fake_login(browser, **kwargs):
        browser.current_url = session.HOME_URL
        logins.append(kwargs)

    monkeypatch.setattr(session, "ensure_logged_in", fake_login)
    monkeypatch.setattr(session, "shop_selection_present", lambda browser: False)
    browser = FakeBrowser(redirect_login=True)
    status, name = session.ensure_shop_session(
        browser, profile=_profile("A店", phone="18600000000", role="staff"),
        read_shop_name=lambda: "A店", detect_timeout=0.3,
    )
    assert status == "EXPIRED_RELOGIN"
    assert name == "A店"
    assert logins and logins[0]["phone"] == "18600000000"
    assert logins[0]["channel_id"] == "ks-test" and "password" not in logins[0]


def test_session_raises_when_shop_mismatch(monkeypatch):
    monkeypatch.setattr(session, "ensure_logged_in", lambda b, **k: setattr(b, "current_url", session.HOME_URL))
    monkeypatch.setattr(session, "shop_selection_present", lambda browser: False)
    browser = FakeBrowser(redirect_login=True)
    with pytest.raises(session.ShopSwitchError) as info:
        session.ensure_shop_session(
            browser, profile=_profile("A店"), read_shop_name=lambda: "别的店",
            detect_timeout=0.3,
        )
    assert info.value.code == "SHOP_MISMATCH"


def test_session_recovers_from_broken_cache(monkeypatch):
    logins = []
    monkeypatch.setattr(session, "ensure_logged_in", lambda *a, **k: logins.append(1))
    monkeypatch.setattr(session, "shop_selection_present", lambda browser: False)
    reads = iter(["", "A店"])
    browser = FakeBrowser()
    status, name = session.ensure_shop_session(
        browser, profile=_profile("A店"), read_shop_name=lambda: next(reads),
        detect_timeout=0.3,
    )
    assert status == "BROKEN_RECOVERED"
    assert browser.deleted_cookies is True
    assert logins == []


def test_session_reports_unrecoverable_cache(monkeypatch):
    monkeypatch.setattr(session, "ensure_logged_in", lambda b, **k: setattr(b, "current_url", session.HOME_URL))
    browser = FakeBrowser()
    with pytest.raises(session.ShopConfigError) as info:
        session.ensure_shop_session(
            browser, profile=_profile("A店"), read_shop_name=lambda: "",
            detect_timeout=0.3,
        )
    assert info.value.code == "SHOP_CACHE_BROKEN"


def test_single_account_mode_accepts_current_shop():
    """没传 shopName 时不校验店名，沿用页面上的店铺。"""
    browser = FakeBrowser()
    state = session.detect_shop_state(browser, "", read_shop_name=lambda: "健客方舟大药房旗舰店", timeout=1)
    assert state == "VALID_SAME"


def test_single_account_mode_skips_switch_and_verify(monkeypatch):
    called = []
    monkeypatch.setattr(session, "switch_shop", lambda *a, **k: called.append("switch"))
    monkeypatch.setattr(session, "ensure_logged_in", lambda *a, **k: called.append("login"))
    browser = FakeBrowser()
    status, name = session.ensure_shop_session(
        browser, profile=_profile(""), read_shop_name=lambda: "健客方舟大药房旗舰店"
    )
    assert status == "VALID_SAME"
    assert name == "健客方舟大药房旗舰店"
    assert called == []


def test_single_account_mode_after_login_returns_actual_shop(monkeypatch):
    monkeypatch.setattr(session, "ensure_logged_in", lambda b, **k: setattr(b, "current_url", session.HOME_URL))
    monkeypatch.setattr(session, "shop_selection_present", lambda browser: True)
    browser = FakeBrowser(redirect_login=True)
    status, name = session.ensure_shop_session(
        browser, profile=_profile(""), read_shop_name=lambda: "健客方舟大药房旗舰店",
        detect_timeout=0.3,
    )
    assert status == "EXPIRED_RELOGIN"
    assert name == "健客方舟大药房旗舰店"


def test_late_selection_and_shop_name_without_reloading(monkeypatch):
    browser = FakeBrowser(redirect_login=True)
    monkeypatch.setattr(session, "ensure_logged_in", lambda b, **k: setattr(b, "current_url", session.HOME_URL))
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    dialogs = iter([False, True, False, False])
    monkeypatch.setattr(session, "shop_selection_present", lambda b: next(dialogs, False))
    selected = []
    monkeypatch.setattr(session, "select_shop_from_dialog", lambda b, target, **kw: selected.append(target) or True)
    names = iter(["", "", "A店"])
    assert session.ensure_shop_session(browser, profile=_profile("A店"), read_shop_name=lambda: next(names)) == (session.STATE_EXPIRED, "A店")
    assert selected == ["A店"]
    assert browser.visited == [session.HOME_URL]


@pytest.mark.parametrize("back_to_login,expected", [(True,"LOGIN_REDIRECTED"), (False,"SHOP_NAME_UNAVAILABLE")])
def test_unconfirmed_shop_stops_before_business(monkeypatch, back_to_login, expected):
    browser = FakeBrowser(redirect_login=True)
    clock = [0.0]
    monkeypatch.setattr(session.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(session.time, "sleep", lambda t: clock.__setitem__(0, clock[0]+t))
    def after_login(b, **kwargs):
        if not back_to_login:
            b.current_url = session.HOME_URL
    monkeypatch.setattr(session, "ensure_logged_in", after_login)
    with pytest.raises((session.LoginError, session.ShopSwitchError)) as caught:
        session.ensure_shop_session(browser, profile=_profile("A店"), read_shop_name=lambda: "", detect_timeout=2)
    assert caught.value.code == expected
    assert not browser.deleted_cookies


def test_managed_zone_timeout_is_not_profile_corruption(monkeypatch):
    from rpa_sdk import profiles

    monkeypatch.setattr(profiles, "managed", lambda: True)
    browser = FakeBrowser(url=session.HOME_URL)
    with pytest.raises(session.ShopSwitchError) as caught:
        session.detect_shop_state(browser, "A店", read_shop_name=lambda: "", timeout=0)
    assert caught.value.code == "SHOP_NAME_UNAVAILABLE"

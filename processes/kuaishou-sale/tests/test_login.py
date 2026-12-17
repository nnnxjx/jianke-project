"""登录模块的纯逻辑测试：不启动浏览器。"""

import re

import pytest

from kuaishou_sale import login as login_module


def _needle(xpath):
    match = re.search(r"""['"]([^'"]*)['"]""", xpath)
    return match.group(1) if match else ""


class FakeElement:
    def __init__(self, text="", children=()):
        self.text = text
        self.children = list(children)
        self.value = ""
        self.clicked = 0
        self.typed = []

    def is_displayed(self):
        return True

    def click(self):
        self.clicked += 1

    def find_elements(self, by, value):
        needle = _needle(value)
        return [child for child in self.children if needle and needle in child.text]

    def get_attribute(self, name):
        return self.value if name == "value" else ""

    def clear(self):
        self.value = ""

    def send_keys(self, *keys):
        self.typed.append(keys)
        self.value = keys[0]


class FakeBrowser:
    def __init__(self, elements=(), url="https://s.kwaixiaodian.com/zone/store/create/guide", inputs=()):
        self.elements = list(elements)
        self.inputs = list(inputs)  # [(FakeElement, placeholder)]
        self.current_url = url
        self.title = ""
        self.visited = []
        self.scripts = []

    def find_elements(self, by, value):
        needle = _needle(value)
        if "@placeholder" in value:
            return [element for element, placeholder in self.inputs if needle in placeholder]
        return [element for element in self.elements if needle and needle in (element.text or "")]

    def get(self, url):
        self.visited.append(url)

    def execute_script(self, script, *args):
        self.scripts.append(script)


def test_second_verification_is_detected_by_voice_code_text():
    browser = FakeBrowser([FakeElement("获取语音验证码")])
    assert login_module.detect_second_verification(browser) == "语音验证码"


def test_second_verification_absent_on_normal_login_page():
    browser = FakeBrowser([FakeElement("短信登录"), FakeElement("我是店主")])
    assert login_module.detect_second_verification(browser) is None


def test_second_verification_error_code():
    exc = login_module.SecondVerificationRequired()
    assert exc.code == "LOGIN_SECOND_VERIFICATION"
    assert "二次验证" in str(exc)


def test_logged_in_session_skips_login(monkeypatch):
    monkeypatch.setenv("KS_LOGIN_PHONE", "18600000000")
    browser = FakeBrowser([FakeElement("商品管理")])
    login_module.ensure_logged_in(browser, wait_seconds=1)
    assert browser.visited == []


def test_login_surface_detects_login_host():
    browser = FakeBrowser([], url="https://login.kwaixiaodian.com/?biz=zone")
    assert login_module._login_surface_present(browser)
    assert not login_module.is_logged_in(browser)


class Transport:
    def __init__(self):
        self.actions = []

    def get(self, path):
        if path.endswith("/queues"):
            return 200, {"items": [{"queueId":"q", "status":"ACTIVE"}]}
        if path.endswith("/channels"):
            return 200, {"items":[{"channelId": key, "phoneNumber":"+8613800138000",
                                    "keywordPatterns":["快手科技"]} for key in ("a", "b")]}
        assert path.endswith("/sessions/test/code")
        self.actions.append("receive")
        return 200, {"content": "快手验证码 123456"}

    def post(self, path, payload):
        assert path.endswith("/sessions") and payload["channelId"] == "b"
        self.actions.append("acquire")
        return 201, {"sessionId":"test", "channelId":"b"}

    def delete(self, path):
        return 204, {}


@pytest.mark.parametrize("zone", [True, False])
def test_sms_login_late_employee_and_one_send(monkeypatch, zone):
    import rpa_sdk
    transport = Transport()
    monkeypatch.setenv("RPA_CENTER_URL", "https://center.test")
    monkeypatch.setattr(rpa_sdk, "RequestsTransport", lambda *a, **kw: transport)
    clock = [0.0]
    monkeypatch.setattr(login_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(login_module.time, "sleep", lambda duration: clock.__setitem__(0, clock[0] + duration))
    browser = FakeBrowser(url="https://login.kwaixiaodian.com/")
    staff, tab, send, user, code = [FakeElement() for _ in range(5)]
    if zone:
        browser.current_url = "https://login.kwaixiaodian.com/?biz=zone"
        browser.execute_script = lambda *args: bool(staff.clicked)
    send.click = lambda: transport.actions.append("send")
    def visible(browser, text, **kwargs):
        if clock[0] < 8:
            return []
        if (zone or not staff.clicked) and text == "我是员工":
            return [staff]
        if staff.clicked and text == ("短信登录" if zone else "验证码登录"):
            return [tab]
        return [send] if text == "发送验证码" else []
    def find(browser, paths):
        if tab.clicked:
            if paths == login_module.PHONE_INPUTS:
                return user
            if paths == login_module.CODE_INPUTS:
                return code
        elif paths == login_module.PASSWORD_INPUTS and staff.clicked:
            return FakeElement()
    monkeypatch.setattr(login_module, "_find_text_elements", visible)
    monkeypatch.setattr(login_module, "_find_input", find)
    monkeypatch.setattr(login_module, "_submit_sms", lambda b: transport.actions.append("submit"))
    monkeypatch.setattr(login_module, "_wait_login_success", lambda *a: None)
    login_module.ensure_logged_in(browser, phone="13800138000", channel_id="b", wait_seconds=30)
    assert staff.clicked == tab.clicked == 1
    assert user.typed == [("13800138000",)] and code.typed == [("123456",)]
    assert transport.actions == ["acquire", "send", "receive", "submit"]


@pytest.mark.parametrize("phone,channel,error", [
    ("13800138000", "", "LOGIN_OTP_CHANNEL_AMBIGUOUS"),
    ("13900139000", "b", "LOGIN_OTP_CHANNEL_MISSING"),
    ("13800138000", "unknown", "LOGIN_OTP_CHANNEL_MISSING"),
])
def test_channel_must_match_before_sending(phone, channel, error):
    transport = Transport()
    with pytest.raises(login_module.LoginError) as exc:
        login_module._sms_channel(transport, phone, channel)
    assert exc.value.code == error and not transport.actions


def test_missing_sms_config_stops_before_sending():
    with pytest.raises(login_module.LoginError) as exc:
        login_module.ensure_logged_in(FakeBrowser(url="https://login.kwaixiaodian.com/"))
    assert exc.value.code == "LOGIN_PHONE_REQUIRED"


def test_manual_sms_fills_only_phone_and_waits_for_redirect(monkeypatch):
    browser = FakeBrowser(url="https://login.kwaixiaodian.com/")
    phone, code = FakeElement(), FakeElement()
    monkeypatch.setattr(login_module, "_find_input", lambda b, paths:
        phone if paths == login_module.PHONE_INPUTS else code if paths == login_module.CODE_INPUTS else None)
    monkeypatch.setattr(login_module, "_request_code", lambda *args: pytest.fail("unexpected automatic send"))
    monkeypatch.setattr(login_module, "_submit_sms", lambda *args: pytest.fail("unexpected submit"))
    logs = []
    clock = [0.0]
    monkeypatch.setattr(login_module.time, "monotonic", lambda: clock[0])
    def redirect(seconds):
        clock[0] += seconds
        assert phone.typed == [("13800138000",)]
        browser.current_url = "https://login.kwaixiaodian.com/" if clock[0] == 1 else login_module.HOME_URL
    monkeypatch.setattr(login_module.time, "sleep", redirect)
    login_module.ensure_logged_in(browser, phone="13800138000", manual_sms=True,
                                  log=lambda *args: logs.append(args), wait_seconds=8)
    assert clock[0] >= 4.5
    assert not code.typed and "13800138000" not in str(logs)
    assert "发送验证码" in str(logs)


def test_manual_sms_does_not_accept_unrelated_page_or_retry(monkeypatch):
    browser = FakeBrowser(url="https://example.org/zone/home")
    clock = [0.0]
    monkeypatch.setattr(login_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(login_module.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    with pytest.raises(login_module.LoginError) as exc:
        login_module._wait_manual_sms(browser, 2, None)
    assert exc.value.code == "LOGIN_TIMEOUT"

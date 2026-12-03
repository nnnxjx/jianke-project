import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import time
from unittest.mock import Mock

import pytest
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.keys import Keys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from pdd_sale import login, otp

_replace_login_text = login._replace_login_text


class FastWait:
    def __init__(self, browser, *args, **kwargs):
        self.browser = browser

    def until(self, predicate):
        for _ in range(5):
            if result := predicate(self.browser):
                return result
        raise TimeoutException()


class LoginPage:
    def __init__(self, after_password="shop", *, initial="scan", masked_phone=None):
        self.state = initial
        self.after_password = after_password
        self.calls = []
        self.account = self.element("account")
        self.password = self.element("password")
        self.login_tab = self.element("account tab", enter="password")
        self.login_button = self.element("password submit", enter=after_password)
        self.sms_code = self.element("sms code")
        self.sms_send = self.element("send sms")
        self.sms_confirm = self.element("confirm sms", enter="shop")
        self.shop = self.element("shop name", text="示例店铺")
        self.scope = self.element("sms form")
        self.sms_code.find_elements.return_value = [self.scope]
        self.masked_phone = self.element("masked phone", value=masked_phone) if masked_phone else None
        self.scope.find_elements.side_effect = self.scope_elements

    def element(self, name, *, enter=None, text="", value=""):
        node = Mock(text=text)
        node.login_name = name
        node.record_fill = lambda value: self.calls.append((name, value))
        node.is_displayed.return_value = True
        node.is_enabled.return_value = True
        node.get_attribute.return_value = value

        def click():
            self.calls.append(name)
            if enter:
                self.state = enter

        node.click.side_effect = click
        node.send_keys.side_effect = lambda value: self.calls.append((name, value))
        return node

    @property
    def current_url(self):
        if self.state == "shop":
            return login.HOME_URL
        if self.state == "untrusted":
            return "https://example.test/login/"
        return "https://mms.pinduoduo.com/login/"

    def get(self, url):
        assert url == login.HOME_URL

    def find_elements(self, by, selector):
        if self.state == "scan" and selector == login.ACCOUNT_TAB:
            return [self.login_tab]
        if self.state in {"password", "untrusted"}:
            node = {login.ACCOUNT_FIELD: self.account, login.PASSWORD_FIELD: self.password,
                    login.PASSWORD_SUBMIT: self.login_button}.get(selector)
            return [node] if node else []
        if self.state == "sms" and selector == login.SMS_FIELD:
            return [self.sms_code]
        if self.state == "rejected" and "账号或密码错误" in selector:
            return [self.element("error")]
        if self.state == "shop" and selector == ".mms-header__user-info .user-name-name .user-name-text":
            return [self.shop]
        return []

    def scope_elements(self, by, selector):
        if selector == "input":
            return [self.masked_phone] if self.masked_phone else []
        if "获取验证码" in selector:
            return [self.sms_send]
        if selector == f".//{login.SMS_SUBMIT}":
            return [self.sms_confirm]
        return []


@pytest.fixture(autouse=True)
def fast_login(monkeypatch):
    monkeypatch.setattr(login, "WebDriverWait", FastWait)
    monkeypatch.setattr(login, "time", Mock(monotonic=time.monotonic, sleep=Mock()))

    def fill(element, value):
        element.record_fill(value)

    monkeypatch.setattr(login, "_replace_login_text", fill)
    for name in ("PDD_LOGIN_ACCOUNT", "PDD_LOGIN_PASSWORD", "PDD_LOGIN_PHONE"):
        monkeypatch.delenv(name, raising=False)


SETTINGS = login.LoginSettings("test-account", "test-password", "13800138000", "示例店铺")


def test_clicks_password_tab_before_filling_and_does_not_request_sms(monkeypatch):
    browser = LoginPage()
    fetch = Mock(side_effect=AssertionError("SMS must not be requested"))
    monkeypatch.setattr(login, "get_sms_code", fetch)
    assert login.ensure_logged_in(browser, SETTINGS, 120) == "示例店铺"
    assert browser.calls == ["account tab", ("account", SETTINGS.account), ("password", SETTINGS.password),
                             "password submit"]
    fetch.assert_not_called()


class TypingInput:
    def __init__(self, value=""):
        self.value = value
        self.events = []
        self.drop_once = False

    def click(self):
        return None

    def clear(self):
        self.value = ""

    def send_keys(self, *keys):
        self.events.append(keys)
        if keys == (Keys.CONTROL, "a") or keys == (Keys.BACKSPACE,):
            self.value = ""
        elif len(keys) == 1 and keys[0] != "":
            if self.drop_once:
                self.drop_once = False
            else:
                self.value += keys[0]

    def get_attribute(self, name):
        return self.value if name == "value" else None


def test_login_fields_are_cleared_typed_slowly_and_verified(monkeypatch):
    pauses = []
    monkeypatch.setattr(login.time, "sleep", pauses.append)
    account = TypingInput(value="leftover-account")
    _replace_login_text(account, "shop-account-137")
    assert account.value == "shop-account-137"
    assert account.events[:3] == [(Keys.CONTROL, "a"), (Keys.BACKSPACE,), ("s",)]
    assert pauses == [login.LOGIN_FIELD_SETTLE_SECONDS] + [
        login.LOGIN_KEY_INTERVAL_SECONDS
    ] * len("shop-account-137")


def test_login_field_mismatch_stops_without_a_second_entry(monkeypatch):
    monkeypatch.setattr(login.time, "sleep", Mock())
    account = TypingInput()
    account.drop_once = True
    with pytest.raises(login.LoginError) as error:
        _replace_login_text(account, "shop-account")
    assert error.value.code == "LOGIN_INPUT_MISMATCH"
    assert account.events.count((Keys.CONTROL, "a")) == 1
    typed = [keys[0] for keys in account.events if len(keys) == 1 and keys[0] not in {Keys.BACKSPACE}]
    assert len(typed) == len("shop-account")


def test_login_field_mismatch_stops_instead_of_submitting(monkeypatch):
    monkeypatch.setattr(login.time, "sleep", Mock())
    account = TypingInput()
    account.get_attribute = lambda name: "incorrect" if name == "value" else None
    with pytest.raises(login.LoginError) as error:
        _replace_login_text(account, "shop-account")
    assert error.value.code == "LOGIN_INPUT_MISMATCH"
    assert not any(
        len(keys) == 1 and keys[0] not in {"", Keys.BACKSPACE}
        for keys in account.events
    )


@pytest.mark.parametrize(
    ("displayed", "matches"),
    [("138****8000", True), ("138••••8000", True), ("139****8000", False), ("138****8001", False)],
)
def test_sms_uses_platform_phone_and_compares_only_visible_prefix_and_suffix(displayed, matches):
    phone_field = Mock()
    phone_field.is_displayed.return_value = True
    phone_field.get_attribute.return_value = displayed
    scope = Mock()
    scope.find_elements.return_value = [phone_field]
    if matches:
        login._confirm_sms_phone(scope, SETTINGS.phone)
    else:
        with pytest.raises(otp.OtpError, match="手机号与任务手机号不符"):
            login._confirm_sms_phone(scope, SETTINGS.phone)
    phone_field.send_keys.assert_not_called()


def test_starts_sms_only_after_password_is_submitted(monkeypatch):
    browser = LoginPage(after_password="sms", masked_phone="138****8000")

    def fetch(phone, deadline, *, send, is_active, submitted_at):
        assert phone == SETTINGS.phone
        assert browser.calls[-1] == "password submit"
        assert is_active()
        assert send(deadline)
        return "123456"

    monkeypatch.setattr(login, "get_sms_code", fetch)
    assert login.ensure_logged_in(browser, SETTINGS, 120) == "示例店铺"
    assert browser.calls[-3:] == ["send sms", ("sms code", "123456"), "confirm sms"]


def test_security_challenge_waits_until_manual_completion(monkeypatch, capsys):
    browser = LoginPage(after_password="captcha")

    def captcha(page):
        if page.state != "captcha":
            return False
        if "human verification" not in page.calls:
            page.calls.append("human verification")
            return True
        page.state = "sms"
        return False

    def fetch(_phone, deadline, *, send, is_active, submitted_at):
        assert browser.calls[-2:] == ["password submit", "human verification"]
        assert is_active()
        assert send(deadline)
        return "123456"

    monkeypatch.setattr(login, "_captcha_visible", captcha)
    monkeypatch.setattr(login, "get_sms_code", fetch)
    assert login.ensure_logged_in(browser, SETTINGS, 120) == "示例店铺"
    assert "请在拼多多浏览器窗口完成安全验证" in capsys.readouterr().out


@pytest.mark.parametrize("state", ["untrusted", "rejected"])
def test_password_rejection_and_untrusted_page_do_not_request_sms(monkeypatch, state):
    browser = LoginPage(after_password=state, initial=state if state == "untrusted" else "scan")
    fetch = Mock()
    monkeypatch.setattr(login, "get_sms_code", fetch)
    with pytest.raises(login.LoginError) as error:
        login.ensure_logged_in(browser, SETTINGS, 120)
    assert error.value.code == ("LOGIN_TIMEOUT" if state == "untrusted" else "LOGIN_PASSWORD_REJECTED")
    fetch.assert_not_called()
    if state == "untrusted":
        assert browser.calls == []


def test_reuses_session_and_rejects_wrong_shop():
    browser = LoginPage(initial="shop")
    assert login.ensure_logged_in(browser, SETTINGS, 120) == "示例店铺"
    with pytest.raises(login.LoginError) as error:
        login.ensure_logged_in(browser, login.LoginSettings(shop="其他店铺"), 120)
    assert error.value.code == "LOGIN_SHOP_MISMATCH"
    assert browser.calls == []


def test_masked_phone_mismatch_does_not_send_or_consume_sms(monkeypatch, capsys):
    browser = LoginPage(after_password="sms", masked_phone="138****8001")
    fetch = Mock()
    monkeypatch.setattr(login, "get_sms_code", fetch)
    with pytest.raises(login.LoginError, match="登录超时"):
        login.ensure_logged_in(browser, SETTINGS, 120)
    fetch.assert_not_called()
    assert "手机号与任务手机号不符" in capsys.readouterr().out


def test_settings_are_paired_and_profile_is_account_specific(monkeypatch):
    monkeypatch.setenv("PDD_LOGIN_ACCOUNT", "agent-account")
    monkeypatch.setenv("PDD_LOGIN_PASSWORD", "agent-password")
    agent = login.LoginSettings.from_input({})
    supplied = login.LoginSettings.from_input({
        "loginAccount": "task-account", "loginPassword": " task-password ",
        "loginPhone": "+8613800138000", "shopName": " 示例店铺 ",
    })
    assert agent.account == "agent-account"
    assert supplied.password == " task-password "
    assert supplied.phone == "13800138000"
    assert supplied.shop == "示例店铺"
    assert agent.profile_name() != supplied.profile_name()
    assert "task-account" not in supplied.profile_name()
    assert "task-password" not in repr(supplied)
    with pytest.raises(ValueError, match="成对填写"):
        login.LoginSettings.from_input({"loginAccount": "task-account"})


def test_failed_login_writes_specific_result_code(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("pdd_legacy_login_entry", ROOT / "src" / "main.py")
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    source = tmp_path / "products.xlsx"
    source.touch()
    inputs = tmp_path / "inputs.json"
    inputs.write_text(entry.json.dumps({"excelPath": str(source)}), encoding="utf-8")
    flow = Mock()
    flow.start.side_effect = login.LoginError("LOGIN_TIMEOUT", "等待拼多多商家后台登录超时")
    monkeypatch.setattr(entry, "PddSale", Mock(return_value=flow))
    monkeypatch.setattr(entry.os, "chdir", Mock())
    output = tmp_path / "result.json"
    assert entry.main(["--input", str(inputs), "--output", str(output)]) == 1
    assert entry.json.loads(output.read_text(encoding="utf-8"))["errorCode"] == "LOGIN_TIMEOUT"
    flow.browser.quit.assert_called_once()


@pytest.mark.parametrize("already_sent", [False, True])
def test_otp_reserves_the_channel_and_reads_only_current_messages(monkeypatch, already_sent):
    monkeypatch.setenv("PDD_OTP_BASE_URL", "https://otp.example.test")
    api = "https://otp.example.test/api/v1/otp"
    queue = api + "/queues/pdd"
    session = api + "/sessions/test-session"
    now = datetime.now(timezone.utc)
    submitted_at = now - timedelta(seconds=2)
    calls = []
    send_calls = []

    def item(message_id, channel, enqueued, expires, content):
        return {"messageId": message_id, "channelId": channel, "status": "AVAILABLE",
                "enqueuedAt": enqueued.isoformat(), "expiresAt": expires.isoformat(), "content": content}

    def request(_client, method, url, **kwargs):
        calls.append((method, url))
        if url == api + "/queues":
            return 200, {"items": [{"queueId": "pdd", "status": "ACTIVE"}]}
        if url == queue + "/channels":
            return 200, {"items": [
                {"channelId": "other", "phoneNumber": SETTINGS.phone, "keywordPatterns": ["验证码"]},
                {"channelId": "pdd", "phoneNumber": f"+86{SETTINGS.phone}", "keywordPatterns": ["拼多多"]},
            ]}
        if url == api + "/sessions":
            assert kwargs["json"]["channelId"] == "pdd"
            return 201, {"sessionId": "test-session"}
        if url == session + "/code":
            return (200, {"content": "【拼多多】验证码123456"}) if send_calls else (408, {})
        if url == queue + "/messages":
            if not already_sent:
                return 200, {"items": []}
            future = now + timedelta(minutes=1)
            return 200, {"items": [
                item("old", "pdd", submitted_at - timedelta(seconds=1), future, "验证码222222"),
                item("wrong-channel", "other", now, future, "验证码333333"),
                item("expired", "pdd", now, now, "验证码444444"),
                item("current", "pdd", now, future, "验证码123456"),
            ]}
        if url == api + "/messages/current/consume":
            return 200, {}
        if method == "DELETE" and url == session:
            return 204, {}
        pytest.fail(f"Unexpected OTP request {method} {url}")

    def send(_deadline):
        assert ("POST", api + "/sessions") in calls
        send_calls.append(True)
        return True

    monkeypatch.setattr(otp, "_request", request)
    monkeypatch.setattr(otp, "time", Mock(monotonic=time.monotonic, sleep=Mock()))
    assert otp.get_sms_code(SETTINGS.phone, time.monotonic() + 30, send=send,
                            is_active=lambda: True, submitted_at=submitted_at) == "123456"
    assert len(send_calls) == (0 if already_sent else 1)
    assert (("POST", api + "/messages/current/consume") in calls) == already_sent
    assert calls[-1] == ("DELETE", session)


def test_sms_form_without_send_button_keeps_polling_until_message_arrives(monkeypatch):
    browser = LoginPage(after_password="sms", masked_phone="138****8000")
    browser.sms_send.is_displayed.return_value = False
    queue = "https://otp.example.test/api/v1/otp/queues/pdd"
    queued_reads = []
    arrived = None
    clock = time.monotonic()

    def advance(seconds):
        nonlocal clock
        clock += seconds

    def request(_client, method, url, **kwargs):
        nonlocal arrived
        if method == "POST" and url.endswith("/sessions"):
            return 201, {"sessionId": "test-session"}
        if method == "GET" and url.endswith("/code"):
            return 408, {}
        if method == "GET" and url == queue + "/messages":
            queued_reads.append(url)
            if len(queued_reads) == 1:
                arrived = datetime.now(timezone.utc)
                return 200, {"items": []}
            return 200, {"items": [{
                "messageId": "current", "channelId": "pdd", "status": "AVAILABLE",
                "enqueuedAt": arrived.isoformat(),
                "expiresAt": (arrived + timedelta(minutes=5)).isoformat(),
                "content": "【拼多多】验证码654321",
            }]}
        if method == "POST" and url.endswith("/messages/current/consume"):
            return 200, {}
        if method == "DELETE" and url.endswith("/sessions/test-session"):
            return 204, {}
        pytest.fail(f"Unexpected OTP request {method} {url}")

    monkeypatch.setattr(otp, "_find_channel", Mock(return_value=(queue, "pdd")))
    monkeypatch.setattr(otp, "_request", request)
    monkeypatch.setattr(otp, "time", Mock(monotonic=lambda: clock, sleep=advance))
    assert login.ensure_logged_in(browser, SETTINGS, 120) == "示例店铺"
    assert len(queued_reads) == 2
    browser.sms_send.click.assert_not_called()
    assert browser.calls[-2:] == [("sms code", "654321"), "confirm sms"]


def test_otp_base_url_falls_back_to_the_same_default_as_kuaishou(monkeypatch):
    for name in ("PDD_OTP_BASE_URL", "RPA_CENTER_URL", "RPA_PLATFORM_API"):
        monkeypatch.delenv(name, raising=False)
    assert otp._base_url() == "http://rpa-platform-api.dev.jianke.com"
    monkeypatch.setenv("RPA_CENTER_URL", "https://center.example.test/")
    assert otp._base_url() == "https://center.example.test"
    monkeypatch.setenv("PDD_OTP_BASE_URL", "https://pdd-otp.example.test/")
    assert otp._base_url() == "https://pdd-otp.example.test"


def test_busy_otp_session_scans_the_current_queue_without_triggering_send(monkeypatch):
    monkeypatch.delenv("PDD_OTP_BASE_URL", raising=False)
    monkeypatch.delenv("RPA_CENTER_URL", raising=False)
    monkeypatch.delenv("RPA_PLATFORM_API", raising=False)
    api = otp.DEFAULT_OTP_BASE_URL + "/api/v1/otp"
    queue = api + "/queues/pdd"
    submitted_at = datetime.now(timezone.utc) - timedelta(seconds=2)
    now = datetime.now(timezone.utc)
    calls = []

    def request(_client, method, url, **kwargs):
        calls.append((method, url))
        if url == api + "/sessions":
            return 409, {"code": "PHONE_BUSY"}
        if url == queue + "/messages":
            return 200, {"items": [{
                "messageId": "current",
                "channelId": "pdd",
                "status": "AVAILABLE",
                "enqueuedAt": now.isoformat(),
                "expiresAt": (now + timedelta(minutes=1)).isoformat(),
                "content": "【拼多多】验证码654321",
            }]}
        if url == api + "/messages/current/consume":
            return 200, {}
        pytest.fail(f"Unexpected OTP request {method} {url}")

    send = Mock(side_effect=AssertionError("A busy session must not trigger a new SMS"))
    monkeypatch.setattr(otp, "_find_channel", Mock(return_value=(queue, "pdd")))
    monkeypatch.setattr(otp, "_request", request)
    assert otp.get_sms_code(
        SETTINGS.phone,
        time.monotonic() + 20,
        send=send,
        is_active=lambda: True,
        submitted_at=submitted_at,
    ) == "654321"
    send.assert_not_called()
    assert ("POST", api + "/sessions") in calls
    assert ("POST", api + "/messages/current/consume") in calls


def test_reserved_otp_session_is_closed_when_sending_fails(monkeypatch):
    monkeypatch.setenv("PDD_OTP_BASE_URL", "https://otp.example.test")
    monkeypatch.setattr(otp, "_find_channel", Mock(return_value=("queue", "channel")))
    request = Mock(side_effect=[(201, {"sessionId": "session"}), (408, {}), (200, {"items": []}), (204, {})])
    monkeypatch.setattr(otp, "_request", request)
    with pytest.raises(RuntimeError, match="send failed"):
        otp.get_sms_code(
            SETTINGS.phone, time.monotonic() + 30, send=Mock(side_effect=RuntimeError("send failed")),
            is_active=lambda: True, submitted_at=datetime.now(timezone.utc),
        )
    assert request.call_args.args[1] == "DELETE"

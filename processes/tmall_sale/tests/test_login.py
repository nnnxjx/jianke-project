import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def login(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "src"))
    from modules import login

    return login


def test_settings_use_task_values_and_isolate_profiles(login, monkeypatch):
    monkeypatch.setenv("TMALL_LOGIN_PHONE", "13900139000")
    monkeypatch.setenv("TMALL_OTP_CHANNEL_ID", "default-channel")
    config = {"shopName": "旗舰店", "loginPhone": "13800138000", "otpChannelId": "shop-channel"}
    settings = login.LoginSettings.from_input(config)
    assert (settings.phone, settings.channel_id, settings.wait_seconds) == ("13800138000", "shop-channel", 300)
    assert settings.profile_name == login.LoginSettings.from_input(config).profile_name
    assert settings.profile_name != login.LoginSettings.from_input({"shopName": "旗舰店"}).profile_name
    assert settings.profile_name != login.LoginSettings.from_input({**config, "shopName": "另一店"}).profile_name
    assert login.LoginSettings().profile_name is None


def test_mobile_with_country_code_uses_the_same_number_and_profile(login):
    config = {"shopName": "旗舰店", "loginPhone": "13800138000"}
    local = login.LoginSettings.from_input(config)
    international = login.LoginSettings.from_input({**config, "loginPhone": "+8613800138000"})
    assert international.phone == local.phone == "13800138000"
    assert international.profile_name == local.profile_name


@pytest.mark.parametrize("phone", ["+86138001380001", "+8513800138000", "+86"])
def test_mobile_rejects_invalid_length_or_country_code(login, phone):
    with pytest.raises(login.LoginError) as error:
        login.LoginSettings.from_input({"loginPhone": phone})
    assert error.value.code == "LOGIN_CONFIG_INVALID"


def test_workbench_reuses_session_without_requesting_sms(login):
    browser = Mock(current_url=login.WORKBENCH_URL)
    browser.find_elements.side_effect = lambda by, value: [Mock()] if value == "icestark-container" else []
    trace = Mock()

    login.ensure_logged_in(browser, login.LoginSettings(account="seller", password="fixture-password"), trace)

    browser.get.assert_called_once_with(login.WORKBENCH_URL)
    trace.assert_called_once_with("复用千牛登录态")


def test_no_credentials_waits_for_manual_login(login, monkeypatch):
    browser = Mock()
    monkeypatch.setattr(login, "_workbench_ready", Mock(side_effect=[False, True]))
    trace = Mock()

    login.ensure_logged_in(browser, login.LoginSettings(), trace)

    trace.assert_called_once_with("等待人工登录千牛")


@pytest.mark.parametrize("frame_origin, found", [
    ("https://havanalogin.taobao.com", True),
    ("https://havanalogin.taobao.com.example.invalid", False),
])
def test_password_form_in_official_seller_login_frame(login, frame_origin, found):
    browser = Mock(current_url="https://loginmyseller.taobao.com/")
    frame, form, account, password = (Mock() for _ in range(4))
    frame.get_attribute.return_value = "https://havanalogin.taobao.com/mini_login.htm"
    password.find_element.return_value = form
    form.find_elements.side_effect = lambda by, value: [account] if value == login.ACCOUNT else []
    browser.execute_script.return_value = frame_origin + "/mini_login.htm"
    inside = False

    def change_context(value):
        nonlocal inside
        inside = value

    def find_elements(by, value):
        if inside and value == login.PASSWORD:
            return [password]
        if not inside and value == "iframe":
            return [frame]
        return []

    browser.switch_to.default_content.side_effect = lambda: change_context(False)
    browser.switch_to.frame.side_effect = lambda selected: change_context(selected is frame)
    browser.find_elements.side_effect = find_elements

    controls = login._in_login_page(browser, login._password_controls)
    assert controls == ((form, account, password) if found else False)


@pytest.mark.parametrize("outcome", ["direct", "sms", "sms-auto", "rejected"])
@pytest.mark.parametrize("login_url", [
    "https://login.taobao.com/member/login.jhtml",
    "https://loginmyseller.taobao.com/",
])
def test_password_is_submitted_before_any_sms_action(login, monkeypatch, outcome, login_url):
    monkeypatch.setenv("TMALL_OTP_BASE_URL", "https://otp.example.test")
    browser = Mock(current_url=login_url)
    events = []
    account, password, login_button, login_form = (Mock() for _ in range(4))
    cue, code, send, verify, challenge = (Mock() for _ in range(5))
    password.find_element.return_value = login_form
    cue.find_element.return_value = challenge
    login_form.find_elements.side_effect = lambda by, value: [{
        login.ACCOUNT: account, login.LOGIN_SUBMIT: login_button,
    }[value]]
    challenge_controls = {login.CODE: code, login.SEND: send, login.VERIFY_SUBMIT: verify}
    if outcome == "sms-auto":
        challenge_controls[login.SMS_SENT] = Mock()
    challenge.find_elements.side_effect = lambda by, value: [challenge_controls[value]] if value in challenge_controls else []
    state = "password"

    def find_elements(by, value):
        controls = {
            "password": {login.PASSWORD: password, login.SMS_TAB: Mock()},
            "rejected": {login.LOGIN_ERROR: Mock(), login.SMS_TAB: Mock()},
            "sms": {login.VERIFY_CUE: cue},
            "sms-auto": {login.VERIFY_CUE: cue},
            "direct": {"icestark-container": Mock()},
        }[state]
        return [controls[value]] if value in controls else []

    browser.find_elements.side_effect = find_elements
    account.send_keys.side_effect = lambda value: events.append("account")
    password.send_keys.side_effect = lambda value: events.append("password")
    send.click.side_effect = lambda: events.append("send")
    code.send_keys.side_effect = lambda value: events.append("code")

    def finish():
        nonlocal state
        state = "direct"
        events.append("verify")
        browser.current_url = login.WORKBENCH_URL

    def submit_password():
        nonlocal state
        events.append("login")
        state = outcome
        if outcome == "direct":
            browser.current_url = login.WORKBENCH_URL

    login_button.click.side_effect = submit_password
    verify.click.side_effect = finish

    def request(session, method, url, **kwargs):
        events.append(method)
        if method == "POST":
            assert kwargs["json"]["channelId"] == "shop-channel"
            return 201, {"sessionId": "session-1"}
        assert url.endswith("/session-1/code")
        return 200, {"content": "【淘宝】验证码 123456"}

    monkeypatch.setattr(login, "_otp_request", request)
    trace = Mock()
    settings = login.LoginSettings(account="seller", password="fixture-password", channel_id="shop-channel")
    if outcome == "rejected":
        with pytest.raises(login.LoginError) as error:
            login.ensure_logged_in(browser, settings, trace)
        assert error.value.code == "LOGIN_CREDENTIALS_REJECTED"
    else:
        login.ensure_logged_in(browser, settings, trace)
    expected = ["account", "password", "login"]
    if outcome.startswith("sms"):
        expected.append("POST")
        if outcome == "sms":
            expected.append("send")
        expected += ["GET", "code", "verify"]
        code.send_keys.assert_called_once_with("123456")
    assert events == expected
    assert "fixture-password" not in str(trace.mock_calls)
    assert "123456" not in str(trace.mock_calls)


@pytest.mark.parametrize("outcome", ["found", "ambiguous", "missing"])
def test_auto_resolves_sms_channel_by_phone_and_brand(login, monkeypatch, outcome):
    monkeypatch.setenv("TMALL_OTP_BASE_URL", "https://otp.example.test")
    channels = [
        {"channelId": "different-phone", "phoneNumber": "13900139000", "keywordPatterns": ["天猫"]},
        {"channelId": "kuaishou", "phoneNumber": "+8613800138000", "keywordPatterns": ["快手"]},
        {"channelId": "generic", "phoneNumber": "13800138000", "keywordPatterns": ["验证码"]},
    ]
    if outcome != "missing":
        channels.append({"channelId": "tmall", "phoneNumber": "+86 138-0013-8000", "keywordPatterns": ["淘宝"]})
    if outcome == "ambiguous":
        channels.append({"channelId": "workbench", "phoneNumber": "13800138000", "senderPattern": "千牛"})
    send = Mock()

    def request(session, method, url, **kwargs):
        if url.endswith("/queues"):
            return 200, {"items": [{"queueId": "shared"}]}
        if url.endswith("/queues/shared/channels"):
            return 200, {"items": channels}
        if url.endswith("/sessions"):
            assert method == "POST"
            assert kwargs["json"]["channelId"] == "tmall"
            send.assert_not_called()
            return 201, {"sessionId": "new-session"}
        assert method == "GET" and url.endswith("/new-session/code")
        send.assert_called_once()
        return 200, {"content": "【淘宝】验证码 657321"}

    monkeypatch.setattr(login, "_otp_request", request)
    settings = login.LoginSettings(phone="13800138000")
    if outcome == "found":
        assert login._send_and_fetch_code(settings, send, Mock()) == "657321"
    else:
        with pytest.raises(login.LoginError) as error:
            login._send_and_fetch_code(settings, send, Mock())
        assert error.value.code == f"LOGIN_OTP_CHANNEL_{outcome.upper()}"
        send.assert_not_called()


def test_queue_fallback_uses_only_consumed_current_attempt_code(login, monkeypatch):
    monkeypatch.setenv("TMALL_OTP_BASE_URL", "https://otp.example.test")
    now = datetime.now(timezone.utc)
    attempt_started = now - timedelta(seconds=10)
    consume_attempts = []

    def message(message_id, code, *, channel="tmall", received=-5, ttl=60, status="AVAILABLE"):
        return {
            "messageId": message_id,
            "channelId": channel,
            "status": status,
            "enqueuedAt": (now + timedelta(seconds=received)).isoformat(),
            "expiresAt": (now + timedelta(seconds=ttl)).isoformat(),
            "content": f"【淘宝】验证码 {code}",
        }

    messages = [
        message("other-channel", "111111", channel="kuaishou"),
        message("old", "222222", received=-25),
        message("expired", "333333", ttl=-1),
        message("unavailable", "444444", status="CONSUMED"),
        message("raced", "555555", received=-2),
        message("current", "666666"),
    ]

    def request(session, method, url, **kwargs):
        if method == "DELETE":
            assert url.endswith("/new-session")
            return 204, {}
        if url.endswith("/sessions"):
            return 201, {"sessionId": "new-session"}
        if url.endswith("/new-session/code"):
            return 408, {}
        if url.endswith("/queues"):
            return 200, {"items": [{"queueId": "shared"}]}
        if url.endswith("/queues/shared/channels"):
            return 200, {"items": [{"channelId": "tmall"}]}
        if url.endswith("/queues/shared/messages"):
            assert kwargs["params"] == {"page": 1, "pageSize": 50}
            return 200, {"items": messages}
        assert method == "POST" and url.endswith("/consume")
        message_id = url.split("/")[-2]
        consume_attempts.append(message_id)
        return (200, {}) if message_id == "current" else (409, {"code": "OTP_ALREADY_CONSUMED"})

    monkeypatch.setattr(login, "_otp_request", request)
    send = Mock()
    settings = login.LoginSettings(channel_id="tmall")
    assert login._send_and_fetch_code(settings, send, Mock(), sent_after=attempt_started) == "666666"
    assert consume_attempts == ["raced", "current"]
    send.assert_not_called()


def test_local_credentials_use_the_existing_task_input(login):
    settings = login.LoginSettings.from_runtime({"loginAccount": " seller ", "loginPassword": " secret value "})
    assert settings.account == "seller"
    assert settings.password == " secret value "
    assert " secret value " not in repr(settings)


def managed_shop_files(monkeypatch, tmp_path, context):
    spec_path = tmp_path / "browser.json"
    spec_path.write_text(json.dumps({
        "managedProfile": True, "profileId": "01KAAAAAAA0000000000000000",
        "originType": "003", "shopName": "目标店", "platform": "tmall",
        "browserType": "sincerely", "generation": 1, "environmentRevision": 1,
        "serviceScope": "https://center.example.test",
    }), encoding="utf-8")
    monkeypatch.setenv("RPA_EXECUTION_SOURCE", "platform")
    monkeypatch.setenv("RPA_BROWSER_SPEC_FILE", str(spec_path))
    login_path = tmp_path / "shop-login.json"
    login_path.write_text(json.dumps({"configured": True, "originType": "003", **context}), encoding="utf-8")
    monkeypatch.setenv("RPA_SHOP_LOGIN_FILE", str(login_path))
    return login_path


def test_managed_task_fills_and_submits_the_selected_shops_password(login, monkeypatch, tmp_path, capsys):
    login_path = managed_shop_files(monkeypatch, tmp_path, {
        "loginMethod": "PASSWORD", "loginAccount": "shop-seller", "password": "shop-fixture-password",
    })
    main = runpy.run_path(str(Path(__file__).resolve().parents[1] / "src/main.py"))["main"]
    browser = Mock(current_url="https://loginmyseller.taobao.com/")
    account, password, submit, form = (Mock() for _ in range(4))
    password.find_element.return_value = form
    form.find_elements.side_effect = lambda by, value: [{
        login.ACCOUNT: account, login.LOGIN_SUBMIT: submit,
    }[value]]
    browser.find_elements.side_effect = lambda by, value: (
        [Mock()] if browser.current_url == login.WORKBENCH_URL and value == "icestark-container"
        else [password] if browser.current_url != login.WORKBENCH_URL and value == login.PASSWORD
        else []
    )

    def enter_workbench():
        browser.current_url = login.WORKBENCH_URL

    submit.click.side_effect = enter_workbench
    start_browser = Mock(return_value=browser)
    read_shop = Mock(return_value="目标店")
    monkeypatch.setattr(login.profiles, "start_selenium", start_browser)
    monkeypatch.setitem(main.__globals__, "read_shop_name", read_shop)
    output = tmp_path / "result.json"

    assert main(["--login-only", "--output", str(output)]) == 0
    account.send_keys.assert_called_once_with("shop-seller")
    password.send_keys.assert_called_once_with("shop-fixture-password")
    submit.click.assert_called_once()
    read_shop.assert_called_once_with(browser, "tmall", timeout=30)
    start_browser.assert_called_once()
    assert not login_path.exists()
    assert "shop-fixture-password" not in capsys.readouterr().out
    assert "shop-fixture-password" not in output.read_text(encoding="utf-8")
    assert json.loads(output.read_text(encoding="utf-8"))["status"] == "SUCCEEDED"


def test_managed_manual_login_uses_only_the_selected_shop(login, monkeypatch, tmp_path):
    login_path = managed_shop_files(monkeypatch, tmp_path, {
        "loginMethod": "MANUAL", "loginAccount": "old-account", "password": "old-password",
    })
    monkeypatch.setenv("TMALL_LOGIN_PHONE", "13900139000")
    monkeypatch.setenv("TMALL_OTP_CHANNEL_ID", "local-channel")
    settings = login.LoginSettings.from_runtime({
        "shopName": "其他店", "loginAccount": "task-user", "loginPassword": "task-password",
    })
    assert settings == login.LoginSettings(shop_name="目标店")
    assert not login_path.exists()


def test_managed_credentials_for_another_shop_are_rejected(login, monkeypatch, tmp_path):
    login_path = managed_shop_files(monkeypatch, tmp_path, {
        "originType": "010", "loginMethod": "PASSWORD", "loginAccount": "seller", "password": "secret",
    })
    with pytest.raises(login.LoginError) as error:
        login.LoginSettings.from_runtime({})
    assert error.value.code == "SHOP_LOGIN_CONTEXT_INVALID"
    assert not login_path.exists()


def test_platform_requires_a_selected_shop(login, monkeypatch):
    monkeypatch.setenv("RPA_EXECUTION_SOURCE", "platform")
    monkeypatch.delenv("RPA_BROWSER_SPEC_FILE", raising=False)
    with pytest.raises(login.LoginError) as error:
        login.LoginSettings.from_runtime({})
    assert error.value.code == "SHOP_CONTEXT_REQUIRED"


@pytest.mark.parametrize("values", [{"loginAccount": "seller"}, {"loginPassword": "fixture-secret"}])
def test_login_credentials_must_be_provided_together(login, values):
    with pytest.raises(login.LoginError) as error:
        login.LoginSettings.from_input(values)
    assert error.value.code == "LOGIN_CONFIG_INVALID"


@pytest.mark.parametrize("busy", [False, True])
def test_otp_closes_on_manual_challenge_and_never_sends_when_busy(login, monkeypatch, busy):
    monkeypatch.setenv("TMALL_OTP_BASE_URL", "https://otp.example.test")
    calls = []

    def request(session, method, url, **kwargs):
        calls.append(method)
        if method == "POST":
            return (409, {"code": "PHONE_BUSY"}) if busy else (201, {"sessionId": "session-1"})
        assert method == "DELETE"
        return 204, {}

    monkeypatch.setattr(login, "_otp_request", request)
    send = Mock()
    challenge = Mock(side_effect=login.ManualLogin("请完成安全验证"))
    settings = login.LoginSettings(phone="13800138000", channel_id="shop-channel")
    with pytest.raises(login.LoginError if busy else login.ManualLogin) as error:
        login._send_and_fetch_code(settings, send, challenge)
    if busy:
        assert error.value.code == "LOGIN_OTP_BUSY"
        send.assert_not_called()
        assert calls == ["POST"]
    else:
        send.assert_called_once()
        assert calls == ["POST", "DELETE"]


def test_wrong_shop_fails_before_listing(login, monkeypatch, tmp_path):
    root = Path(__file__).resolve().parents[1]
    main = runpy.run_path(str(root / "src/main.py"))["main"]
    excel = tmp_path / "products.xlsx"
    excel.touch()
    config = tmp_path / "input.json"
    config.write_text(json.dumps({"excelPath": str(excel), "shopName": "目标店"}), encoding="utf-8")
    output = tmp_path / "result.json"
    browser = Mock()
    read_products = Mock(side_effect=AssertionError("wrong shop must stop before reading products"))
    namespace = main.__globals__
    monkeypatch.setitem(namespace, "undriver_detection", Mock(return_value=browser))
    monkeypatch.setitem(namespace, "ensure_logged_in", Mock())
    monkeypatch.setitem(namespace, "read_shop_name", Mock(return_value="其他店"))
    monkeypatch.setitem(namespace, "base", SimpleNamespace(readFiles=read_products))

    assert main(["--input", str(config), "--output", str(output)]) == 1
    result = json.loads(output.read_text(encoding="utf-8"))
    assert (result["status"], result["errorCode"], result["items"]) == ("FAILED", "SHOP_MISMATCH", [])
    read_products.assert_not_called()
    browser.quit.assert_called_once()


def test_login_only_uses_the_same_entrypoint_without_excel(login, monkeypatch, tmp_path):
    root = Path(__file__).resolve().parents[1]
    main = runpy.run_path(str(root / "src/main.py"))["main"]
    config = tmp_path / "input.json"
    config.write_text(json.dumps({
        "loginAccount": "seller", "loginPassword": "fixture-secret", "otpChannelId": "shop-channel",
    }), encoding="utf-8")
    output = tmp_path / "result.json"
    browser = Mock()
    authenticate = Mock()
    namespace = main.__globals__
    monkeypatch.setitem(namespace, "undriver_detection", Mock(return_value=browser))
    monkeypatch.setitem(namespace, "ensure_logged_in", authenticate)

    assert main(["--login-only", "--input", str(config), "--output", str(output)]) == 0
    assert authenticate.call_args.args[:2] == (
        browser, login.LoginSettings(account="seller", password="fixture-secret", channel_id="shop-channel"),
    )
    result = json.loads(output.read_text(encoding="utf-8"))
    assert (result["status"], result["items"]) == ("SUCCEEDED", [])
    browser.quit.assert_called_once()

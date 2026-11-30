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


def test_extract_code_prefers_semantic_key():
    assert login_module.extract_sms_code({"verificationCode": "123456"}) == "123456"
    assert login_module.extract_sms_code({"smsCode": "8642"}) == "8642"


def test_extract_code_ignores_business_code_when_data_present():
    payload = {"code": 1000, "data": {"code": "654321"}}
    assert login_module.extract_sms_code(payload) == "654321"


def test_extract_code_from_message_text():
    assert login_module.extract_sms_code({"message": "验证码 3355，请勿泄露"}) == "3355"


def test_extract_code_raises_on_empty_payload():
    with pytest.raises(login_module.LoginError) as info:
        login_module.extract_sms_code({"code": 0, "message": "还没收到短信"})
    assert info.value.code == "LOGIN_SMS_CODE_NOT_FOUND"


def test_static_code_provider(monkeypatch):
    monkeypatch.setenv("KS_SMS_CODE", "246810")
    assert login_module.SmsCodeProvider().fetch("18600000000") == "246810"


def test_code_provider_requires_phone_or_channel(monkeypatch):
    for name in ("KS_SMS_CODE", "KS_SMS_CODE_URL", "KS_OTP_CHANNEL_ID", "KS_OTP_PHONE"):
        monkeypatch.delenv(name, raising=False)
    assert login_module.SmsCodeProvider._configured("") is False
    assert login_module.SmsCodeProvider._configured("18600000000") is True


def test_otp_base_falls_back_to_default(monkeypatch):
    for name in ("KS_OTP_BASE_URL", "RPA_CENTER_URL", "RPA_PLATFORM_API"):
        monkeypatch.delenv(name, raising=False)
    assert login_module._otp_base_url() == login_module.DEFAULT_OTP_BASE_URL


def test_otp_base_prefers_env(monkeypatch):
    monkeypatch.setenv("KS_OTP_BASE_URL", "http://otp.local/")
    assert login_module._otp_base_url() == "http://otp.local"


def test_logged_in_session_skips_login(monkeypatch):
    monkeypatch.setenv("KS_LOGIN_PHONE", "18600000000")
    browser = FakeBrowser([FakeElement("商品管理")])
    login_module.ensure_logged_in(browser, wait_seconds=1)
    assert browser.visited == [login_module.LOGIN_ENTRY_URL]


def test_login_surface_detects_login_host():
    browser = FakeBrowser([], url="https://login.kwaixiaodian.com/?biz=zone")
    assert login_module._login_surface_present(browser)
    assert not login_module.is_logged_in(browser)


def test_send_code_button_accepts_send_wording():
    element = FakeElement("发送验证码")
    browser = FakeBrowser([element])
    login_module._click_send_code(browser, timeout=3)
    assert element.clicked == 1


def test_send_code_button_accepts_get_wording():
    element = FakeElement("获取验证码")
    browser = FakeBrowser([element])
    login_module._click_send_code(browser, timeout=3)
    assert element.clicked == 1


def test_send_code_button_ignores_voice_code():
    element = FakeElement("获取语音验证码")
    browser = FakeBrowser([element])
    with pytest.raises(login_module.LoginError) as info:
        login_module._click_send_code(browser, timeout=1)
    assert info.value.code == "LOGIN_ELEMENT_NOT_FOUND"
    assert element.clicked == 0


def test_normalize_phone_to_e164():
    assert login_module._normalize_phone("13800138000") == "+8613800138000"
    assert login_module._normalize_phone("+86 138-0013-8000") == "+8613800138000"
    assert login_module._normalize_phone("") == ""


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        return self._payload


def _fake_otp_api(monkeypatch, channels):
    queues = {"items": [{"queueId": "q1", "queueName": "卡1-抖音"}]}

    def fake_get(url, **_kwargs):
        if url.endswith("/api/v1/otp/queues"):
            return FakeResponse(queues)
        return FakeResponse({"items": channels})

    monkeypatch.setattr(login_module.requests, "get", fake_get)


def test_resolve_channel_prefers_kuaishou_keyword(monkeypatch):
    _fake_otp_api(
        monkeypatch,
        [
            {"channelId": "ch-jd", "phoneNumber": "+8613800138000", "keywordPatterns": ["抖店"]},
            {"channelId": "ch-ks", "phoneNumber": "+8613800138000", "keywordPatterns": ["快手", "验证码"]},
            {"channelId": "ch-other", "phoneNumber": "+8613900000000", "keywordPatterns": ["快手"]},
        ],
    )
    channel_id, queue_id = login_module._resolve_otp_channel("http://api.local", "13800138000")
    assert channel_id == "ch-ks"
    assert queue_id == "q1"


def test_resolve_channel_raises_without_kuaishou_channel(monkeypatch):
    _fake_otp_api(
        monkeypatch,
        [{"channelId": "ch-jd", "phoneNumber": "+8613800138000", "keywordPatterns": ["抖店"]}],
    )
    with pytest.raises(login_module.LoginError) as info:
        login_module._resolve_otp_channel("http://api.local", "13800138000")
    assert info.value.code == "LOGIN_OTP_CHANNEL_MISSING"


def test_phone_and_code_inputs_are_filled(monkeypatch):
    phone_input = FakeElement()
    code_input = FakeElement()
    browser = FakeBrowser(
        [
            FakeElement("我是员工"),
            FakeElement("短信登录"),
            FakeElement("发送验证码"),
            FakeElement("快手商家账号登录"),
        ],
        url="https://login.kwaixiaodian.com/?biz=zone",
        inputs=[(phone_input, "请输入手机号"), (code_input, "请输入验证码")],
    )
    monkeypatch.setenv("KS_SMS_CODE", "135790")
    monkeypatch.setenv("KS_LOGIN_PHONE", "18600000000")

    def fake_wait_success(browser_, timeout):
        browser_.current_url = "https://s.kwaixiaodian.com/zone/store/create/guide"
        browser_.elements = [FakeElement("商品管理")]

    monkeypatch.setattr(login_module, "_wait_login_success", fake_wait_success)
    login_module.ensure_logged_in(browser, wait_seconds=5)
    assert phone_input.typed == [("18600000000",)]
    assert code_input.typed == [("135790",)]


def test_message_still_valid_filters_expired():
    future = "2099-01-01T00:00:00+00:00"
    past = "2020-01-01T00:00:00+00:00"
    assert login_module._message_still_valid({"expiresAt": future})
    assert not login_module._message_still_valid({"expiresAt": past})
    assert login_module._message_still_valid({})


def test_scan_queue_collects_earliest_reported_code(monkeypatch):
    """短信早于会话到达时，靠扫队列把码捞回来。"""
    messages = {
        "items": [
            {"messageId": "m-old", "channelId": "ch-ks", "status": "EXPIRED",
             "enqueuedAt": "2099-01-01T00:00:00+00:00", "expiresAt": "2000-01-01T00:00:00+00:00",
             "content": "【快手科技】111111快手验证码"},
            {"messageId": "m-new", "channelId": "ch-ks", "status": "AVAILABLE",
             "enqueuedAt": "2099-01-02T00:00:00+00:00", "expiresAt": "2099-01-03T00:00:00+00:00",
             "content": "【快手科技】222333快手验证码"},
            {"messageId": "m-other", "channelId": "ch-jd", "status": "AVAILABLE",
             "enqueuedAt": "2099-01-03T00:00:00+00:00", "expiresAt": "2099-01-04T00:00:00+00:00",
             "content": "【抖店】验证码999999"},
        ]
    }
    consumed = []

    def fake_get(url, **_kwargs):
        return FakeResponse(messages)

    def fake_post(url, **_kwargs):
        consumed.append(url)
        return FakeResponse({})

    monkeypatch.setattr(login_module.requests, "get", fake_get)
    monkeypatch.setattr(login_module.requests, "post", fake_post)
    provider = login_module.SmsCodeProvider()
    code = provider._scan_queue_code("http://api.local", "ch-ks", "q1")
    assert code == "222333"
    assert consumed == ["http://api.local/api/v1/otp/messages/m-new/consume"]


def test_raise_if_second_verification_reports_hint():
    browser = FakeBrowser([FakeElement("获取语音验证码")])
    with pytest.raises(login_module.SecondVerificationRequired) as info:
        login_module._raise_if_second_verification(browser)
    assert info.value.code == "LOGIN_SECOND_VERIFICATION"
    assert "语音验证码" in str(info.value)


def test_code_fetch_aborts_when_verification_modal_appears(monkeypatch):
    """等短信期间弹二次验证要立刻中断，不能干等到超时。"""
    monkeypatch.delenv("KS_SMS_CODE", raising=False)
    monkeypatch.setenv("KS_SMS_CODE_URL", "http://example.invalid/code")

    def abort():
        raise login_module.SecondVerificationRequired()

    provider = login_module.SmsCodeProvider(timeout=30, abort_check=abort)
    with pytest.raises(login_module.SecondVerificationRequired):
        provider.fetch("13800138000")


def test_login_role_defaults_to_staff(monkeypatch):
    monkeypatch.delenv("KS_LOGIN_ROLE", raising=False)
    assert login_module._resolve_role() == "staff"
    assert login_module.ROLE_TEXTS["staff"] == ("我是员工", "快手商家账号登录")


def test_login_role_can_switch_to_owner(monkeypatch):
    monkeypatch.setenv("KS_LOGIN_ROLE", "owner")
    assert login_module._resolve_role() == "owner"
    assert login_module.ROLE_TEXTS["owner"] == ("我是店主", "快手APP账号授权登录")


def test_login_role_unknown_falls_back_to_staff(monkeypatch):
    monkeypatch.setenv("KS_LOGIN_ROLE", "boss")
    assert login_module._resolve_role() == "staff"

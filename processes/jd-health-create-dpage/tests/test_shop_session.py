# -*- coding: utf-8 -*-
"""京东多店铺会话：目录命名、配置解析、缓存状态机与短信登录编排。

全部用假 Page，不启动浏览器、不访问网络。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from modules import accounts, login, otp  # noqa: E402


# --------------------------------------------------------------------- 目录命名
def test_profile_dir_is_ascii_phone_plus_hash(tmp_path):
    name = accounts.safe_dir_name("方舟健客大药房旗舰店", "13800138000")
    assert name.startswith("ks_") is False
    assert name == "jd_13800138000_" + accounts.shop_dir_key("方舟健客大药房旗舰店")
    assert name.isascii()


def test_shop_dir_key_stable_and_default():
    assert accounts.shop_dir_key("A店") == accounts.shop_dir_key(" A店 ")
    assert accounts.shop_dir_key("A店") != accounts.shop_dir_key("B店")
    assert len(accounts.shop_dir_key("A店")) == 8
    assert accounts.shop_dir_key("") == "default"


def test_safe_dir_name_without_phone_uses_nophone():
    assert accounts.safe_dir_name("健客京东店", "") == "jd_nophone_" + accounts.shop_dir_key("健客京东店")


def test_profile_root_override(monkeypatch, tmp_path):
    monkeypatch.setenv("RPA_JD_PROFILE_ROOT", str(tmp_path / "profiles"))
    assert accounts.profile_root() == str(tmp_path / "profiles")


def test_profile_root_defaults_under_local_appdata(monkeypatch):
    monkeypatch.delenv("RPA_JD_PROFILE_ROOT", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\tester\AppData\Local")
    assert accounts.profile_root().endswith("RpaJd\\profiles") or accounts.profile_root().endswith(
        "RpaJd/profiles"
    )


# --------------------------------------------------------------------- 配置解析
def _config(shops=None, default=None):
    return {"shops": shops or {}, "default": default, "source": "test"}


def test_resolve_shop_uses_configured_phone(tmp_path):
    config = _config({"健客京东店": {"phone": "138 0013 8000"}})
    profile = accounts.resolve_shop("健客京东店", config, root=str(tmp_path))
    assert profile.phone == "13800138000"
    assert profile.phone_masked == "138****8000"
    assert profile.profile_dir == str(
        tmp_path / ("jd_13800138000_" + accounts.shop_dir_key("健客京东店"))
    )


def test_resolve_shop_platform_phone_wins(tmp_path):
    config = _config({"健客京东店": {"phone": "13800138000"}})
    profile = accounts.resolve_shop("健客京东店", config, phone="13911112222", root=str(tmp_path))
    assert profile.phone == "13911112222"
    assert profile.profile_dir.endswith(accounts.shop_dir_key("健客京东店"))


def test_resolve_shop_rejects_unknown_shop(tmp_path):
    config = _config({"A店": {"phone": "13800138000"}})
    with pytest.raises(accounts.ShopConfigError) as info:
        accounts.resolve_shop("B店", config, root=str(tmp_path))
    assert info.value.code == "SHOP_NOT_CONFIGURED"


def test_resolve_shop_single_account_mode(tmp_path):
    profile = accounts.resolve_shop("", _config(), phone_fallback="13800138000", root=str(tmp_path))
    assert profile.shop_name == ""
    assert profile.profile_dir == str(tmp_path / "jd_13800138000_default")


def test_profile_lock_blocks_second_holder(tmp_path):
    directory = tmp_path / "jd_x"
    directory.mkdir()
    with accounts.profile_lock(str(directory)):
        with pytest.raises(accounts.ShopConfigError) as info:
            with accounts.profile_lock(str(directory)):
                pass
        assert info.value.code == "PROFILE_BUSY"


# --------------------------------------------------------------------- 状态机
class FakePage:
    def __init__(self, url="", shop="", login_visible=False, ele_map=None):
        self.url = url
        self.shop = shop
        self.login_visible = login_visible
        self.ele_map = ele_map or {}
        self.visited = []

    def get(self, url):
        self.visited.append(url)

    def ele(self, locator, timeout=1):
        if locator in self.ele_map:
            return self.ele_map[locator]
        return None


def test_detect_state_valid_same():
    page = FakePage()
    state = login.detect_shop_state(page, "健客京东店", read_shop=lambda: "健客京东店", timeout=0.5)
    assert state == login.STATE_VALID_SAME


def test_detect_state_valid_other():
    page = FakePage()
    state = login.detect_shop_state(page, "健客京东店", read_shop=lambda: "别的店", timeout=0.5)
    assert state == login.STATE_VALID_OTHER


def test_detect_state_expired_when_login_surface():
    page = FakePage(url="https://passport.shop.jd.com/login/index.action/jdm")
    state = login.detect_shop_state(page, "健客京东店", read_shop=lambda: "", timeout=0.5)
    assert state == login.STATE_EXPIRED


def test_detect_state_broken_when_nothing_recognised():
    page = FakePage()
    state = login.detect_shop_state(page, "健客京东店", read_shop=lambda: "", timeout=0.3)
    assert state == login.STATE_BROKEN


def _profile(shop="健客京东店", phone="13800138000"):
    return accounts.ShopProfile(
        shop_name=shop, phone=phone, profile_dir=f"profiles/jd_test_{shop}"
    )


def test_session_hits_cache_without_login(monkeypatch):
    called = []
    monkeypatch.setattr(login, "login_by_sms", lambda *a, **k: called.append("login") or "健客京东店")
    page = FakePage()
    status, name = login.ensure_shop_session(
        page, _profile(), read_shop=lambda: "健客京东店", detect_timeout=0.3
    )
    assert status == login.STATE_VALID_SAME
    assert name == "健客京东店"
    assert called == []


def test_session_rejects_other_shop(monkeypatch):
    monkeypatch.setattr(login, "login_by_sms", lambda *a, **k: "别的店")
    page = FakePage()
    with pytest.raises(login.LoginError) as info:
        login.ensure_shop_session(page, _profile(), read_shop=lambda: "别的店", detect_timeout=0.3)
    assert info.value.code == "SHOP_MISMATCH"


def test_session_logs_in_when_expired(monkeypatch):
    monkeypatch.setattr(login, "login_by_sms", lambda *a, **k: "健客京东店")
    page = FakePage(url="https://passport.shop.jd.com/login/index.action/jdm")
    status, name = login.ensure_shop_session(
        page, _profile(), read_shop=lambda: "健客京东店", detect_timeout=0.3
    )
    assert status == login.STATE_EXPIRED
    assert name == "健客京东店"


def test_session_login_mismatch_fails(monkeypatch):
    monkeypatch.setattr(login, "login_by_sms", lambda *a, **k: "另一个店")
    page = FakePage(url="https://passport.shop.jd.com/login/index.action/jdm")
    with pytest.raises(login.LoginError) as info:
        login.ensure_shop_session(page, _profile(), read_shop=lambda: "另一个店", detect_timeout=0.3)
    assert info.value.code == "SHOP_MISMATCH"


def test_session_single_account_accepts_actual_shop(monkeypatch):
    monkeypatch.setattr(login, "login_by_sms", lambda *a, **k: "任意店铺")
    page = FakePage(url="https://passport.shop.jd.com/login/index.action/jdm")
    status, name = login.ensure_shop_session(
        page, _profile(shop=""), read_shop=lambda: "任意店铺", detect_timeout=0.3
    )
    assert name == "任意店铺"


# --------------------------------------------------------------------- 取码解析
def test_extract_sms_code_from_content():
    assert otp.extract_sms_code("【京东】您的验证码为 123456，5分钟内有效") == "123456"
    assert otp.extract_sms_code({"verificationCode": "654321"}) == "654321"
    with pytest.raises(otp.OtpError):
        otp.extract_sms_code("没有数字")


def test_normalize_phone_to_e164():
    assert otp.normalize_phone("13800138000") == "+8613800138000"
    assert otp.normalize_phone("+86 138-0013-8000") == "+8613800138000"
    assert otp.normalize_phone("") == ""


def test_resolve_channel_requires_jd_keyword(monkeypatch):
    queues = {"items": [{"queueId": "q1"}]}
    channels = {
        "items": [
            {"channelId": "ch-douyin", "phoneNumber": "+8613800138000", "keywordPatterns": ["抖店"]},
            {"channelId": "ch-jd", "phoneNumber": "+8613800138000", "keywordPatterns": ["京东"]},
        ]
    }

    class Response:
        def __init__(self, payload):
            self.status_code = 200
            self._payload = payload

        def json(self):
            return self._payload

    monkeypatch.setattr(otp.requests, "get", lambda url, **k: Response(queues if url.endswith("/queues") else channels))
    channel, queue = otp.resolve_otp_channel("http://api.local", "13800138000")
    assert (channel, queue) == ("ch-jd", "q1")


def test_resolve_channel_missing_reports_hint(monkeypatch):
    class Response:
        status_code = 200

        def __init__(self, payload):
            self._payload = payload

        def json(self):
            return self._payload

    monkeypatch.setattr(otp.requests, "get", lambda url, **k: Response(
        {"items": [{"queueId": "q1"}]} if url.endswith("/queues") else {"items": []}
    ))
    with pytest.raises(otp.OtpError) as info:
        otp.resolve_otp_channel("http://api.local", "13800138000")
    assert info.value.code == "LOGIN_OTP_CHANNEL_MISSING"
    assert "京东" in info.value.message

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import modules.precheck as precheck


def _stub_common(monkeypatch, preflight=None, price_result=(True, "")):
    """绕过真实 common.service 导入，直接用桩替换模块级符号。"""
    monkeypatch.setattr(precheck, "_load_common", lambda: None)

    class _StubPreflight:
        def __init__(self, platform, shop_name, client=None):
            self.shop_name = shop_name

        def check(self, code):
            return preflight

    monkeypatch.setattr(precheck, "BannedChannelPreflight", _StubPreflight)
    monkeypatch.setattr(
        precheck, "check_one_product",
        lambda row, platform=None, shop_name=None, channel_code=None: price_result,
    )


def test_build_preflight_disabled():
    assert precheck.build_preflight(None, {"precheckEnabled": False}) is None


def test_build_preflight_uses_input_shop_name(monkeypatch):
    _stub_common(monkeypatch)
    pf = precheck.build_preflight(None, {"precheckEnabled": True, "shopName": "旗舰店"})
    assert isinstance(pf, precheck.BannedChannelPreflight)
    assert pf.shop_name == "旗舰店"


def test_build_preflight_reads_shop_name_from_page(monkeypatch):
    _stub_common(monkeypatch)

    class FakePage:
        def ele(self, sel, timeout=1):
            class E:
                text = "  启石医院  "
            return E()

    pf = precheck.build_preflight(FakePage(), {"precheckEnabled": True})
    assert pf.shop_name == "启石医院"


def test_price_check_row_maps_jd_columns(monkeypatch):
    captured = {}
    monkeypatch.setattr(precheck, "_load_common", lambda: None)
    monkeypatch.setattr(
        precheck, "check_one_product",
        lambda row, platform=None, shop_name=None, channel_code=None: (
            captured.update(row=row, platform=platform, shop_name=shop_name) or (True, "")
        ),
    )
    ok, msg = precheck.price_check_row(
        {"productId": "123", "drugName": "阿莫西林", "spec": "", "price": "12.00"}, "旗舰店")
    assert ok is True
    assert captured["row"]["商品ID"] == "123"
    assert captured["row"]["规格"] == "1"          # 空规格按单卡
    assert captured["row"]["价格"] == "12.00"
    assert captured["platform"] == "jd"
    assert captured["shop_name"] == "旗舰店"


def test_price_check_row_empty_spec_defaults_to_one(monkeypatch):
    captured = {}
    monkeypatch.setattr(precheck, "_load_common", lambda: None)
    monkeypatch.setattr(
        precheck, "check_one_product",
        lambda row, platform=None, shop_name=None, channel_code=None: (
            captured.update(row=row) or (False, "控价不通过")
        ),
    )
    ok, msg = precheck.price_check_row(
        {"productId": "9", "drugName": "X", "spec": "3", "price": "30.00"}, "旗舰店")
    assert ok is False
    assert captured["row"]["规格"] == "3"

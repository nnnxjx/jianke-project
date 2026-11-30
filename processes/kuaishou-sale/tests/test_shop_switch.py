"""店铺选择/切换的纯逻辑测试。"""

import pytest

from kuaishou_sale import shop_switch


class FakeElement:
    def __init__(self, text=""):
        self.text = text
        self.clicked = 0

    def click(self):
        self.clicked += 1

    def is_displayed(self):
        return True


class FakeBrowser:
    def __init__(self):
        self.current_url = "https://syt.kwaixiaodian.com/zones/home"
        self.executed = []

    def execute_script(self, script, *args):
        return None


def test_select_returns_false_without_dialog(monkeypatch):
    monkeypatch.setattr(shop_switch, "shop_selection_present", lambda browser: False)
    assert shop_switch.select_shop_from_dialog(FakeBrowser(), "A店", timeout=0.2) is False


def test_select_clicks_exact_shop(monkeypatch):
    target = FakeElement("A店")
    other = FakeElement("B店")
    monkeypatch.setattr(shop_switch, "shop_selection_present", lambda browser: True)
    monkeypatch.setattr(
        shop_switch, "shop_items", lambda browser: [("B店", other), ("A店", target)]
    )
    monkeypatch.setattr(shop_switch, "_wait_selection_closed", lambda browser, timeout=30: None)
    assert shop_switch.select_shop_from_dialog(FakeBrowser(), "A店", timeout=2) is True
    assert target.clicked == 1
    assert other.clicked == 0


def test_select_raises_when_target_missing(monkeypatch):
    monkeypatch.setattr(shop_switch, "shop_selection_present", lambda browser: True)
    monkeypatch.setattr(
        shop_switch, "shop_items", lambda browser: [("B店", FakeElement("B店"))]
    )
    with pytest.raises(shop_switch.ShopSwitchError) as info:
        shop_switch.select_shop_from_dialog(FakeBrowser(), "A店", timeout=0.3)
    assert info.value.code == "SHOP_NOT_AVAILABLE"


def test_switch_shop_skips_when_already_target(monkeypatch):
    called = []
    monkeypatch.setattr(shop_switch, "open_shop_switcher", lambda *a, **k: called.append(1))
    shop_switch.switch_shop(
        FakeBrowser(), "A店", read_shop_name=lambda: "A店", timeout=0.2
    )
    assert called == []


def test_switch_shop_raises_when_name_never_changes(monkeypatch):
    monkeypatch.setattr(shop_switch, "open_shop_switcher", lambda *a, **k: None)
    monkeypatch.setattr(shop_switch, "shop_selection_present", lambda browser: True)
    monkeypatch.setattr(
        shop_switch, "select_shop_from_dialog", lambda browser, target, timeout=120, log=None: True
    )
    with pytest.raises(shop_switch.ShopSwitchError) as info:
        shop_switch.switch_shop(
            FakeBrowser(), "A店", read_shop_name=lambda: "B店", timeout=0.2
        )
    assert info.value.code == "SHOP_SWITCH_FAILED"


def test_switch_shop_reports_missing_entry(monkeypatch):
    monkeypatch.setattr(shop_switch, "_click_text", lambda *a, **k: False)
    monkeypatch.setattr(shop_switch, "open_user_entry", lambda *a, **k: False)
    with pytest.raises(shop_switch.ShopSwitchError) as info:
        shop_switch.open_shop_switcher(FakeBrowser(), timeout=0.2)
    assert info.value.code == "SHOP_SWITCHER_NOT_FOUND"


def test_wait_shop_name_returns_when_target_reached():
    shop_switch.wait_shop_name(
        FakeBrowser(), "A店", read_shop_name=lambda: "A店", timeout=0.2
    )

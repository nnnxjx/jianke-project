from __future__ import annotations

from types import SimpleNamespace

from src.common.service.banned_channel import (
    BANNED_MESSAGE,
    BannedChannelClient,
    BannedChannelPreflight,
    parse_product_code,
    product_code_from_row,
    read_shop_name,
)


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class _Session:
    def __init__(self):
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs["params"]))
        if url.endswith("listByPlatformAndShopName"):
            return _Response({"data": [{"shopName": "测试店铺", "originType": 327}]})
        return _Response({"data": [1001, "1002"]})


def test_preflight_caches_config_and_banned_list_and_blocks_hit():
    session = _Session()
    client = BannedChannelClient(base_url="http://test", session=session)
    preflight = BannedChannelPreflight("pdd", "测试店铺", client)

    blocked = preflight.check("1001")
    allowed = preflight.check(1003)

    assert blocked.blocked
    assert blocked.message == BANNED_MESSAGE
    assert allowed.allowed
    assert len(session.calls) == 2


def test_preflight_fails_closed_for_missing_config():
    class MissingConfigSession(_Session):
        def get(self, url, **kwargs):
            self.calls.append((url, kwargs["params"]))
            return _Response({"data": []})

    preflight = BannedChannelPreflight(
        "jd", "不存在店铺", BannedChannelClient(session=MissingConfigSession())
    )
    decision = preflight.check("1001")
    assert decision.error
    assert "禁止上架" in decision.message


def test_product_code_parsing_and_row_resolution():
    assert parse_product_code("1001.0") == 1001
    assert product_code_from_row({"商品ID": "1001"}, "商品ID") == 1001


class _Element:
    def __init__(self, text, displayed=True, title=""):
        self.text = text
        self.displayed = displayed
        self.title = title

    def is_displayed(self):
        return self.displayed

    def get_attribute(self, name):
        return self.title if name == "title" else ""


class _Browser:
    def __init__(self, selector, value):
        self.selector = selector
        self.value = value

    def find_elements(self, _by, selector):
        return [_Element(self.value)] if selector == self.selector else []


def test_platform_shop_name_selectors_cover_all_sales_channels():
    cases = {
        "tmall": "[class*='ShopInfo_name__']",
        "douyin": ".headerShopName",
        "pdd": ".mms-header__user-info .user-name-name .user-name-text",
        "jd": ".shop-menu-accountV1__right-account-top-name",
        "kuaishou": "#DropDownContainer .showCondition",
    }
    for platform, selector in cases.items():
        assert read_shop_name(_Browser(selector, f"{platform}-shop"), platform, timeout=1) == f"{platform}-shop"


def test_douyin_shop_name_excludes_shop_type_and_business_status():
    values = (
        "方舟药品专营店\n专营店\n正常营业",
        "方舟药品专营店 专营店 正常营业",
    )

    for value in values:
        assert (
            read_shop_name(_Browser(".headerShopName", value), "douyin", timeout=1)
            == "方舟药品专营店"
        )


def test_douyin_shop_name_does_not_strip_type_without_business_status():
    assert (
        read_shop_name(_Browser(".headerShopName", "方舟药品 旗舰店"), "douyin", timeout=1)
        == "方舟药品 旗舰店"
    )

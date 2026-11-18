# -*- coding: utf-8 -*-
import os

import pandas as pd
import sys
from unittest.mock import Mock

import pytest

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from common.service.price_precheck import check_shop_scope
from common.service import price_precheck


@pytest.mark.parametrize(
    "product_id,packing,price",
    [
        ("70921", "25μg*10片*2板", "23.9"),
        ("855125", "10ml", "129.89"),
        ("676936", "0.35g*10片*4板", "6.9"),
        ("1001", "250克（10克×25丸）", "19.9"),
        ("1002", "76mm*50mm*10片(肤色弹性)", "29.9"),
        ("1003", "100", "39.9"),
    ],
)
def test_douyin_packaging_is_one_sale_unit(monkeypatch, product_id, packing, price):
    row = pd.Series({"产品ID": product_id, "规格": packing, "价格": price})
    fetch_rule = Mock(return_value=(None, None))
    monkeypatch.setattr(price_precheck, "fetch_price_rule", fetch_rule)

    assert price_precheck.get_specs(row, "douyin") == [
        {"index": 1, "qty": 1.0, "price": float(price)}
    ]
    assert price_precheck.check_one_product(row, "douyin") == (True, "")
    fetch_rule.assert_called_once_with(product_id)
    assert row["规格"] == packing


def test_douyin_checks_only_the_sku_that_will_be_published():
    row = pd.Series({
        "规格": "10ml", "价格": "129.89",
        "规格.1": "20ml", "价格.1": "199.9",
    })

    assert price_precheck.get_specs(row, "douyin") == [
        {"index": 1, "qty": 1.0, "price": 129.89}
    ]


@pytest.mark.parametrize("pricing_mode", [1, 2])
@pytest.mark.parametrize("price,allowed", [("23.89", False), ("23.9", True), ("24", True)])
def test_douyin_still_enforces_price_per_sale_unit(monkeypatch, pricing_mode, price, allowed):
    rule = {
        "shopScopes": [{"platform": "douyin", "selectAll": True}],
        "pricingMode": pricing_mode,
        "ladderPrices": [
            {"minBuyQty": 1, "unitMinPrice": 23.9},
            {"minBuyQty": 10, "unitMinPrice": 1},
        ],
    }
    monkeypatch.setattr(price_precheck, "fetch_price_rule", Mock(return_value=(rule, None)))
    row = pd.Series({"产品ID": "70921", "规格": "25μg*10片*2板", "价格": price})

    passed, message = price_precheck.check_one_product(
        row, "douyin", shop_name="测试店铺", channel_code="test-channel"
    )

    assert passed is allowed
    assert (message == "") is allowed
    if not allowed:
        assert "低于最低23.9元" in message


def test_douyin_price_service_failure_still_blocks(monkeypatch):
    monkeypatch.setattr(
        price_precheck, "fetch_price_rule", Mock(return_value=(None, "请求超时"))
    )
    row = pd.Series({"产品ID": "855125", "规格": "10ml", "价格": "129.89"})

    assert price_precheck.check_one_product(row, "douyin") == (
        False, "控价检查失败: 请求超时"
    )


@pytest.mark.parametrize(
    "platform,packing,quantity",
    [("jd", "2", 2.0), ("ks", "3", 3.0),
     ("pdd", "2盒装【10片】", 2.0), ("tmall", "100mg*60片", 1.0)],
)
def test_other_platform_quantity_semantics_are_preserved(platform, packing, quantity):
    config = price_precheck.PLATFORM_CONFIG[platform]
    row = pd.Series({config["spec_name"]: packing, config["price"]: "20"})

    assert price_precheck.get_specs(row, platform) == [
        {"index": 1, "qty": quantity, "price": 20.0}
    ]

class _ConfigClient:
    def __init__(self, result):
        self.result = result

    def get_shop_configs(self, _platform, _shop_name):
        return self.result


def test_check_shop_scope_accepts_current_config_list_contract():
    scopes = [
        {
            "platform": "jd",
            "selectAll": False,
            "items": [{"channelCode": "channel-1", "shopName": "shop-1"}],
        }
    ]

    assert check_shop_scope(
        scopes,
        "jd",
        shop_name="shop-1",
        client=_ConfigClient(({"channelCode": "channel-1", "shopName": "shop-1"},)),
    ) is True


def test_check_shop_scope_accepts_legacy_configs_and_channel_code_contract():
    scopes = [
        {
            "platform": "jd",
            "selectAll": False,
            "items": [{"channelCode": "channel-1", "shopName": "shop-1"}],
        }
    ]

    assert check_shop_scope(
        scopes,
        "jd",
        shop_name="shop-1",
        client=_ConfigClient((({"channelCode": "channel-1", "shopName": "shop-1"},), "channel-1")),
    ) is True


# -*- coding: utf-8 -*-
import os

import pandas as pd
import sys

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from common.service.price_precheck import check_shop_scope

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


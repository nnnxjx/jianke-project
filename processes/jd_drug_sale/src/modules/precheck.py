"""复用京东健康流程的禁售与控价检查，Agent 配置优先。"""
from __future__ import annotations

import base64
import json
import os
import re
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Optional

import pandas as pd
import requests
from requests.auth import HTTPBasicAuth

from .catalog import FlowError


PRECHECK_DEFAULTS_PATH = Path(__file__).with_name("_precheck_defaults.json")


@lru_cache(maxsize=1)
def _packaged_credentials():
    try:
        return json.loads(PRECHECK_DEFAULTS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _credential(name):
    value = os.getenv(name)
    if value is not None:
        return value
    return _packaged_credentials().get(name, "")


# ----------------------------- 禁售检查（来自 common.service.banned_channel）

DEFAULT_BASE_URL = "http://service-gateway.internal.jianke.com"
SHOP_CONFIG_PATH = "/thirdPlatform/config/listByPlatformAndShopName"
BANNED_LIST_PATH = "/thirdPlatform/bannedChannel/listBannedProductsByOrigin"
BANNED_MESSAGE = "禁售药，禁止上架"
CHECK_ERROR_PREFIX = "禁售校验失败，禁止上架："

_PLATFORM_ALIASES = {
    "1": "tmall", "tmall": "tmall", "天猫": "tmall",
    "2": "jd", "jd": "jd", "京东": "jd",
    "3": "pdd", "pdd": "pdd", "pinduoduo": "pdd", "拼多多": "pdd",
    "4": "douyin", "douyin": "douyin", "抖音": "douyin",
    "ks": "ks", "kuaishou": "ks", "快手": "ks",
}


def normalize_platform(value: Any) -> str:
    key = str(value or "").strip().lower()
    return _PLATFORM_ALIASES.get(key, key)


def normalize_shop_name(value: Any) -> str:
    text = "" if value is None else str(value)
    return re.sub(r"\s+", " ", text.replace("\u00a0", " ")).strip()


def parse_product_code(value: Any) -> int:
    if value is None or isinstance(value, bool):
        raise ValueError("商品编号为空")
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "null"}:
        raise ValueError("商品编号为空")
    if re.fullmatch(r"\d+", text):
        return int(text)
    if re.fullmatch(r"\d+\.0+", text):
        return int(float(text))
    raise ValueError(f"商品编号非法: {text}")


def _extract_data(payload: Any) -> Any:
    if isinstance(payload, Mapping) and "data" in payload:
        return payload["data"]
    return payload


def _as_config_list(payload: Any) -> list[Mapping[str, Any]]:
    data = _extract_data(payload)
    if data is None:
        return []
    if not isinstance(data, list):
        raise ValueError("店铺配置响应 data 不是列表")
    return [item for item in data if isinstance(item, Mapping)]


def _as_product_set(payload: Any) -> frozenset[int]:
    data = _extract_data(payload)
    if data is None:
        return frozenset()
    if not isinstance(data, list):
        raise ValueError("禁售列表响应 data 不是列表")
    return frozenset(parse_product_code(item) for item in data)


class BannedChannelClient:
    def __init__(self, base_url=None, session=None, timeout=None, auth=None):
        self.base_url = (base_url or os.getenv("BANNED_CHANNEL_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = float(timeout or os.getenv("BANNED_CHANNEL_TIMEOUT", "10"))
        self.session = session or requests.Session()
        self.auth = auth
        self._config_cache: dict = {}
        self._banned_cache: dict = {}

    def _get(self, path, params):
        response = self.session.get(
            f"{self.base_url}{path}", params=dict(params), auth=self.auth, timeout=self.timeout)
        response.raise_for_status()
        return response.json()

    def get_shop_configs(self, platform, shop_name):
        key = (normalize_platform(platform), normalize_shop_name(shop_name))
        if key not in self._config_cache:
            payload = self._get(SHOP_CONFIG_PATH, {"platform": key[0], "shopName": key[1]})
            configs = tuple(_as_config_list(payload))
            channel_code = configs[0].get("channelCode") if configs else None
            self._config_cache[key] = (configs, channel_code)
        return self._config_cache[key]

    def get_banned_products(self, origin_type):
        origin = int(origin_type)
        if origin not in self._banned_cache:
            payload = self._get(BANNED_LIST_PATH, {"originType": origin})
            self._banned_cache[origin] = _as_product_set(payload)
        return self._banned_cache[origin]


@dataclass(frozen=True)
class PreflightDecision:
    status: str
    message: str
    origin_type: Optional[int] = None

    @property
    def allowed(self) -> bool:
        return self.status == "allowed"

    @property
    def blocked(self) -> bool:
        return self.status == "banned"

    @property
    def error(self) -> bool:
        return self.status == "error"


class BannedChannelPreflight:
    def __init__(self, platform, shop_name, client=None):
        self.platform = normalize_platform(platform)
        self.shop_name = normalize_shop_name(shop_name)
        self.client = client or BannedChannelClient(auth=_banned_auth())
        if not self.platform:
            raise ValueError("平台为空")
        if not self.shop_name:
            raise ValueError("店铺名称为空")

    def check(self, product_code):
        started = time.monotonic()
        try:
            code = parse_product_code(product_code)
            configs, _ = self.client.get_shop_configs(self.platform, self.shop_name)
            exact = [c for c in configs if normalize_shop_name(c.get("shopName")) == self.shop_name]
            if not exact:
                return PreflightDecision("error", f"{CHECK_ERROR_PREFIX}未找到店铺配置")
            origins = {int(c["originType"]) for c in exact if c.get("originType") is not None}
            if len(origins) != 1:
                return PreflightDecision("error", f"{CHECK_ERROR_PREFIX}店铺配置 originType 不唯一")
            origin = next(iter(origins))
            banned = self.client.get_banned_products(origin)
            if code in banned:
                return PreflightDecision("banned", BANNED_MESSAGE, origin)
            return PreflightDecision("allowed", "", origin)
        except Exception as exc:
            return PreflightDecision("error", f"{CHECK_ERROR_PREFIX}{exc}")
        finally:
            _ = time.monotonic() - started


# ----------------------------- 控价检查（来自 common.service.price_precheck）

API_URL = "http://jksoft-servicegateway.internal.jianke.com/api/v1/pms/controlled-sales/lowest-price-query"


def _price_headers():
    raw = _credential("PRICE_PRECHECK_AUTH").strip()
    user, separator, password = raw.partition(":")
    if not (user and separator and password):
        return None
    token = base64.b64encode(raw.encode()).decode()
    return {"Authorization": f"Basic {token}", "Content-Type": "application/json"}


PLATFORM_CONFIG = {
    "pdd": {"product_id": "产品ID", "product_name": "药品通用名", "spec_name": "规格名称", "price": "拼单价",
            "spec_is_text": True, "single_spec_only": False},
    "jd": {"product_id": "商品ID", "product_name": "通用名", "spec_name": "规格", "price": "价格",
           "spec_is_text": True, "single_spec_only": False},
    "ks": {"product_id": "商品ID", "product_name": "通用名", "spec_name": "规格", "price": "价格",
           "spec_is_text": True, "single_spec_only": False},
    "tmall": {"product_id": "商品编码", "product_name": "商品名称", "spec_name": "规格", "price": "价格",
              "spec_is_text": False, "single_spec_only": True, "qty_is_fixed_one": True},
    "douyin": {"product_id": "产品ID", "product_name": "商品名称", "spec_name": "规格", "price": "价格",
               "spec_is_text": True, "single_spec_only": True, "qty_is_fixed_one": True},
}

_SHARED_CLIENT: Optional[BannedChannelClient] = None


def get_shared_client() -> Optional[BannedChannelClient]:
    global _SHARED_CLIENT
    if _SHARED_CLIENT is None:
        _SHARED_CLIENT = BannedChannelClient(auth=_banned_auth())
    return _SHARED_CLIENT


def pd_isna(value: Any) -> bool:
    """pandas.isna 的轻量替代，优先使用 pandas（Excel 行为一致），否则按常见空值判定。"""
    try:
        return bool(pd.isna(value))
    except Exception:
        return value is None or value == "" or str(value).strip().lower() in {"nan", "none", "null"}


def fetch_price_rule(product_id, buy_quantity=None, query_time=None):
    headers = _price_headers()
    if headers is None:
        return None, None  # 未配置凭据，调用方按“跳过、通过”处理
    item = {"productId": str(product_id)}
    if buy_quantity is not None:
        item["buyQuantity"] = int(buy_quantity)
    data = {"items": [item]}
    if query_time:
        data["queryTime"] = query_time
    try:
        resp = requests.post(API_URL, json=data, headers=headers, timeout=30)
        result = resp.json()
    except Exception as e:
        return None, f"接口调用失败: {e}"
    if not result.get("success"):
        error_code = result.get("code", "未知错误码")
        error_msg = result.get("message", "未知错误")
        if error_code == "A401":
            return None, "认证失败：账号或密码错误"
        elif error_code == "B002":
            return None, f"参数错误：{error_msg}"
        elif error_code == "S999":
            return None, f"服务器错误：{error_msg}"
        else:
            return None, f"接口错误[{error_code}]：{error_msg}"
    d = result.get("data") or {}
    items = d.get("items") or []
    if not items:
        return None, None
    entry = items[0]
    if not entry.get("ruleStatus"):
        return None, None
    if query_time:
        for window in entry.get("timeWindows") or []:
            start, end = window.get("startTime"), window.get("endTime")
            if start and end and start <= query_time[11:19] <= end:
                return None, None
    return entry, None


def check_shop_scope(shop_scopes, current_platform, shop_name=None, channel_code=None, client=None):
    client = client or get_shared_client()
    if channel_code is None:
        shop_config_result = client.get_shop_configs(current_platform, shop_name)
        if (isinstance(shop_config_result, tuple) and len(shop_config_result) == 2
                and isinstance(shop_config_result[0], (list, tuple))
                and all(isinstance(item, dict) for item in shop_config_result[0])
                and (shop_config_result[1] is None or isinstance(shop_config_result[1], str))):
            configs, channel_code = shop_config_result
        else:
            configs = shop_config_result or ()
            channel_code = configs[0].get("channelCode") if configs else None
    if not shop_name and not channel_code:
        raise ValueError("店铺信息缺失：shop_name 和 channel_code 都为空")
    if not shop_scopes:
        return False
    for scope in shop_scopes:
        if scope.get("platform") != current_platform:
            continue
        if scope.get("selectAll"):
            return True
        items = scope.get("items", [])
        for item in items:
            if channel_code and item.get("channelCode") == channel_code:
                return True
            if shop_name and item.get("shopName") == shop_name:
                return True
        return False
    return False


def match_ladder_price(ladder, buy_quantity):
    if not ladder:
        return None
    for tier in sorted(ladder, key=lambda x: -x["minBuyQty"]):
        if buy_quantity >= tier["minBuyQty"]:
            return tier["unitMinPrice"]
    return None


def get_specs(row, platform="pdd"):
    config = PLATFORM_CONFIG.get(platform, PLATFORM_CONFIG["pdd"])
    specs = []
    spec_num = 0
    while True:
        if spec_num == 0:
            qty_col = config["spec_name"]
            price_col = config["price"]
        else:
            qty_col = f"{config['spec_name']}.{spec_num}"
            price_col = f"{config['price']}.{spec_num}"
        if qty_col not in row or price_col not in row:
            break
        qty = row.get(qty_col)
        price = row.get(price_col)
        if pd_isna(qty) or pd_isna(price) or qty == "" or price == "":
            break
        if config.get("qty_is_fixed_one"):
            qty_num = 1.0
        elif config.get("spec_is_text"):
            match = re.search(r"(\d+)", str(qty))
            qty_num = float(match.group(1)) if match else 1.0
        else:
            qty_num = float(qty)
        specs.append({"index": spec_num + 1, "qty": qty_num, "price": float(price)})
        spec_num += 1
        if config.get("single_spec_only"):
            break
    return specs


def check_one_product(row, platform, shop_name=None, channel_code=None):
    config = PLATFORM_CONFIG.get(platform, PLATFORM_CONFIG["pdd"])
    product_id = str(row.get(config["product_id"], "")).strip()
    if not product_id or product_id == "nan":
        return False, "商品ID为空"
    specs = get_specs(row, platform)
    if not specs:
        return False, "无规格信息"
    if _price_headers() is None:
        return False, "未配置控价检查凭据 PRICE_PRECHECK_AUTH"
    rule_data, err = fetch_price_rule(product_id)
    if err:
        return False, f"控价检查失败: {err}"
    if rule_data is None:
        return True, ""
    shop_scopes = rule_data.get("shopScopes", [])
    try:
        need_control = check_shop_scope(shop_scopes, platform, shop_name, channel_code)
    except ValueError as e:
        return False, str(e)
    except Exception as e:  # noqa: BLE001 - 配置/网络异常不应让整批建品崩溃
        return False, f"店铺范围检查失败: {e}"
    if not need_control:
        return True, ""
    ladder = rule_data.get("ladderPrices", [])
    pricing_mode = rule_data.get("pricingMode")
    errors = []
    for spec in specs:
        if pricing_mode == 1:
            min_price = ladder[0].get("unitMinPrice") if ladder else None
        else:
            min_price = match_ladder_price(ladder, spec["qty"])
        if min_price is None:
            continue
        unit_price = spec["price"] / spec["qty"]
        if unit_price < min_price:
            errors.append(f"规格{spec['index']}单价{unit_price:.2f}元低于最低{min_price}元")
    if errors:
        return False, "控价不通过: " + "; ".join(errors)
    else:
        return True, ""


def _banned_auth():
    username = _credential("BANNED_CHANNEL_USERNAME").strip()
    password = _credential("BANNED_CHANNEL_PASSWORD")
    if not (username and password):
        raise FlowError("PRECHECK_CONFIG_MISSING", "Agent 未配置京东禁售检查凭据")
    return HTTPBasicAuth(username, password)


def build_preflight(shop_name):
    auth = _banned_auth()
    if _price_headers() is None:
        raise FlowError("PRECHECK_CONFIG_MISSING", "Agent 未配置控价检查凭据 PRICE_PRECHECK_AUTH")
    return BannedChannelPreflight("jd", shop_name, client=BannedChannelClient(auth=auth))

"""Shared preflight for third-party banned-channel products.

The module deliberately keeps browser-specific shop-name extraction and HTTP
policy lookup together so every sale flow applies the same fail-closed rule.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

import requests
from requests.auth import HTTPBasicAuth

try:
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.support.ui import WebDriverWait
except Exception:  # pragma: no cover - allows HTTP-only unit tests without Selenium
    By = None
    EC = None
    WebDriverWait = None


DEFAULT_BASE_URL = "http://service-gateway.internal.jianke.com"
SHOP_CONFIG_PATH = "/thirdPlatform/config/listByPlatformAndShopName"
BANNED_LIST_PATH = "/thirdPlatform/bannedChannel/listBannedProductsByOrigin"
BANNED_MESSAGE = "禁售药，禁止上架"
CHECK_ERROR_PREFIX = "禁售校验失败，禁止上架："

_PLATFORM_ALIASES = {
    "1": "tmall",
    "tmall": "tmall",
    "天猫": "tmall",
    "2": "jd",
    "jd": "jd",
    "京东": "jd",
    "3": "pdd",
    "pdd": "pdd",
    "pinduoduo": "pdd",
    "拼多多": "pdd",
    "4": "douyin",
    "douyin": "douyin",
    "抖音": "douyin",
    "ks": "ks",
    "kuaishou": "ks",
    "快手": "ks",
}

_SHOP_SELECTORS = {
    "tmall": (
        "[class*='ShopInfo_name__']",
        ".drone-b2c-pc-shell-header__user-name-txt",
        "[class*='shop-name']",
        "[class*='shopName']",
        "[class*='seller-name']",
        "[class*='sellerName']",
    ),
    "douyin": (
        ".headerShopName",
        "[class*='headerShopName']",
        ".header-shop-name",
        "[class*='header-shop-name']",
    ),
    "pdd": (".mms-header__user-info .user-name-name .user-name-text",),
    "jd": (".shop-menu-accountV1__right-account-top-name",),
    "ks": ("#DropDownContainer .showCondition",),
}


def normalize_platform(value: Any) -> str:
    key = str(value or "").strip().lower()
    return _PLATFORM_ALIASES.get(key, key)


def normalize_shop_name(value: Any) -> str:
    text = "" if value is None else str(value)
    return re.sub(r"\s+", " ", text.replace("\u00a0", " ")).strip()


# Douyin's shop-name header renders as "<shopName> <storeType> <status>", e.g.
# "方舟药品专营店 专营店 正常营业". Strip only the trailing store-type and
# status labels so the value matches the backend shopName exactly. We remove
# whole trailing whitespace-delimited tokens, which keeps a real shop name
# like "方舟药品专营店" intact (its embedded "专营店" is not a separate token).
_DOUYIN_STATUS_TOKENS = frozenset(
    {
        "正常营业", "暂停营业", "营业中", "已打烊", "休业中",
        "已关闭", "开店中", "关店中", "休息中",
    }
)
_DOUYIN_TYPE_TOKENS = frozenset(
    {
        "旗舰店", "专卖店", "专营店", "普通店", "官方店",
        "卖场型旗舰店", "个体店", "企业店", "卖场店",
    }
)


def clean_douyin_shop_name(value: Any) -> str:
    """Keep only the real shop name from a Douyin header label."""
    text = normalize_shop_name(value)
    if not text:
        return text
    tokens = text.split(" ")
    if (
        len(tokens) >= 3
        and tokens[-1] in _DOUYIN_STATUS_TOKENS
        and tokens[-2] in _DOUYIN_TYPE_TOKENS
    ):
        return " ".join(tokens[:-2])
    return text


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


def _clean_text(element: Any) -> str:
    try:
        text = element.text
    except Exception:
        text = ""
    return normalize_shop_name(text)


def _is_displayed(element: Any) -> bool:
    try:
        return bool(element.is_displayed())
    except Exception:
        return True


def read_shop_name(browser: Any, platform: Any, timeout: int = 30) -> str:
    """Read the logged-in shop name from the platform header.

    The caller owns navigation and login waiting. This function only reads the
    currently rendered page and fails with ``RuntimeError`` when no shop name is
    available before the timeout.
    """

    normalized_platform = normalize_platform(platform)
    selectors = _SHOP_SELECTORS.get(normalized_platform)
    if not selectors or By is None or WebDriverWait is None:
        raise RuntimeError(f"不支持的平台店铺名读取: {platform}")

    def find_name(_browser: Any) -> str:
        for selector in selectors:
            try:
                elements = _browser.find_elements(By.CSS_SELECTOR, selector)
            except Exception:
                continue
            for element in elements:
                if not _is_displayed(element):
                    continue
                value = normalize_shop_name(_clean_text(element))
                if value:
                    if normalized_platform == "pdd" and selector.startswith(
                        ".mms-header__user-info"
                    ):
                        return value
                    return value

        if normalized_platform == "tmall":
            try:
                elements = _browser.find_elements(
                    By.CSS_SELECTOR,
                    ".drone-b2c-pc-shell-header__user-faceimg[title]",
                )
            except Exception:
                elements = []
            for element in elements:
                if _is_displayed(element):
                    value = normalize_shop_name(element.get_attribute("title"))
                    if value:
                        return value
        return ""

    value = WebDriverWait(browser, timeout).until(find_name)
    if not value:
        raise RuntimeError("登录后页面未获取到店铺名称")
    if normalized_platform == "douyin":
        return clean_douyin_shop_name(value)
    return normalize_shop_name(value)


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
    """HTTP client with per-process caches for shop config and channel lists."""

    def __init__(
        self,
        base_url: str | None = None,
        session: Any | None = None,
        timeout: float | None = None,
        auth: Any | None = None,
    ) -> None:
        self.base_url = (base_url or os.getenv("BANNED_CHANNEL_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = float(timeout or os.getenv("BANNED_CHANNEL_TIMEOUT", "10"))
        self.session = session or requests.Session()
        self.auth = auth or HTTPBasicAuth(
            os.getenv("BANNED_CHANNEL_USERNAME", "mall_app"),
            os.getenv("BANNED_CHANNEL_PASSWORD", "JKapp.123"),
        )
        self._config_cache: dict[tuple[str, str], tuple[Mapping[str, Any], ...]] = {}
        self._banned_cache: dict[int, frozenset[int]] = {}

    def _get(self, path: str, params: Mapping[str, Any]) -> Any:
        response = self.session.get(
            f"{self.base_url}{path}",
            params=dict(params),
            auth=self.auth,
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()

    def get_shop_configs(self, platform: str, shop_name: str) -> tuple[Mapping[str, Any], ...]:
        key = (normalize_platform(platform), normalize_shop_name(shop_name))
        if key not in self._config_cache:
            payload = self._get(
                SHOP_CONFIG_PATH,
                {"platform": key[0], "shopName": key[1]},
            )
            self._config_cache[key] = tuple(_as_config_list(payload))
        return self._config_cache[key]

    def get_banned_products(self, origin_type: int) -> frozenset[int]:
        origin = int(origin_type)
        if origin not in self._banned_cache:
            payload = self._get(BANNED_LIST_PATH, {"originType": origin})
            self._banned_cache[origin] = _as_product_set(payload)
        return self._banned_cache[origin]


@dataclass(frozen=True)
class PreflightDecision:
    status: str
    message: str
    origin_type: int | None = None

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
    def __init__(self, platform: str, shop_name: str, client: BannedChannelClient | None = None) -> None:
        self.platform = normalize_platform(platform)
        self.shop_name = normalize_shop_name(shop_name)
        self.client = client or BannedChannelClient()
        if not self.platform:
            raise ValueError("平台为空")
        if not self.shop_name:
            raise ValueError("店铺名称为空")

    def check(self, product_code: Any) -> PreflightDecision:
        started = time.monotonic()
        try:
            code = parse_product_code(product_code)
            configs = self.client.get_shop_configs(self.platform, self.shop_name)
            exact = [
                config
                for config in configs
                if normalize_shop_name(config.get("shopName")) == self.shop_name
            ]
            if not exact:
                return PreflightDecision(
                    "error", f"{CHECK_ERROR_PREFIX}未找到店铺配置"
                )
            origins = {int(config["originType"]) for config in exact if config.get("originType") is not None}
            if len(origins) != 1:
                return PreflightDecision(
                    "error", f"{CHECK_ERROR_PREFIX}店铺配置 originType 不唯一"
                )
            origin = next(iter(origins))
            banned = self.client.get_banned_products(origin)
            if code in banned:
                return PreflightDecision("banned", BANNED_MESSAGE, origin)
            return PreflightDecision("allowed", "", origin)
        except Exception as exc:
            return PreflightDecision("error", f"{CHECK_ERROR_PREFIX}{exc}")
        finally:
            _ = time.monotonic() - started


def make_preflight(browser: Any, platform: str, timeout: int = 30, client: BannedChannelClient | None = None) -> BannedChannelPreflight:
    shop_name = read_shop_name(browser, platform, timeout=timeout)
    return BannedChannelPreflight(platform, shop_name, client=client)


def product_code_from_row(row: Any, key: str | None = None) -> int:
    """Resolve an Excel row's product ID, tolerating pandas Series and dicts."""

    if key:
        value = row.get(key) if hasattr(row, "get") else None
        if value is not None:
            return parse_product_code(value)
    if hasattr(row, "iloc"):
        return parse_product_code(row.iloc[0])
    if isinstance(row, Mapping) and row:
        return parse_product_code(next(iter(row.values())))
    raise ValueError("商品编号为空")

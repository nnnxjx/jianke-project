# -*- coding: utf-8 -*-
"""jd-health-create-dpage 流程冒烟测试。

不依赖浏览器与网络：覆盖模块导入、Excel 规格解析、归一化文本拼装、前置检查数据类、
以及「缺凭据时前置检查自动跳过」的自包含契约。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def test_module_imports():
    from modules.catalog import FlowError, get_specs as catalog_get_specs, max_spec_num, read_rows, write_results
    from modules.normalize import build_normalize_text, with_normalized_spec, NormalizeError
    from modules.precheck import BannedChannelPreflight, check_one_product, build_preflight, PreflightDecision
    from modules.runtime import Runtime
    from workflows.jd import HealthPage, clean
    assert all(callable(x) for x in (read_rows, write_results, max_spec_num, build_normalize_text,
                                     with_normalized_spec, check_one_product, build_preflight, clean))
    assert FlowError is not None


def test_clean_handles_nan():
    from workflows.jd import clean
    assert clean(None) == ""
    assert clean("  ABC ") == "ABC"
    assert clean("nan") == ""


def test_catalog_get_specs_single_row():
    import pandas as pd
    from modules.catalog import get_specs as catalog_get_specs
    row = pd.Series({"规格": "20mg*6粒", "价格": "12.5", "库存": "100", "商家sku": "sku1"})
    specs = catalog_get_specs(row, 1)
    assert len(specs) == 1
    # 中文键与 Excel 列口径一致，page.fill_* 直接按这些键读
    assert specs[0]["规格"] == "20mg*6粒"
    assert specs[0]["价格"] == "12.5"
    assert specs[0]["库存"] == "100"
    assert specs[0]["商家sku"] == "sku1"


def test_catalog_get_specs_skips_empty_group():
    import pandas as pd
    from modules.catalog import get_specs as catalog_get_specs
    row = pd.Series({"规格": "20mg*6粒", "规格.1": None, "规格.2": "10mg*3片",
                     "价格": "12.5", "价格.1": None, "价格.2": "8.0",
                     "库存": "100", "库存.1": None, "库存.2": "50",
                     "商家sku": "sku1", "商家sku.1": None, "商家sku.2": "sku2"})
    specs = catalog_get_specs(row, 2)
    # 第 1 组全空应被跳过，只保留第 0、2 组
    assert len(specs) == 2
    assert specs[0]["规格"] == "20mg*6粒"
    assert specs[1]["规格"] == "10mg*3片"


def test_preflight_decision_fields():
    from modules.precheck import PreflightDecision
    allowed = PreflightDecision("allowed", "")
    blocked = PreflightDecision("banned", "禁售药，禁止上架")
    error = PreflightDecision("error", "接口异常")
    assert allowed.allowed and not allowed.blocked and not allowed.error
    assert blocked.blocked and not blocked.allowed
    assert error.error


def test_build_normalize_text_requires_spec():
    from modules.normalize import build_normalize_text, NormalizeError
    import pandas as pd
    # 三个文本字段（品牌/通用名/商品规格）全部为空才抛错
    row = pd.Series({"品牌": "", "通用名": "", "商品规格": ""})
    with pytest.raises(NormalizeError):
        build_normalize_text(row)


def test_build_normalize_text_joins_fields():
    from modules.normalize import build_normalize_text
    import pandas as pd
    row = pd.Series({"品牌": "XX", "通用名": "阿莫西林", "商品规格": "0.25g*24粒"})
    assert build_normalize_text(row) == "XX 阿莫西林 0.25g*24粒"


def test_with_normalized_spec_replaces_column():
    import pandas as pd
    from modules.normalize import with_normalized_spec, NormalizedProduct
    row = pd.Series({"商品规格": "原规格", "通用名": "阿莫西林"})
    normalized = NormalizedProduct(text="t", spec="归一化规格", brand="", common_name="", cache_hit=False)
    updated = with_normalized_spec(row, normalized)
    assert updated["商品规格"] == "归一化规格"
    # 原行不被改动
    assert row["商品规格"] == "原规格"


def test_build_preflight_skips_without_banned_credentials(monkeypatch):
    from modules.precheck import build_preflight
    monkeypatch.delenv("BANNED_CHANNEL_USERNAME", raising=False)
    monkeypatch.delenv("BANNED_CHANNEL_PASSWORD", raising=False)
    # 无凭据且未显式关检查 → 返回 None（跳过，不阻断建品）
    assert build_preflight(page=None, inputs={"precheckEnabled": True}) is None
    # 显式关闭 → 同样返回 None
    assert build_preflight(page=None, inputs={"precheckEnabled": False}) is None


def test_check_one_product_skips_without_price_credentials(monkeypatch):
    import pandas as pd
    from modules.precheck import check_one_product
    monkeypatch.delenv("PRICE_PRECHECK_AUTH", raising=False)
    row = pd.Series({"商品ID": "123", "规格": "20mg*6粒", "价格": "12.5"})
    passed, reason = check_one_product(row, "jd", shop_name="某店")
    assert passed is True
    assert reason == ""

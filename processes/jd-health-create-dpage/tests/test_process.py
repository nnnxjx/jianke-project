# -*- coding: utf-8 -*-
"""jd-health-create-dpage 流程冒烟测试。

不依赖浏览器与网络：覆盖模块导入、Excel 规格解析、归一化文本拼装、前置检查数据类、
以及「缺凭据时前置检查自动跳过」的自包含契约。
"""
from __future__ import annotations

import os
import json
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


def test_platform_browser_spec_overrides_local_sincerely_detection(tmp_path, monkeypatch):
    from main import _browser_config, _find_browser

    local = tmp_path / "local"
    sincerely = local / "Chromium" / "Application" / "chrome.exe"
    sincerely.parent.mkdir(parents=True)
    sincerely.touch()
    chrome = tmp_path / "Program Files" / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch()
    spec = tmp_path / "browser.json"
    spec.write_text(json.dumps({"type": "chrome", "headless": False}), encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "Program Files"))
    monkeypatch.setenv("PROGRAMFILES(X86)", "")
    monkeypatch.setenv("RPA_BROWSER_SPEC_FILE", str(spec))

    config = _browser_config({"browser": {"type": "sincerely", "keepOpen": True}})
    browser_type, executable = _find_browser(config.get("executablePath"), config.get("type"))

    assert browser_type == "chrome"
    assert executable == str(chrome)
    assert config["keepOpen"] is True


def test_browser_discovery_does_not_silently_substitute_requested_type(tmp_path, monkeypatch):
    from main import _find_browser
    from modules.catalog import FlowError

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "empty"))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "empty-program-files"))
    monkeypatch.setenv("PROGRAMFILES(X86)", "")
    with pytest.raises(FlowError) as caught:
        _find_browser(preferred="chrome")
    assert caught.value.code == "BROWSER_NOT_FOUND"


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


def test_build_preflight_disabled_returns_none(monkeypatch):
    from modules.precheck import build_preflight
    monkeypatch.delenv("BANNED_CHANNEL_USERNAME", raising=False)
    monkeypatch.delenv("BANNED_CHANNEL_PASSWORD", raising=False)
    # 显式关闭 → 返回 None（跳过，不阻断建品）
    assert build_preflight(page=None, inputs={"precheckEnabled": False}) is None


def test_build_preflight_requires_shop_name():
    from modules.precheck import build_preflight
    # 禁售凭据已内置默认值，开启检查但无 shopName 且无 page 可读取 → 报店铺名称为空
    with pytest.raises(ValueError):
        build_preflight(page=None, inputs={"precheckEnabled": True})


def test_check_one_product_skips_without_price_credentials(monkeypatch):
    import pandas as pd
    from modules.precheck import check_one_product
    monkeypatch.delenv("PRICE_PRECHECK_AUTH", raising=False)
    row = pd.Series({"商品ID": "123", "规格": "20mg*6粒", "价格": "12.5"})
    passed, reason = check_one_product(row, "jd", shop_name="某店")
    assert passed is True
    assert reason == ""


@pytest.mark.parametrize("count", [1, 2])
def test_publish_feedback_preserves_details(monkeypatch, count):
    from types import SimpleNamespace
    from modules.catalog import FlowError
    from modules.selectors import PUBLISH_ERRORS_JS
    from workflows.jd import HealthPage

    detail = "校验异常!内部错误码:25213，搜索关键字信息包含敏感词，请删除或修改后再提交。" * 5
    errors = [{"field": f"{i + 1}、处方药搜索关键词", "message": detail}
              for i in range(count)]
    page = HealthPage(SimpleNamespace(url="https://example.test/edit"), SimpleNamespace(info=lambda *a, **kw: None))
    monkeypatch.setattr(page, "_js", lambda script: {"panelFound": True, "errors": errors}
                        if script == PUBLISH_ERRORS_JS else {})
    monkeypatch.setattr(page, "_click_button_scrolled", lambda target: True)
    monkeypatch.setattr(page, "_locate", lambda *a, **kw: {"state": "none"})
    monkeypatch.setattr(page, "sleep", lambda *a: None)
    with pytest.raises(FlowError) as caught:
        page.save(publish=True)
    assert caught.value.code == "PUBLISH_FAILED"
    assert detail in str(caught.value)
    for error in errors:
        assert error["field"] in str(caught.value)


def test_publish_waits_for_feedback_details(monkeypatch):
    from types import SimpleNamespace
    from modules.selectors import PUBLISH_ERRORS_JS, ERRORS_JS
    from workflows.jd import HealthPage
    import workflows.jd as jd

    responses = iter([
        {"panelFound": True, "errors": []},
        {"panelFound": True, "errors": [{"field": "搜索关键词", "message": "校验异常25213"}]},
    ])
    page = HealthPage(SimpleNamespace(url="https://example.test/edit"), None)

    def read(script):
        assert script != ERRORS_JS
        return next(responses) if script == PUBLISH_ERRORS_JS else {}

    monkeypatch.setattr(page, "_js", read)
    monkeypatch.setattr(jd.time, "sleep", lambda _: None)
    ok, info = page._verify_publish(True)
    assert not ok
    assert "搜索关键词：校验异常25213" in info["reason"]


@pytest.mark.parametrize("publish", [True, False])
def test_publish_without_feedback_keeps_success_detection(monkeypatch, publish):
    from types import SimpleNamespace
    from modules.selectors import PUBLISH_ERRORS_JS, SAVE_SUCCESS_JS
    from workflows.jd import HealthPage

    page = HealthPage(SimpleNamespace(url="https://example.test/edit"), None)
    monkeypatch.setattr(page, "_js", lambda script:
                        {"panelFound": False, "errors": []} if script == PUBLISH_ERRORS_JS
                        else {"msgs": ["保存成功"]} if script == SAVE_SUCCESS_JS else {})
    ok, info = page._verify_publish(publish)
    assert ok
    assert info["toast"] == "保存成功"


def test_wait_new_product_row_returns_immediately_when_found(monkeypatch):
    from types import SimpleNamespace
    from workflows.jd import HealthPage

    page = HealthPage(SimpleNamespace(), SimpleNamespace(info=lambda *a, **kw: None))
    result = {"state": "ok", "rowIndex": 1}
    monkeypatch.setattr(page, "_js", lambda *a, **kw: result)
    monkeypatch.setattr(page, "sleep", lambda *a: (_ for _ in ()).throw(AssertionError("unexpected sleep")))
    assert page._wait_new_product_row("品牌通用名", timeout=30) is result


def test_wait_new_product_row_times_out_without_matching_row(monkeypatch):
    from types import SimpleNamespace
    from modules.catalog import FlowError
    from workflows.jd import HealthPage
    import workflows.jd as jd

    page = HealthPage(SimpleNamespace(), None)
    clock = iter([0, 0, 31, 31])
    monkeypatch.setattr(page, "_js", lambda *a, **kw: {"state": "no-today-empty"})
    monkeypatch.setattr(jd.time, "monotonic", lambda: next(clock))
    with pytest.raises(FlowError) as caught:
        page._wait_new_product_row("品牌通用名", timeout=30)
    assert caught.value.code == "PRODUCT_LIST_TIMEOUT"


def test_ambiguous_build_candidates_are_preserved(monkeypatch):
    from types import SimpleNamespace
    from modules.catalog import FlowError
    from workflows.jd import HealthPage

    candidates = [
        "品牌：甲；通用名：药品甲；批准文号：国药准字A；规格：10mg；厂家：甲药厂",
        "品牌：乙；通用名：药品乙；批准文号：国药准字A；规格：20mg；厂家：乙药厂",
    ]
    logger = SimpleNamespace(warning=lambda *a, **kw: None)
    page = HealthPage(SimpleNamespace(), logger)
    structured = [{"brand": "甲", "commonName": "药品甲", "approval": "国药准字A",
                   "spec": "10mg", "text": candidates[0], "matched": False},
                  {"brand": "乙", "commonName": "药品乙", "approval": "国药准字A",
                   "spec": "20mg", "text": candidates[1], "matched": False}]
    monkeypatch.setattr(page, "_locate", lambda *a, **kw: {
        "state": "no-exact-match", "count": len(structured),
        "matchedCount": 0, "rows": structured,
    })

    with pytest.raises(FlowError) as caught:
        page._click_build("国药准字A", criteria={"approval": "国药准字A", "spec": "20mg"})

    assert caught.value.code == "STD_BUILD_AMBIGUOUS"
    assert "1、品牌：甲；通用名：药品甲；批准文号：国药准字A；规格：10mg" in str(caught.value)
    assert "2、品牌：乙；通用名：药品乙；批准文号：国药准字A；规格：20mg" in str(caught.value)


def test_publish_feedback_without_details_times_out(monkeypatch):
    from types import SimpleNamespace
    from modules.selectors import PUBLISH_ERRORS_JS
    from workflows.jd import HealthPage
    import workflows.jd as jd

    clock = iter([0, 0, 13])
    page = HealthPage(SimpleNamespace(url="https://example.test/edit"), None)
    monkeypatch.setattr(jd.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(jd.time, "sleep", lambda _: None)
    monkeypatch.setattr(page, "_js", lambda script:
                        {"panelFound": True, "errors": []} if script == PUBLISH_ERRORS_JS else {})
    monkeypatch.setattr(page, "_errors", lambda *a: None)
    ok, info = page._verify_publish(True)
    assert not ok
    assert info["reason"] == "报错反馈面板已出现，但未读取到具体原因"

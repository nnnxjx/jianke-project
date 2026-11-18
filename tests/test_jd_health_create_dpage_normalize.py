# -*- coding: utf-8 -*-
"""商品规格归一化：文本归一化客户端 + 基准+预热批量调用 + 建品流程接入单测。"""
from __future__ import annotations

import importlib.util
import sys
import types
from contextlib import contextmanager
from pathlib import Path

import pandas as pd
import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DPAGE_DIR = ROOT / "src" / "jd_health_create_dpage"

from src.jd_health_create_dpage import excel as dpage_excel  # noqa: E402
from src.jd_health_create_dpage import spec_normalize  # noqa: E402

SOURCE_TEXT = "呈绿达克罗宁 他达拉非片 5mg*14片*2板"
NORMALIZED_SPEC = "5mg*14片*2板"


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.payload = payload if payload is not None else {}
        self.content = b"{}"

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class FakeSession:
    """按调用顺序返回 responses，最后一个响应会被后续调用复用。"""

    def __init__(self, *responses):
        self.responses = list(responses) or [FakeResponse()]
        self.calls = []

    def post(self, url, json=None, timeout=None):
        self.calls.append((url, json, timeout))
        response = (self.responses.pop(0) if len(self.responses) > 1
                    else self.responses[0])
        if isinstance(response, Exception):
            raise response
        return response


def ok_payload(spec=NORMALIZED_SPEC, text=SOURCE_TEXT, index=0, cache_hit=False):
    item = {
        "text": text,
        "normalized": {
            "brand": "呈绿达克罗宁",
            "commonName": "他达拉非片",
            "spec": spec,
        },
        "cacheHit": cache_hit,
    }
    if index is not None:
        item["index"] = index
    return {"success": True, "total": 1, "results": [item], "errors": []}


def candidate(index=1, spec="5mg*14片*2板"):
    return {
        "index": index,
        "text": "整行文本",
        "dataText": "整行文本",
        "cells": [],
        "fields": {"brand": "呈绿达克罗宁", "commonName": "他达拉非片",
                   "spec": spec},
        "hasBuild": True,
        "matchesApproval": True,
    }


# ------------------------------------------------------------ 文本拼接
@pytest.mark.parametrize("row,expected", [
    ({"品牌": "呈绿达克罗宁", "通用名": "他达拉非片",
      "商品规格": "5mg*14片*2板"}, SOURCE_TEXT),
    ({"品牌": "呈绿达克罗宁", "通用名": None,
      "商品规格": " 5mg*14片*2板 "}, "呈绿达克罗宁 5mg*14片*2板"),
    ({"品牌": " nan ", "通用名": "他达拉非片",
      "商品规格": "5mg*14片*2板"}, "他达拉非片 5mg*14片*2板"),
])
def test_build_normalize_text_joins_excel_fields(row, expected):
    assert spec_normalize.build_normalize_text(row) == expected


@pytest.mark.parametrize("row", [
    {},
    {"品牌": "nan", "通用名": None, "商品规格": "  "},
])
def test_build_normalize_text_rejects_empty(row):
    with pytest.raises(spec_normalize.NormalizeError) as exc:
        spec_normalize.build_normalize_text(row)
    assert exc.value.code == "TEXT_EMPTY"


def test_build_candidate_text_uses_header_fields():
    row = candidate(spec="0.25g*10粒*5板")
    assert spec_normalize.build_candidate_text(row) == (
        "呈绿达克罗宁 他达拉非片 0.25g*10粒*5板")


@pytest.mark.parametrize("row", [
    {},
    {"fields": None},
    {"fields": {"brand": "", "commonName": "nan", "spec": None}},
])
def test_build_candidate_text_skips_incomplete(row):
    assert spec_normalize.build_candidate_text(row) == ""


@pytest.mark.parametrize("spec,dirty", [
    ("330mg*270粒*270粒*1", True),
    ("5mg*14片*2板", False),
    ("", True),
])
def test_looks_dirty(spec, dirty):
    assert spec_normalize._looks_dirty(spec) is dirty


# ------------------------------------------------------------ 单条接口客户端
def test_normalize_text_posts_single_text_payload():
    session = FakeSession(FakeResponse(payload=ok_payload()))

    result = spec_normalize.normalize_text(
        SOURCE_TEXT, base_url="http://price-pulse.test/", session=session)

    assert session.calls == [
        ("http://price-pulse.test/api/rpa/normalize",
         {"text": SOURCE_TEXT}, spec_normalize.DEFAULT_TIMEOUT)
    ]
    assert result.text == SOURCE_TEXT
    assert result.spec == NORMALIZED_SPEC
    assert result.brand == "呈绿达克罗宁"
    assert result.common_name == "他达拉非片"
    assert result.cache_hit is False


def test_normalize_text_reads_base_url_from_env(monkeypatch):
    monkeypatch.setenv(spec_normalize.BASE_URL_ENV, "http://env.test")
    session = FakeSession(FakeResponse(payload=ok_payload()))
    spec_normalize.normalize_text(SOURCE_TEXT, session=session)
    assert session.calls[0][0] == "http://env.test/api/rpa/normalize"


def test_normalize_text_accepts_response_without_index():
    session = FakeSession(FakeResponse(payload=ok_payload(index=None)))
    assert spec_normalize.normalize_text(SOURCE_TEXT, session=session).spec == NORMALIZED_SPEC


def test_normalize_text_rejects_empty_text():
    with pytest.raises(spec_normalize.NormalizeError) as exc:
        spec_normalize.normalize_text("  ", session=FakeSession(FakeResponse()))
    assert exc.value.code == "TEXT_EMPTY"


def test_normalize_text_maps_400_to_too_many_items():
    payload = {"detail": {"code": "TOO_MANY_ITEMS", "message": "单次最多 200 个文本"}}
    session = FakeSession(FakeResponse(status_code=400, payload=payload))
    with pytest.raises(spec_normalize.NormalizeError) as exc:
        spec_normalize.normalize_text(SOURCE_TEXT, session=session)
    assert exc.value.code == "TOO_MANY_ITEMS"
    assert str(exc.value) == "单次最多 200 个文本"


@pytest.mark.parametrize("status,payload,code", [
    (502, {}, "UPSTREAM_ERROR"),
    (503, {"detail": {"code": "SERVICE_DOWN", "message": "8005 不可达"}},
     "SERVICE_DOWN"),
])
def test_normalize_text_maps_http_error(status, payload, code):
    session = FakeSession(FakeResponse(status_code=status, payload=payload))
    with pytest.raises(spec_normalize.NormalizeError) as exc:
        spec_normalize.normalize_text(SOURCE_TEXT, session=session)
    assert exc.value.code == code


def test_normalize_text_raises_error_item_returned_with_http_200():
    payload = {"success": True, "total": 1, "results": [],
               "errors": [{"index": 0, "text": SOURCE_TEXT,
                           "code": "NORMALIZE_ERROR", "message": "8005 调用超时"}]}
    session = FakeSession(FakeResponse(payload=payload))
    with pytest.raises(spec_normalize.NormalizeError) as exc:
        spec_normalize.normalize_text(SOURCE_TEXT, session=session)
    assert exc.value.code == "NORMALIZE_ERROR"


@pytest.mark.parametrize("payload", [
    ok_payload(spec=None),
    ok_payload(spec="  "),
    {"success": True, "total": 1, "results": [{"index": 0, "text": SOURCE_TEXT}],
     "errors": []},
    {"success": True, "total": 1, "results": [], "errors": []},
])
def test_normalize_text_rejects_missing_spec(payload):
    session = FakeSession(FakeResponse(payload=payload))
    with pytest.raises(spec_normalize.NormalizeError) as exc:
        spec_normalize.normalize_text(SOURCE_TEXT, session=session)
    assert exc.value.code in {"SPEC_NORMALIZE_EMPTY", "UPSTREAM_ERROR"}


@pytest.mark.parametrize("failure", [
    requests.ConnectionError("connect timeout"),
    ValueError("bad json"),
])
def test_normalize_text_wraps_transport_failure(failure):
    response = (failure if isinstance(failure, requests.RequestException)
                else FakeResponse(payload=failure))
    session = FakeSession(response)
    with pytest.raises(spec_normalize.NormalizeError) as exc:
        spec_normalize.normalize_text(SOURCE_TEXT, session=session)
    assert exc.value.code == "UPSTREAM_ERROR"


def test_with_normalized_spec_replaces_only_spec_column():
    row = pd.Series({"商品ID": "902412", "商品规格": "5mg*14片*2板 ",
                     "规格": "1", "批准文号": "国药准字H20240001"})
    normalized = spec_normalize.NormalizedProduct(
        text=SOURCE_TEXT, spec=NORMALIZED_SPEC, brand="呈绿达克罗宁",
        common_name="他达拉非片", cache_hit=True)
    updated = spec_normalize.with_normalized_spec(row, normalized)
    assert updated["商品规格"] == NORMALIZED_SPEC
    assert updated["批准文号"] == "国药准字H20240001"
    assert row["商品规格"] == "5mg*14片*2板 "


# ------------------------------------------------------------ 基准 + 预热
def test_first_result_only_reads_index_zero():
    payload = {"success": True, "total": 2, "errors": [],
               "results": [{"index": 0, "text": SOURCE_TEXT,
                            "normalized": {"brand": "A", "commonName": "B",
                                           "spec": NORMALIZED_SPEC},
                            "cacheHit": True},
                           {"index": 1, "text": "别的行",
                            "normalized": {"brand": "X", "commonName": "Y",
                                           "spec": "错误的规格"},
                            "cacheHit": False}]}
    result = spec_normalize._first_result(payload, SOURCE_TEXT)
    assert result.spec == NORMALIZED_SPEC
    assert result.cache_hit is True


def test_first_result_rejects_upstream_fallback():
    payload = {"success": True, "total": 1, "errors": [],
               "results": [{"index": 0, "text": SOURCE_TEXT,
                            "normalized": {"brand": None, "commonName": SOURCE_TEXT,
                                           "spec": None},
                            "cacheHit": False}]}
    with pytest.raises(spec_normalize.NormalizeError) as exc:
        spec_normalize._first_result(payload, SOURCE_TEXT)
    assert exc.value.code == "UPSTREAM_FALLBACK"


def test_warmup_puts_baseline_first_and_ignores_candidate_results():
    payload = {"success": True, "total": 2, "errors": [],
               "results": [{"index": 0, "text": SOURCE_TEXT,
                            "normalized": {"brand": "A", "commonName": "B",
                                           "spec": NORMALIZED_SPEC},
                            "cacheHit": False},
                           {"index": 1, "text": "候选",
                            "normalized": {"brand": "X", "commonName": "Y",
                                           "spec": "不要用它"},
                            "cacheHit": False}]}
    session = FakeSession(FakeResponse(payload=payload))

    result = spec_normalize.normalize_with_warmup(
        SOURCE_TEXT, [candidate(1, spec="0.25g*10粒*5板")], session=session)

    assert result.spec == NORMALIZED_SPEC
    assert session.calls[0][1]["text"][0] == SOURCE_TEXT
    assert session.calls[0][1]["text"][1] == (
        "呈绿达克罗宁 他达拉非片 0.25g*10粒*5板")


def test_warmup_shards_when_candidates_exceed_199():
    rows = [candidate(i, spec=f"5mg*{i}片") for i in range(250)]
    session = FakeSession(FakeResponse(payload=ok_payload()))
    spec_normalize.normalize_with_warmup(SOURCE_TEXT, rows, session=session)

    assert len(session.calls) == 2
    assert len(session.calls[0][1]["text"]) == spec_normalize.BATCH_LIMIT
    assert session.calls[0][1]["text"][0] == SOURCE_TEXT
    assert len(session.calls[1][1]["text"]) == 51
    assert session.calls[1][1]["text"][0] == "呈绿达克罗宁 他达拉非片 5mg*199片"


def test_warmup_ignores_failed_warmup_shards():
    rows = [candidate(i, spec=f"5mg*{i}片") for i in range(250)]
    session = FakeSession(FakeResponse(payload=ok_payload()),
                          requests.ConnectionError("预热片失败"))
    result = spec_normalize.normalize_with_warmup(SOURCE_TEXT, rows, session=session)
    assert result.spec == NORMALIZED_SPEC


def test_warmup_falls_back_to_single_when_first_batch_fails():
    session = FakeSession(FakeResponse(status_code=502, payload={}),
                          FakeResponse(payload=ok_payload()))
    result = spec_normalize.normalize_with_warmup(
        SOURCE_TEXT, [candidate(1)], session=session)
    assert result.spec == NORMALIZED_SPEC
    assert session.calls[1][1] == {"text": SOURCE_TEXT}


def test_warmup_skips_rows_without_complete_text():
    session = FakeSession(FakeResponse(payload=ok_payload()))
    spec_normalize.normalize_with_warmup(
        SOURCE_TEXT, [{"fields": {}}, candidate(1, spec="0.25g*10粒*5板")],
        session=session)
    assert session.calls[0][1]["text"] == [
        SOURCE_TEXT, "呈绿达克罗宁 他达拉非片 0.25g*10粒*5板"]


class Recorder:
    def __init__(self):
        self.events = []
        self.records = []

    def info(self, event, message, **fields):
        self.events.append(("info", event))
        self.records.append(("info", event, message, fields))

    def warning(self, event, message, **fields):
        self.events.append(("warning", event))
        self.records.append(("warning", event, message, fields))


def test_warmup_warns_on_dirty_cache_hit():
    payload = ok_payload(spec="330mg*270粒*270粒*1", cache_hit=True)
    logger = Recorder()
    spec_normalize.normalize_with_warmup(
        SOURCE_TEXT, [], session=FakeSession(FakeResponse(payload=payload)),
        logger=logger)
    assert ("warning", "normalize.dirty_cache") in logger.events


def test_warmup_deduplicates_baseline_and_repeated_candidates():
    """实测日志：text[0] 与某条采集行完全相同，必须去掉；采集行之间重复也去掉。"""
    rows = [
        candidate(1),                          # 与 Excel 基准完全相同
        candidate(2, spec="0.25g*10粒*5板"),
        candidate(3, spec="0.25g*10粒*5板"),   # 采集行之间重复
        {"fields": {}},                        # 拼不出来，跳过
    ]
    session = FakeSession(FakeResponse(payload=ok_payload()))
    logger = Recorder()
    spec_normalize.normalize_with_warmup(
        SOURCE_TEXT, rows, session=session, logger=logger)

    assert session.calls[0][1]["text"] == [
        SOURCE_TEXT, "呈绿达克罗宁 他达拉非片 0.25g*10粒*5板"]
    summary = [r for r in logger.records if r[1] == "normalize.warmup"][0]
    assert summary[3]["warmupCount"] == 1
    assert summary[3]["duplicateCount"] == 2
    assert "去重跳过 2 条" in summary[2]


def test_warmup_logs_actual_request_texts():
    """日志里能看到拼好之后真正发给接口的 text 数组（基准在第 0 位）。"""
    rows = [candidate(i, spec=f"5mg*{i}片") for i in range(5)]
    logger = Recorder()
    spec_normalize.normalize_with_warmup(
        SOURCE_TEXT, rows,
        session=FakeSession(FakeResponse(payload=ok_payload())), logger=logger)

    reqs = [r for r in logger.records if r[1] == "normalize.request_texts"]
    assert len(reqs) == 1
    fields = reqs[0][3]
    expected = [SOURCE_TEXT] + [spec_normalize.build_candidate_text(r) for r in rows]
    assert fields["texts"] == expected
    assert fields["count"] == 6
    assert fields["baseline"] == SOURCE_TEXT
    assert fields["batch"] == 1 and fields["offset"] == 0
    assert SOURCE_TEXT in reqs[0][2]
    assert expected[-1] in reqs[0][2]

    summary = [r for r in logger.records if r[1] == "normalize.warmup"]
    assert summary[0][3]["baselineText"] == SOURCE_TEXT
    assert summary[0][3]["warmupCount"] == 5


def test_warmup_logs_every_shard_and_splits_long_batches():
    """超过 199 条时要分片发送，每个分片、每一段的文本都必须打印全。"""
    rows = [candidate(i, spec=f"5mg*{i}片") for i in range(250)]
    logger = Recorder()
    spec_normalize.normalize_with_warmup(
        SOURCE_TEXT, rows,
        session=FakeSession(FakeResponse(payload=ok_payload())), logger=logger)

    reqs = [r for r in logger.records if r[1] == "normalize.request_texts"]
    assert {r[3]["batch"] for r in reqs} == {1, 2}
    assert all(len(r[3]["texts"]) <= spec_normalize.LOG_TEXT_CHUNK for r in reqs)
    logged = [text for r in reqs for text in r[3]["texts"]]
    assert logged[0] == SOURCE_TEXT
    assert len(logged) == 251                       # 基准 1 + 预热 250
    assert logged[-1] == spec_normalize.build_candidate_text(rows[-1])


# ------------------------------------------------------------ 流程接入
class FakeLogger:
    def __init__(self):
        self.events = []

    def info(self, event, message, **fields):
        self.events.append((event, message, fields))

    @contextmanager
    def step(self, _code, _label):
        yield


class FakePage:
    max_spec_num = 1

    def __init__(self):
        self.create_specs = []
        self.spec_specs = []
        self.saved = False
        self.search_results = []
        self.collected = False

    def collect_std_candidates(self, row):
        self.collected = True
        return self.search_results

    def create_by_approval(self, row):
        self.create_specs.append(row.get("商品规格"))

    def fill_create_price(self, row, specs):
        pass

    def back_and_edit(self):
        pass

    def fill_keyword_and_huohao(self, product_id, row=None):
        pass

    def fill_specs(self, row, specs):
        self.spec_specs.append(row.get("商品规格"))

    def enable_merchant_sku(self):
        pass

    def fill_sku_rows(self, specs):
        pass

    def select_dropdown(self, label, option, scope=None):
        return True

    def fill_package_size(self):
        return True

    def save(self, publish=False):
        self.saved = True


def _load_main(monkeypatch):
    """用假 rpa_sdk 加载 main.py：它是一组平铺模块，需把目录加进 sys.path。"""
    fake_sdk = types.ModuleType("rpa_sdk")
    fake_sdk.browser = types.SimpleNamespace()
    fake_sdk.log = types.SimpleNamespace()
    monkeypatch.setitem(sys.modules, "rpa_sdk", fake_sdk)
    monkeypatch.setitem(sys.modules, "spec_normalize", spec_normalize)
    monkeypatch.syspath_prepend(str(DPAGE_DIR))
    spec = importlib.util.spec_from_file_location(
        "dpage_main_under_test", DPAGE_DIR / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sample_row():
    return pd.Series({"商品ID": "902412", "品牌": "呈绿达克罗宁",
                      "通用名": "他达拉非片", "商品规格": "5mg*14片*2板 ",
                      "规格": "1", "价格": "10", "库存": "5"})


def _fake_warmup(monkeypatch, module, seen):
    def fake(text, candidates, **_kwargs):
        seen["text"] = text
        seen["candidates"] = candidates
        return spec_normalize.NormalizedProduct(
            text=text, spec=NORMALIZED_SPEC, brand="呈绿达克罗宁",
            common_name="他达拉非片", cache_hit=False)

    monkeypatch.setattr(module, "normalize_with_warmup", fake)


def test_run_row_collects_normalizes_writes_back_then_builds(monkeypatch):
    module = _load_main(monkeypatch)
    seen = {}
    _fake_warmup(monkeypatch, module, seen)
    page, logger = FakePage(), FakeLogger()
    page.search_results = [candidate(1)]
    row = sample_row()
    written = []

    module.run_row(page, row, 0, 1, logger, publish=True,
                   on_normalized=lambda spec: written.append(spec))

    assert page.collected is True
    assert seen["text"] == SOURCE_TEXT
    assert seen["candidates"] == page.search_results
    assert written == [NORMALIZED_SPEC]
    assert page.create_specs == [NORMALIZED_SPEC]
    assert page.spec_specs == [NORMALIZED_SPEC]
    assert page.saved is True
    assert row["商品规格"] == "5mg*14片*2板 "


def test_run_row_blocks_when_baseline_normalize_fails(monkeypatch):
    module = _load_main(monkeypatch)

    def fail(*_args, **_kwargs):
        raise spec_normalize.NormalizeError("NORMALIZE_ERROR", "8005 调用超时")

    monkeypatch.setattr(module, "normalize_with_warmup", fail)
    page, logger = FakePage(), FakeLogger()
    written = []

    with pytest.raises(module.FlowError) as exc:
        module.run_row(page, sample_row(), 0, 1, logger, publish=True,
                       on_normalized=lambda spec: written.append(spec))

    assert exc.value.code == "NORMALIZE_ERROR"
    assert written == []
    assert page.create_specs == []


def test_write_results_persists_overwritten_spec_with_result(tmp_path, monkeypatch):
    pytest.importorskip("openpyxl")
    module = _load_main(monkeypatch)
    _fake_warmup(monkeypatch, module, {})
    path = tmp_path / "jd.xlsx"
    df = pd.DataFrame([sample_row()])
    df["结果"] = ""

    def writeback(spec):
        df.at[0, "商品规格"] = spec

    module.run_row(FakePage(), df.iloc[0].copy(), 0, 1, FakeLogger(),
                   publish=True, on_normalized=writeback)
    df.at[0, "结果"] = "上传成功"
    dpage_excel.write_results(str(path), df)

    saved = pd.read_excel(path, dtype=str)
    assert saved.at[0, "商品规格"] == NORMALIZED_SPEC
    assert saved.at[0, "结果"] == "上传成功"
    assert saved.at[0, "商品ID"] == "902412"


# ------------------------------------------------------------ mg→g 后处理
@pytest.mark.parametrize("src,expected", [
    ("100mg*24片", "0.1g*24片"),          # 边界 100 也转
    ("150mg*20粒", "0.15g*20粒"),
    ("270mg*24粒", "0.27g*24粒"),
    ("1000mg*60粒", "1g*60粒"),           # 整数 g 去小数
    ("80mg*12粒", "80mg*12粒"),           # <100 原样
    ("40mg*30粒", "40mg*30粒"),
    ("0.5mg*30片", "0.5mg*30片"),         # 小数 mg 扩展，<100 保留
    ("1mg*20片", "1mg*20片"),
    ("10g*10袋", "10g*10袋"),             # 无 mg 不动
    ("13ml", "13ml"),
    ("5ml:5mg", "5ml:5mg"),               # 带冒号复合不动
    ("50μg*60揿", "50μg*60揿"),           # 揿 不在后缀集，不动
    ("(0.15mg：20μg)*21片/板", "(0.15mg：20μg)*21片/板"),  # mg 后非 *数字粒
    ("", ""),
])
def test_convert_mg_spec(src, expected):
    assert spec_normalize.convert_mg_spec(src) == expected


def test_convert_mg_spec_handles_multiple_and_mixed():
    """整串多匹配 + 混合格式：命中转 g，未命中原样保留。"""
    out = spec_normalize.convert_mg_spec(
        "100mg*24片 150mg*20粒 80mg*12粒 0.5mg*30片 5ml:5mg 10g*10袋")
    assert out == ("0.1g*24片 0.15g*20粒 80mg*12粒 "
                   "0.5mg*30片 5ml:5mg 10g*10袋")


def test_normalize_text_applies_mg_to_g():
    session = FakeSession(FakeResponse(payload=ok_payload(spec="100mg*24片")))
    result = spec_normalize.normalize_text(SOURCE_TEXT, session=session)
    assert result.spec == "0.1g*24片"


def test_first_result_applies_mg_to_g():
    payload = {"success": True, "total": 1, "errors": [],
               "results": [{"index": 0, "text": SOURCE_TEXT,
                            "normalized": {"brand": "A", "commonName": "B",
                                           "spec": "100mg*24片"},
                            "cacheHit": False}]}
    result = spec_normalize._first_result(payload, SOURCE_TEXT)
    assert result.spec == "0.1g*24片"


def test_warmup_applies_mg_to_g():
    session = FakeSession(FakeResponse(payload=ok_payload(spec="100mg*24片")))
    result = spec_normalize.normalize_with_warmup(
        SOURCE_TEXT, [], session=session)
    assert result.spec == "0.1g*24片"

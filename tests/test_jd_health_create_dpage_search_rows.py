# -*- coding: utf-8 -*-
"""标品库跨页采集：只读 JS 解析、翻页循环与建品阶段拆分的单测。"""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DPAGE_DIR = ROOT / "src" / "jd_health_create_dpage"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(DPAGE_DIR) not in sys.path:
    sys.path.insert(0, str(DPAGE_DIR))

import jd_selectors as selectors  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "dpage_page_under_test", DPAGE_DIR / "page.py")
dpage_page = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dpage_page)


class FakeLogger:
    def __init__(self):
        self.events = []

    def info(self, event, message, **fields):
        self.events.append(("info", event, message, fields))

    def warning(self, event, message, **fields):
        self.events.append(("warning", event, message, fields))

    def error(self, event, message, **fields):
        self.events.append(("error", event, message, fields))


def make_page():
    browser = types.SimpleNamespace(get=lambda url: None, run_js=lambda script: {})
    logger = FakeLogger()
    return dpage_page.HealthPage(browser, logger), logger


def search_payload(rows=None):
    return {"state": "ok", "scope": "tbody", "count": len(rows or []),
            "headers": ["品牌", "药品通用名", "规格", "批准文号", "操作"],
            "rows": rows if rows is not None else []}


def raw_row(index, text, spec="5mg*14片*2板", fields=None):
    return {
        "index": index,
        "text": text,
        "dataText": text,
        "cells": ["呈绿达克罗宁", "他达拉非片", spec, "国药准字H1", "建品"],
        "fields": fields if fields is not None else {
            "brand": "呈绿达克罗宁", "commonName": "他达拉非片", "spec": spec},
        "hasBuild": True,
        "matchesApproval": True,
    }


def test_collect_current_page_keeps_all_rows_and_fields(monkeypatch):
    hp, _ = make_page()
    payload = search_payload([
        raw_row(1, "第1行 5mg*14片*2板"),
        raw_row(2, "第2行 0.25g*10粒*5板", spec="0.25g*10粒*5板"),
    ])
    seen = {}

    def fake_js_keep(tpl, **kw):
        seen["tpl"] = tpl
        seen["kw"] = kw
        return payload

    monkeypatch.setattr(hp, "_js_keep", fake_js_keep)

    rows = hp._collect_current_page("国药准字H1", 2)

    assert seen["tpl"] is selectors.SEARCH_ROWS_JS
    assert seen["kw"] == {"approval": "国药准字H1"}
    assert [row["page"] for row in rows] == [2, 2]
    assert [row["rowInPage"] for row in rows] == [1, 2]
    assert rows[1]["fields"]["spec"] == "0.25g*10粒*5板"
    assert rows[0]["hasBuild"] is True


def test_collect_current_page_cleans_blank_rows(monkeypatch):
    hp, _ = make_page()
    payload = search_payload([None, {"text": "  "}, raw_row(3, "有效行")])
    monkeypatch.setattr(hp, "_js_keep", lambda *a, **kw: payload)

    rows = hp._collect_current_page("", 1)

    assert len(rows) == 1
    assert rows[0]["rowInPage"] == 3
    assert rows[0]["dataText"] == "有效行"


def test_collect_search_results_walks_pages_and_resets(monkeypatch):
    hp, _ = make_page()
    pages = {
        1: [{"text": "第1页唯一行", "page": 1, "rowInPage": 1}],
        2: [{"text": "第2页唯一行", "page": 2, "rowInPage": 1}],
        3: [{"text": "第3页唯一行", "page": 3, "rowInPage": 1}],
    }
    states = [
        {"state": "ok", "page": "1", "hasNext": True, "disabled": False},
        {"state": "ok", "page": "2", "hasNext": True, "disabled": False},
        {"state": "ok", "page": "3", "hasNext": True, "disabled": True},
    ]
    clicked, reset = [], []

    monkeypatch.setattr(hp, "_collect_current_page",
                        lambda approval, page_no: pages.get(page_no, []))
    monkeypatch.setattr(hp, "_js", lambda *a, **kw: states.pop(0))
    monkeypatch.setattr(hp, "_click_mark",
                        lambda attr, value: clicked.append((attr, value)) or True)
    monkeypatch.setattr(hp, "_wait_page_changed", lambda fp, bp: True)
    monkeypatch.setattr(hp, "_reset_to_first_page",
                        lambda approval: reset.append(approval) or True)

    rows = hp.collect_search_results("国药准字H1")

    assert [row["text"] for row in rows] == [
        "第1页唯一行", "第2页唯一行", "第3页唯一行"]
    assert [row["page"] for row in rows] == [1, 2, 3]
    assert [row["index"] for row in rows] == [1, 2, 3]
    assert clicked == [("pg", "next"), ("pg", "next")]
    assert reset == ["国药准字H1"]
    assert hp.search_results is rows


@pytest.mark.parametrize("state,click_ok,wait_ok,expected_pages", [
    ({"hasNext": True, "disabled": True}, True, True, 1),
    ({"hasNext": False, "disabled": False}, True, True, 1),
    ({"hasNext": True, "disabled": False}, False, True, 1),
    ({"hasNext": True, "disabled": False}, True, False, 1),
])
def test_collect_search_results_stops_conditions(
        monkeypatch, state, click_ok, wait_ok, expected_pages):
    hp, _ = make_page()
    calls = []
    monkeypatch.setattr(hp, "_collect_current_page",
                        lambda approval, page_no: calls.append(page_no) or
                        [{"text": f"第{page_no}页"}])
    monkeypatch.setattr(hp, "_js", lambda *a, **kw: dict(state))
    monkeypatch.setattr(hp, "_click_mark", lambda *a, **kw: click_ok)
    monkeypatch.setattr(hp, "_wait_page_changed", lambda *a, **kw: wait_ok)
    monkeypatch.setattr(hp, "_reset_to_first_page", lambda approval: True)

    hp.collect_search_results("H1")

    assert len(calls) == expected_pages


def test_collect_search_results_honours_max_pages(monkeypatch):
    hp, _ = make_page()
    calls = []
    monkeypatch.setattr(hp, "_collect_current_page",
                        lambda approval, page_no: calls.append(page_no) or
                        [{"text": f"第{page_no}页"}])
    monkeypatch.setattr(hp, "_js",
                        lambda *a, **kw: {"hasNext": True, "disabled": False})
    monkeypatch.setattr(hp, "_click_mark", lambda *a, **kw: True)
    monkeypatch.setattr(hp, "_wait_page_changed", lambda *a, **kw: True)
    monkeypatch.setattr(hp, "_reset_to_first_page", lambda approval: True)

    hp.collect_search_results("H1", max_pages=2)

    assert calls == [1, 2]


def test_collect_std_candidates_clears_stale_results(monkeypatch):
    hp, _ = make_page()
    hp.search_results = [{"text": "上一条商品"}]
    queries = []

    def fake_open(row, navigate=True, approval_only=False):
        queries.append((navigate, approval_only))
        return "国药准字H1"

    def fake_collect(approval):
        hp.search_results = [{"text": "本轮采集行"}]
        return hp.search_results

    monkeypatch.setattr(hp, "_open_and_query", fake_open)
    monkeypatch.setattr(hp, "collect_search_results", fake_collect)

    rows = hp.collect_std_candidates({"批准文号": "国药准字H1"})

    assert queries == [(True, True)]           # 采集阶段：导航 + 仅批准文号
    assert rows == [{"text": "本轮采集行"}]
    assert hp.search_results == rows


def test_create_by_approval_reuses_page_without_navigation(monkeypatch):
    hp, _ = make_page()
    queries, built = [], []
    monkeypatch.setattr(hp, "_open_and_query",
                        lambda row, navigate=True, approval_only=False:
                        queries.append((navigate, approval_only)) or "H1")
    monkeypatch.setattr(hp, "_click_build",
                        lambda approval: built.append(approval) or True)
    monkeypatch.setattr(hp, "sleep", lambda *a, **kw: None)

    assert hp.create_by_approval({"批准文号": "H1", "商品规格": "5mg*14片*2板"}) is True
    assert queries == [(False, False)]         # 建品阶段：不导航 + 四字段查询
    assert built == ["H1"]


def test_open_and_query_only_fills_approval_during_collection(monkeypatch):
    """采集阶段只填批准文号（国药准字），品牌/通用名/规格一个字都不写。"""
    hp, _ = make_page()
    fields = []
    monkeypatch.setattr(hp, "close_other_tabs", lambda: None)
    monkeypatch.setattr(hp, "dismiss_leave_modal", lambda: None)
    monkeypatch.setattr(hp, "sleep", lambda *a, **kw: None)
    monkeypatch.setattr(hp, "_fill_field",
                        lambda label, value: fields.append((label, value)) or True)
    monkeypatch.setattr(hp, "_click_query", lambda: True)
    monkeypatch.setattr(hp, "_wait_result_row", lambda approval, timeout=8: True)
    monkeypatch.setattr(hp, "page", types.SimpleNamespace(get=lambda url: None))
    row = {"批准文号": "国药准字H1", "品牌": "呈绿达克罗宁",
           "通用名": "他达拉非片", "商品规格": "5mg*14片*2板"}

    assert hp._open_and_query(row, navigate=True, approval_only=True) == "国药准字H1"
    assert fields == [("批准文号", "国药准字H1")]

    fields.clear()
    hp._open_and_query(row, navigate=False)
    assert [label for label, _ in fields] == [
        "品牌", "药品通用名", "批准文号", "规格"]
    assert fields[-1][1] == "5mg*14片*2板"


def test_collection_js_is_readonly_and_pagination_js_marks_next():
    assert "__APPROVAL__" in selectors.SEARCH_ROWS_JS
    assert "setAttribute" not in selectors.SEARCH_ROWS_JS
    assert ".click()" not in selectors.SEARCH_ROWS_JS
    assert "data-rpa-pg" in selectors.PAGINATION_JS
    assert "disabled" in selectors.PAGINATION_JS


def test_collection_js_maps_actual_header_names():
    """表头实测叫「药品通用名」：候选词显式列出，且精确相等优先于包含匹配。"""
    js = selectors.SEARCH_ROWS_JS
    assert "药品通用名" in js
    assert "商品品牌" in js and "包装规格" in js
    assert "h === key" in js


def test_build_js_reports_result_count_and_rows():
    assert "rowSet" in selectors.BUILD_JS
    assert "count: count" in selectors.BUILD_JS
    assert "rows: rows" in selectors.BUILD_JS


def test_click_build_raises_and_skips_click_when_multiple_results(monkeypatch):
    hp, logger = make_page()
    clicked = []
    monkeypatch.setattr(hp, "_locate",
                        lambda *a, **kw: {"state": "ok", "count": 2,
                                          "rows": ["行A 10ml*8支", "行B 10ml*10支"],
                                          "tag": "button", "text": "行A"})
    monkeypatch.setattr(hp, "_click_mark",
                        lambda attr, value: clicked.append((attr, value)) or True)

    with pytest.raises(dpage_page.FlowError) as exc:
        hp._click_build("国药准字H1")

    assert exc.value.code == "STD_BUILD_AMBIGUOUS"
    assert "2 条结果" in str(exc.value)
    assert "行A 10ml*8支" in str(exc.value)
    assert clicked == []
    assert any(event == "std.build_ambiguous" for _, event, _, _ in logger.events)


def test_click_build_clicks_when_single_result(monkeypatch):
    hp, _ = make_page()
    clicked = []
    monkeypatch.setattr(hp, "_locate",
                        lambda *a, **kw: {"state": "ok", "count": 1,
                                          "rows": ["行A 10ml*8支"]})
    monkeypatch.setattr(hp, "_click_mark",
                        lambda attr, value: clicked.append((attr, value)) or True)

    assert hp._click_build("国药准字H1") is True
    assert clicked == [("build", "1")]


def test_create_by_approval_stops_on_ambiguous_results(monkeypatch):
    hp, logger = make_page()
    monkeypatch.setattr(hp, "_open_and_query",
                        lambda row, navigate=False: "国药准字H1")

    def ambiguous(_approval):
        raise dpage_page.FlowError("STD_BUILD_AMBIGUOUS", "查询出 2 条结果，不唯一")

    monkeypatch.setattr(hp, "_click_build", ambiguous)
    monkeypatch.setattr(hp, "sleep", lambda *a, **kw: None)

    with pytest.raises(dpage_page.FlowError) as exc:
        hp.create_by_approval({"批准文号": "国药准字H1"})

    assert exc.value.code == "STD_BUILD_AMBIGUOUS"
    assert not any(event == "std.built" for _, event, _, _ in logger.events)

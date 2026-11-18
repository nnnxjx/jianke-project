from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from modules.selectors import STD_RESULT_ROW_JS, STD_SEARCH_CHECK_JS, STD_SEARCH_FIELD_JS
from workflows.jd import HealthPage, FlowError


class FakeLogger:
    def __init__(self):
        self.messages = []

    def __getattr__(self, _name):
        return lambda *args, **kwargs: self.messages.append((args, kwargs))


class FakeElement:
    def __init__(self, value=""):
        self.value = value
        self.scrolled = False

    def run_js(self, script):
        if "scrollIntoView" in script:
            self.scrolled = True
        elif "blur" in script:
            return None

    def input(self, value, clear=False):
        self.value = value


class FakePage:
    def __init__(self, element):
        self.element = element
        self.scripts = []

    def ele(self, selector, timeout=2):
        return self.element

    def run_js(self, script):
        self.scripts.append(script)
        return {"state": "ok", "values": {}}


def test_std_result_selector_matches_columns_exactly():
    assert ".jd-table__header thead th" in STD_RESULT_ROW_JS
    assert ".jd-table__body tbody tr" in STD_RESULT_ROW_JS
    assert "headers.findIndex" in STD_RESULT_ROW_JS
    assert "key(actual[name]) === key(expected[name])" in STD_RESULT_ROW_JS
    assert "matchedCount: hits.length" in STD_RESULT_ROW_JS


def test_std_search_selector_is_scoped_and_id_based():
    assert ".fit-pro-table-search-query-filter form.fit-pro-form-query-filter" in STD_SEARCH_FIELD_JS
    assert "stdIds" in STD_SEARCH_FIELD_JS
    assert "elementFromPoint" not in STD_SEARCH_FIELD_JS
    assert "topmost" not in STD_SEARCH_FIELD_JS
    assert "window.innerWidth" not in STD_SEARCH_FIELD_JS


def test_std_search_selector_rejects_ambiguous_inputs():
    assert "ambiguous-input" in STD_SEARCH_FIELD_JS
    assert "candidates.length !== 1" in STD_SEARCH_FIELD_JS


def test_std_search_check_requires_exact_values():
    assert "inp.value !== wanted" in STD_SEARCH_CHECK_JS
    assert "ambiguous-form" in STD_SEARCH_CHECK_JS


def test_std_search_fill_scrolls_same_handle_and_clears_value(monkeypatch):
    element = FakeElement("old value")
    page = FakePage(element)
    workflow = HealthPage(page, FakeLogger())
    monkeypatch.setattr("workflows.jd.time.sleep", lambda *_: None)
    monkeypatch.setattr(workflow, "_locate", lambda *_args, **_kwargs: {"state": "ok", "id": "brandName"})
    monkeypatch.setattr(workflow, "_marked", lambda *_args, **_kwargs: element)

    assert workflow._fill_std_search_field("品牌", "新品牌")
    assert element.scrolled
    assert element.value == "新品牌"


def test_std_search_check_stops_before_query_on_mismatch(monkeypatch):
    workflow = HealthPage(FakePage(FakeElement()), FakeLogger())
    monkeypatch.setattr(workflow.page, "run_js", lambda _script: {
        "state": "mismatch", "mismatches": ["品牌"]})
    try:
        workflow._check_std_search_fields({"品牌": "expected"})
    except FlowError as exc:
        assert exc.code == "STD_FORM_MISMATCH"
    else:
        raise AssertionError("mismatched query fields must stop submission")

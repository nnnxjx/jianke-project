from pathlib import Path
from contextlib import contextmanager
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import collect_fields as module


@pytest.mark.parametrize("path,product_id,expected", [
    (["保健食品/膳食营养补充食品", "维生素"], "906086", [("brand", "食品品牌"), ("nutrition",), ("next",)]),
    (["医疗器械", "敷料"], "896138", [("certificate", "械注准20260001"), ("brand", "器械品牌"), ("next",)]),
])
def test_validation_products_unblock_category_form(monkeypatch, path, product_id, expected):
    requests, calls = [], []
    def fetch(pid):
        requests.append(pid)
        return {"brandName": "食品品牌" if pid == "906086" else "器械品牌", "approvalNumber": "械注准20260001"}
    monkeypatch.setattr(module, "fetch_validation_product", fetch, raising=False)
    collector = module.FieldCollector(SimpleNamespace(ele=lambda *a, **kw: object()), {"settleSeconds": .001})
    collector.open_path = lambda p: None
    collector.pause = lambda: None
    collector.flow.standard_product = lambda value: calls.append(("certificate", value))
    collector.flow.brand = lambda value: calls.append(("brand", value))
    collector.flow.nutrition_type = lambda: calls.append(("nutrition",))
    collector.flow.health_approval = lambda value: False
    collector.flow.ready = lambda key: calls == expected[:-1] or calls == expected + expected[:-1]
    collector.flow.click = lambda key: calls.append((key,))
    for _ in range(2):
        collector.enter_form(path)
    assert calls == expected * 2
    assert requests == [product_id], "同一参考商品应在本次采集内缓存"


def test_device_validation_uses_approver_number_alias_and_path_override(monkeypatch):
    monkeypatch.setattr(module, "fetch_validation_product", lambda pid: {
        "brandName": "接口品牌", "approverNumber": "备案20260002"}, raising=False)
    path = ["医疗器械", "敷料"]
    collector = module.FieldCollector(SimpleNamespace(ele=lambda *a, **kw: object()), {
        "categoryDefaults": {" > ".join(path): {"brand": "指定品牌"}}})
    collector.open_path = lambda p: None
    collector.pause = lambda: None
    calls = []
    collector.flow.standard_product = lambda value: calls.append(("certificate", value))
    collector.flow.brand = lambda value: calls.append(("brand", value))
    collector.flow.ready = lambda key: len(calls) == 2
    collector.flow.click = lambda key: calls.append((key,))
    collector.enter_form(path)
    assert calls == [("certificate", "备案20260002"), ("brand", "指定品牌"), ("next",)]


@pytest.mark.parametrize("wrapped", [True, False])
def test_reference_request_reads_metadata_without_images(wrapped):
    product = {"productCode": "896138", "brandName": "品牌", "approverNumber": "备案号"}
    data = {"product": product}
    if wrapped:
        data = {"mainData": data}
    calls = []
    def get(url, **kwargs):
        calls.append((url, kwargs))
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: data)
    assert module.fetch_validation_product("896138", SimpleNamespace(get=get)) == product
    assert len(calls) == 1
    assert calls[0][0].endswith('/mainData/896138')
    assert calls[0][1]["timeout"] == (10, 30)


@pytest.mark.parametrize("data,code", [
    ({"mainData": None}, "PRODUCT_DATA_INVALID"),
    ({"product": {"productCode": "906086"}}, "PRODUCT_DATA_INVALID"),
    ({"product": {"productCode": "896138", "isRX": True}}, "NON_DRUG_REQUIRED"),
])
def test_invalid_reference_metadata_stops_validation(data, code):
    session = SimpleNamespace(get=lambda *a, **kw: SimpleNamespace(raise_for_status=lambda: None, json=lambda: data))
    with pytest.raises(module.FlowError) as error:
        module.fetch_validation_product("896138", session)
    assert error.value.code == code


def test_missing_reference_certificate_blocks_before_click(monkeypatch):
    monkeypatch.setattr(module, "fetch_validation_product", lambda pid: {"brandName": "品牌"})
    collector = module.FieldCollector(object(), {})
    collector.open_path = lambda p: None
    with pytest.raises(module.FlowError, match="缺少注册证号"):
        collector.enter_form(["医疗器械", "敷料"])


def test_reference_network_failure_is_not_cached(monkeypatch):
    calls = []
    def fetch(pid):
        calls.append(pid)
        if len(calls) == 1:
            raise RuntimeError("临时连接失败")
        return {"brandName": "食品品牌"}
    monkeypatch.setattr(module, "fetch_validation_product", fetch)
    collector = module.FieldCollector(object(), {})
    with pytest.raises(RuntimeError):
        collector.validation_defaults(["食品", "饼干"])
    assert collector.validation_defaults(["食品", "饼干"])[1]["brand"] == "食品品牌"
    assert calls == ["906086", "906086"]


@pytest.mark.parametrize("key", ["approvalNumber", "approverNumber"])
def test_food_approval_is_filled_before_entering_form(monkeypatch, key):
    monkeypatch.setattr(module, "fetch_validation_product", lambda pid: {"brandName": "食品品牌", key: "国食健注G20260001"})
    collector = module.FieldCollector(SimpleNamespace(ele=lambda *a, **kw: object()), {"timeoutSeconds": .01})
    collector.open_path = lambda p: None
    collector.pause = lambda: None
    calls = []
    field = SimpleNamespace(value="", run_js=lambda script: None)
    collector.flow._property_field = lambda label: field if label == "保健品批准文号" else None
    collector.flow._input_element = lambda element, value, label, **kw: (setattr(element, "value", value), calls.append((label, value)))
    collector.flow.brand = lambda value: calls.append(("brand", value))
    collector.flow.nutrition_type = lambda: calls.append(("nutrition",))
    collector.flow.ready = lambda key: field.value == "国食健注G20260001"
    collector.flow.click = lambda key: calls.append((key,))
    collector.enter_form(["保健食品/膳食营养补充食品", "维生素"])
    assert calls == [("brand", "食品品牌"), ("nutrition",), ("保健品批准文号", "国食健注G20260001"), ("next",)]


def test_food_brand_override_still_fetches_approval(monkeypatch):
    requested = []
    monkeypatch.setattr(module, "fetch_validation_product", lambda pid: requested.append(pid) or {
        "brandName": "接口品牌", "approvalNumber": "国食健注G20260001"})
    collector = module.FieldCollector(object(), {"categoryDefaults": {"食品 > 维生素": {"brand": "覆盖品牌"}}})
    family, values = collector.validation_defaults(["食品", "维生素"])
    assert family == "food" and values == {"brand": "覆盖品牌", "approvalNumber": "国食健注G20260001"}
    assert requested == ["906086"]


def test_food_approval_waits_for_field_after_brand_and_nutrition(monkeypatch):
    monkeypatch.setattr(module, "fetch_validation_product", lambda pid: {"brandName": "食品品牌", "approvalNumber": "国食健字G20050001"})
    collector = module.FieldCollector(SimpleNamespace(ele=lambda *a, **kw: object()), {"timeoutSeconds": .1})
    collector.open_path = lambda p: None
    collector.pause = lambda: None
    monkeypatch.setattr(module.time, "sleep", lambda _: None)
    events, searches = [], []
    field = SimpleNamespace(value="", run_js=lambda script: None)
    def lookup(label):
        assert events[:2] == ["brand", "nutrition"], events
        searches.append(label)
        return field if len(searches) > 2 else None
    collector.flow._property_field = lookup
    collector.flow._input_element = lambda element, value, label, **kw: (setattr(element, "value", value), events.append("approval"))
    collector.flow.brand = lambda value: events.append("brand")
    collector.flow.nutrition_type = lambda: events.append("nutrition")
    collector.flow.ready = lambda key: bool(field.value)
    collector.flow.click = lambda key: events.append(key)
    collector.enter_form(["保健食品/膳食营养补充食品", "维生素"])
    assert events == ["brand", "nutrition", "approval", "next"]
    assert field.value == "国食健字G20050001"


class CategoryTreePage:
    """保留真实遍历调用链，只用确定性的页面树替换浏览器传输。"""
    def __init__(self):
        self.hierarchy = {"医疗器械": {"医用敷料": {"纱布": {}, "创可贴": {}}}, "保健食品": {"维生素": {}}}
        self.selected = []
        self.events = []
        self.on_category = False

    def get(self, url):
        assert url == module.CATEGORY_URL
        self.events.append(("get", tuple(self.selected)))
        self.selected = []
        self.on_category = True

    def run_js(self, script, *args):
        if script != module.TREE_JS:
            return None
        columns, node, depth = [], self.hierarchy, 0
        while node:
            columns.append([{"name": name, "disabled": False, "token": f"{depth}|{name}"} for name in node])
            if depth >= len(self.selected):
                break
            node = node[self.selected[depth]]
            depth += 1
        return columns

    def ele(self, selector, timeout=.1):
        if selector == 'css:.move-cate-container':
            return SimpleNamespace(states=SimpleNamespace(is_displayed=True)) if self.on_category else None
        if selector.startswith('css:[data-rpa-category='):
            token = selector.split('"')[1]
            depth, name = token.split('|')
            def click():
                self.selected = self.selected[:int(depth)] + [name]
                self.events.append(("click", tuple(self.selected)))
            return SimpleNamespace(click=click)
        return None


def tree_collector(monkeypatch):
    page = CategoryTreePage()
    collector = module.FieldCollector(page, {"settleSeconds": .001, "timeoutSeconds": 2})
    collector.flow.action_delay_min = collector.flow.action_delay_max = 0
    monkeypatch.setattr(module.time, "sleep", lambda _: None)
    return page, collector


def test_category_descent_does_not_refresh_after_second_level(monkeypatch):
    page, collector = tree_collector(monkeypatch)
    leaves = list(collector.categories())
    assert leaves == [["医疗器械", "医用敷料", "纱布"], ["医疗器械", "医用敷料", "创可贴"], ["保健食品", "维生素"]]
    assert [event for event in page.events if event[0] == "get"] == [("get", ())], page.events
    assert page.events[:4] == [("get", ()), ("click", ("医疗器械",)),
                              ("click", ("医疗器械", "医用敷料")), ("click", ("医疗器械", "医用敷料", "纱布"))]


def test_open_same_leaf_keeps_selection_and_return_from_form_reopens_once(monkeypatch):
    page, collector = tree_collector(monkeypatch)
    leaf = ["医疗器械", "医用敷料", "纱布"]
    collector.open_path(leaf)
    events = list(page.events)
    collector.open_path(leaf)
    assert page.events == events
    page.on_category = False
    collector.open_path(["医疗器械", "医用敷料", "创可贴"])
    assert len([event for event in page.events if event[0] == "get"]) == 2
    assert page.selected == ["医疗器械", "医用敷料", "创可贴"]


def field(**overrides):
    return {"fieldId": 1, "name": "产地", "required": True, "kind": "select", "options": [
        {"text": "=1+1", "value": "0001", "disabled": False}], "optionsStatus": "COMPLETE", "optionsNote": "", **overrides}


def test_excel_preserves_options_unicode_and_formula_text(tmp_path):
    path = tmp_path / "字段.xlsx"
    options = [{"text": f"选项{i}", "value": f"{i:06d}"} for i in range(1000)]
    record = {"path": ["医疗器械", "敷料"], "status": "PARTIAL", "collectedAt": "2026-10-19T00:00:00+00:00",
              "fields": [field(), field(fieldId=2, name="大列表", options=options, optionsStatus="PARTIAL", optionsNote="需要搜索")]}
    module.export_excel([record], path)
    book = load_workbook(path)
    assert book.sheetnames == ["空白基础字段", "下拉选项", "采集状态"]
    assert book["下拉选项"].max_row == 1002
    assert book["下拉选项"]["E2"].value == "=1+1"
    assert book["下拉选项"]["E2"].data_type == "s"
    assert book["下拉选项"]["F2"].value == "0001"
    assert book["空白基础字段"]["J3"].value == "PARTIAL"
    assert book["采集状态"]["B2"].value == "PARTIAL"
    assert book["空白基础字段"].freeze_panes == "A2"
    book.close()


class FakeCollector:
    attempts = []
    fail = False

    def __init__(self, page, config):
        pass

    def categories(self):
        return iter([["器械", "A"], ["食品", "B"]])

    def enter_form(self, path):
        self.path = path
        self.attempts.append(path)
        if path[-1] == "B" and self.fail:
            raise module.FlowError("CATEGORY_BLOCKED", "需要品牌")

    def fields(self):
        return [field()]


@pytest.fixture
def fake(monkeypatch):
    FakeCollector.attempts = []
    FakeCollector.fail = False
    monkeypatch.setattr(module, "FieldCollector", FakeCollector)
    return type("Page", (), {"url": "https://mms.pinduoduo.com/goods/add"})()


def test_checkpoint_retries_blocked_but_skips_success(fake, tmp_path):
    output = tmp_path / "fields.xlsx"
    FakeCollector.fail = True
    assert module.collect(fake, {}, output) == 1
    saved = json.loads(output.with_suffix(".json").read_text(encoding="utf-8"))
    assert [r["status"] for r in saved["records"]] == ["SUCCEEDED", "BLOCKED"]
    assert not saved["complete"]
    FakeCollector.fail = False
    FakeCollector.attempts = []
    assert module.collect(fake, {}, output) == 0
    assert FakeCollector.attempts == [["食品", "B"]]
    assert json.loads(output.with_suffix(".json").read_text(encoding="utf-8"))["complete"]


def test_limit_and_checkpoint_scope(fake, tmp_path):
    output = tmp_path / "fields.xlsx"
    assert module.collect(fake, {"limit": 1}, output) == 1
    saved = json.loads(output.with_suffix(".json").read_text(encoding="utf-8"))
    # Last persist must retain the reason the traversal stopped early.
    assert not saved["complete"]
    assert saved["message"] == "LIMIT_REACHED"
    with pytest.raises(ValueError, match="配置不同"):
        module.collect(fake, {"roots": ["其他店铺类目"]}, output)
    assert module.collect(fake, {}, output) == 0


@pytest.mark.parametrize("config", [{"limit": -1}, {"maxOptionScrolls": 0}, {"settleSeconds": float('nan')},
                                    {"timeoutSeconds": False}, {"roots": "食品"}, {"selectors": []}])
def test_reject_invalid_config(config):
    with pytest.raises(ValueError):
        module.validate_config(config)


def test_traversal_failure_preserves_previous_results(fake, monkeypatch, tmp_path):
    def categories(self):
        yield ["器械", "A"]
        raise RuntimeError("类目树变化")
    monkeypatch.setattr(FakeCollector, "categories", categories)
    output = tmp_path / "fields.xlsx"
    with pytest.raises(RuntimeError, match="类目树变化"):
        module.collect(fake, {}, output)
    saved = json.loads(output.with_suffix(".json").read_text(encoding="utf-8"))
    assert not saved["complete"]
    assert saved["records"][0]["status"] == "SUCCEEDED"
    assert output.exists()


def test_noargs_main_resolves_paths_from_script_and_keeps_defaults(monkeypatch, tmp_path):
    from copy import deepcopy
    before = deepcopy(module.CONFIG)
    calls = {}
    page = object()

    @contextmanager
    def open_browser(config):
        calls["browser"] = config
        yield SimpleNamespace(page=page)

    sdk = SimpleNamespace(browser=SimpleNamespace(open=open_browser), log=SimpleNamespace(configure=lambda **kw: None))
    monkeypatch.setitem(sys.modules, "rpa_sdk", sdk)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(module, "wait_for_login", lambda p, timeout: calls.update(login=(p, timeout)))
    monkeypatch.setattr(module, "collect", lambda p, config, output: calls.update(output=output, page=p) or 0)
    assert module.main() == 0
    assert calls["output"] == module.PROCESS_ROOT / before["outputPath"]
    assert calls["login"] == (page, 600)
    assert calls["page"] is page
    assert module.CONFIG == before
    assert not list(tmp_path.iterdir())


def test_login_wait_returns_from_dashboard_without_restart(monkeypatch):
    class Page:
        attempts = 0
        navigations = []

        def get(self, url):
            self.navigations.append(url)

        def ele(self, selector, timeout):
            self.attempts += 1
            return SimpleNamespace(states=SimpleNamespace(is_displayed=True)) if self.attempts == 4 else None

        @property
        def url(self):
            return "https://mms.pinduoduo.com/login" if self.attempts < 3 else "https://mms.pinduoduo.com/home"

    monkeypatch.setattr(module.time, "sleep", lambda delay: None)
    page = Page()
    module.wait_for_login(page, 5)
    assert page.navigations == [module.CATEGORY_URL, module.CATEGORY_URL]


def test_login_timeout_reports_chinese_error(monkeypatch):
    ticks = iter([0, 0, 2])
    monkeypatch.setattr(module.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(module.time, "sleep", lambda delay: None)
    page = SimpleNamespace(get=lambda url: None, ele=lambda *a, **kw: None, url="https://mms.pinduoduo.com/login")
    with pytest.raises(module.FlowError, match="等待登录") as error:
        module.wait_for_login(page, 1)
    assert error.value.code == "LOGIN_TIMEOUT"


def test_plain_python_entrypoint_without_parameters_uses_process_environment(tmp_path):
    """真实启动入口，注入 SDK 替身，验证直跑与解释器切换，避免打开店铺。"""
    stub = tmp_path / "rpa_sdk"
    stub.mkdir()
    marker = tmp_path / "result.json"
    (stub / "__init__.py").write_text('''
from contextlib import contextmanager
import __main__, json, os, sys
from pathlib import Path
from types import SimpleNamespace
class log:
    @staticmethod
    def configure(**kwargs): pass
class browser:
    @staticmethod
    @contextmanager
    def open(config):
        def collect(page, config, output):
            Path(os.environ['COLLECTOR_ENTRYPOINT_MARKER']).write_text(json.dumps({
                'python':sys.executable, 'output':str(output), 'profile':config['browser']['profileDir'],
                'argv':sys.argv}), encoding='utf-8')
            return 0
        __main__.collect=collect
        __main__.wait_for_login=lambda page,timeout:None
        yield SimpleNamespace(page=object())
''', encoding="utf-8")
    caller = Path(sys.base_prefix) / ("python.exe" if os.name == "nt" else "bin/python3")
    result = subprocess.run([str(caller), str(module.PROCESS_ROOT / "src/collect_fields.py")], cwd=tmp_path,
                            env={**os.environ, "PYTHONPATH": str(tmp_path), "PYTHONUTF8": "1", "COLLECTOR_ENTRYPOINT_MARKER": str(marker)},
                            capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    saved = json.loads(marker.read_text(encoding="utf-8"))
    assert Path(saved["python"]).resolve() == Path(sys.executable).resolve()
    assert Path(saved["output"]) == module.PROCESS_ROOT / module.CONFIG["outputPath"]
    assert len(saved["argv"]) == 1

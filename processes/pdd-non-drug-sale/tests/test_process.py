import importlib.util
import json
from pathlib import Path
import sys
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from modules.catalog import FlowError, image_urls, prices, read_products, fetch_product
from modules.runtime import Runtime, redact
from workflows.pdd import PddPage, SELECTORS, xpath_literal

spec = importlib.util.spec_from_file_location("pdd_process_main", ROOT / "src/main.py")
main = importlib.util.module_from_spec(spec)
spec.loader.exec_module(main)


@pytest.fixture
def inputs(tmp_path):
    path = tmp_path / "products.xlsx"
    book = Workbook()
    book.active.append(["ID", "价格"])
    book.active.append(["888120", 10.74])
    book.save(path)
    return {"excelPath": str(path), "mode": "publish"}


def test_excel_mapping_and_decimal_rounding(inputs):
    product, = read_products(inputs)
    assert product["skuCode"] == "888120"
    assert product["title"] == "888120"
    assert product["groupPrice"] == "10.74"
    assert product["singlePrice"] == "15.74"
    assert product["referencePrice"] == ""


def test_excel_missing_price_column_is_explicit(inputs):
    from openpyxl import load_workbook
    book = load_workbook(inputs["excelPath"])
    book.active.delete_cols(2, 1)
    book.save(inputs["excelPath"])
    with pytest.raises(FlowError) as error:
        read_products(inputs)
    assert error.value.code == "EXCEL_FORMAT"
    assert "价格" in str(error.value)


def test_long_kit_title_preserves_full_name(inputs):
    from openpyxl import load_workbook
    book = load_workbook(inputs["excelPath"])
    book.active["A2"] = "888145"
    book.save(inputs["excelPath"])
    assert read_products(inputs)[0]["title"] == "888145"
    book.close()


def test_excel_price_field_is_required():
    with pytest.raises(FlowError) as error:
        prices({}, sheet_name="商品目录", excel_path="data.xlsx", row_number=2)
    assert error.value.code == "EXCEL_FORMAT"
    assert "价格" in str(error.value)


@pytest.mark.parametrize("value", [0, -1, "NaN", "Infinity", "oops"])
def test_bad_price_rejected(value):
    with pytest.raises(FlowError):
        prices({"价格": value}, sheet_name="商品目录", excel_path="data.xlsx", row_number=2)


@pytest.mark.parametrize("patch", [{"productIds": ["999"]}, {"limit": 0}])
def test_missing_ids_and_invalid_limit(inputs, patch):
    with pytest.raises(FlowError):
        read_products({**inputs, **patch})


def test_duplicate_ids_are_processed_as_rows(inputs):
    from openpyxl import load_workbook
    book = load_workbook(inputs["excelPath"])
    book.active.append(["888120", 12.00])
    book.save(inputs["excelPath"])
    products = read_products(inputs)
    assert [item["productId"] for item in products] == ["888120", "888120"]
    book.close()


def test_non_drug_and_invalid_stock_rejected(inputs):
    from openpyxl import load_workbook
    book = load_workbook(inputs["excelPath"])
    for value, cell in [("处方药", "F2"), (1.5, "G2")]:
        book.active["F2"] = "非药品"
        book.active[cell] = value
        book.save(inputs["excelPath"])
        with pytest.raises(FlowError):
            read_products(inputs)
    book.close()


@pytest.mark.parametrize("wrapped", [False, True])
def test_api_images_match_legacy_filter(wrapped):
    payload = {"product": {"brandName": "交悦", "drug": False}, "images": [
        {"imageUrl": "/a.jpg"}, {"imageUrl": "/a.jpg"},
        {"imageUrl": "/hidden.jpg", "isAppDisplay": 1},
        {"imageUrl": "/hidden2.jpg", "imageUsage": 3},
        {"imageUrl": "https://example.com/b.png"}]}
    product, urls = image_urls({"mainData": payload} if wrapped else payload)
    assert product["brandName"] == "交悦"
    assert urls == ["https://img.tianditao.com/a.jpg?x-oss-process=style/img800", "https://example.com/b.png"]


def test_api_rejects_drugs_and_empty_images():
    for payload in [{"product": {"drug": True}}, {"product": {}}, {"mainData": None}]:
        with pytest.raises(FlowError):
            image_urls(payload)


def test_logs_redact_nested_fields(tmp_path, capsys):
    from rpa_sdk import log
    log.configure(format="json")
    runtime = Runtime(tmp_path)
    runtime.log("input.checked", "校验完成", "input", credentials={"token": "private", "phone": "13812345678"}, count=2)
    runtime.log("input.done", "结束", "input")
    output = capsys.readouterr().out
    records = [json.loads(x) for x in output.splitlines()]
    assert not (tmp_path / "logs.ndjson").exists()
    assert [x["seq"] for x in records] == [1, 2]
    assert records[0]["fields"]["credentials"]["token"] == "***"
    assert "private" not in output
    assert redact({"nested": [{"cookie": "abc"}]}) == {"nested": [{"cookie": "***"}]}


def test_workdir_lock(tmp_path):
    with Runtime(tmp_path):
        with pytest.raises(FlowError, match="工作目录"):
            with Runtime(tmp_path):
                pass
    assert not (tmp_path / ".run.lock").exists()


def workflow_factory(events, runtime):
    class Workflow:
        step = "test"
        def category(self, product):
            assert product["brand"] == "交悦"
            events.append("category")
        def form(self, *args):
            events.append("form")
        def publish(self, product):
            events.append("publish")
            runtime.checkpoint(product, "SUCCEEDED")
        def screenshot(self, product_id):
            return "failure.png"
    return lambda *args, **kwargs: Workflow()


def test_workflow_order_and_success_restart(inputs, tmp_path):
    events, runtime = [], Runtime(tmp_path / "work")
    fetch = Mock(return_value=({"brandName": "交悦", "commonTitle": "芳香护理液"}, ["one.jpg"]))
    args = dict(page_factory=lambda: object(), fetch=fetch, workflow_factory=workflow_factory(events, runtime))
    result = main.run(inputs, runtime, **args)
    assert result["items"][0]["status"] == "SUCCEEDED"
    assert events == ["category", "form", "publish"]
    result = main.run(inputs, runtime, **args)
    assert result["items"][0]["status"] == "SKIPPED"
    assert fetch.call_count == 1


def test_category_keyword_comes_from_each_product_detail(inputs, tmp_path):
    events, calls = [], []
    def fetch(product_id, directory):
        calls.append(product_id)
        return ({"brandName": "交悦", "commonTitle": "芳香护理液"}, ["one.jpg"])
    result = main.run(inputs, Runtime(tmp_path / "work"), page_factory=lambda: object(), fetch=fetch,
                      workflow_factory=workflow_factory(events, Runtime(tmp_path / "unused")))
    assert result["status"] == "SUCCEEDED"
    assert calls == ["888120"]


def test_category_uses_brand_and_common_title_from_detail(inputs, tmp_path):
    runtime = Runtime(tmp_path / "work")
    observed = []
    class Workflow:
        step = "test"
        def category(self, product):
            observed.append(product["searchName"])
        def form(self, *args):
            pass
        def publish(self, product):
            runtime.checkpoint(product, "SUCCEEDED")
        def screenshot(self, product_id):
            return "failure.png"
    result = main.run(
        inputs,
        runtime,
        page_factory=lambda: object(),
        fetch=lambda *args: ({"brandName": "交悦", "commonTitle": "芳香护理液"}, ["one.jpg"]),
        workflow_factory=lambda *args, **kwargs: Workflow(),
    )
    assert result["status"] == "SUCCEEDED"
    assert observed == ["交悦 芳香护理液"]


def test_detail_maps_device_certificate_aliases(inputs, tmp_path):
    runtime = Runtime(tmp_path / "work")
    observed = []
    class Workflow:
        step = "category"
        def category(self, product):
            observed.append(product["approvalNumber"])
        def form(self, *args): pass
        def publish(self, product): pass
    result = main.run(inputs, runtime, page_factory=lambda: object(),
                      fetch=lambda *args: ({"brandName": "交悦", "commonTitle": "器械测试", "approverNumber": "苏械注准20212141227"}, ["one.jpg"]),
                      workflow_factory=lambda *args, **kwargs: Workflow())
    assert result["status"] == "SUCCEEDED"
    assert observed == ["苏械注准20212141227"]


def test_brand_match_ignores_english_case(tmp_path):
    workflow = PddPage(SimpleNamespace(), Runtime(tmp_path))
    assert workflow._brand_match("Acme Health", "acme health")
    assert workflow._brand_match("  ACME  ", "acme")
    assert not workflow._brand_match("Acme Health", "Acme Care")


def test_supplement_attribute_date_and_origin_mapping(tmp_path):
    workflow = PddPage(SimpleNamespace(), Runtime(tmp_path))
    assert workflow._production_date(1848700800000, 730) == date(2026, 8, 2)
    assert workflow._origin_from_approval("国食健注 G20130386") == "中国大陆"
    assert workflow._origin_from_approval("国食健注 J20190001") == "其他海外地区"
    with pytest.raises(FlowError) as error:
        workflow._origin_from_approval("Q/WYY006")
    assert error.value.code == "PRODUCT_DATA_INVALID"


def test_product_attribute_writer_fills_only_present_fields(tmp_path):
    workflow = PddPage(SimpleNamespace(), Runtime(tmp_path))
    class Field:
        def __init__(self):
            self.value = ""
        def run_js(self, script):
            return None
    fields = {name: Field() for name in ("保质期", "生产日期", "产地", "食品生产许可证编号")}
    workflow._property_field = lambda name: fields.get(name)
    written, selected, dates = [], [], []
    workflow._input_element = lambda element, value, description, **kwargs: (setattr(element, "value", str(value)), written.append((description, str(value))))
    workflow._select_property_option = lambda label, value: selected.append((label, value))
    workflow._select_date = lambda label, value: dates.append((label, value))
    workflow.fill_product_attributes({
        "massDate": 730,
        "effectivePeriodDate": 1848700800000,
        "approvalNumber": "国食健注 G20130386",
    })
    assert written == [("保质期", "730"), ("食品生产许可证编号", "国食健注 G20130386")]
    assert selected == [("产地", "中国大陆")]
    assert dates == [("生产日期", date(2026, 8, 2))]


@pytest.mark.parametrize("category,expected", [
    ("保健食品/膳食营养补充食品 > 普通食品 > 维生素", True),
    ("保健食品/膳食营养补充食品>蛋白粉", True),
    ("医疗器械 > 家用医疗器械", False),
    ("普通食品 > 饮料", False),
])
def test_nutrition_type_only_applies_to_matching_first_level(category, expected):
    assert PddPage._needs_nutrition_type(category) is expected


def test_nutrition_type_clicks_then_selects_exact_option(tmp_path):
    class Element:
        def __init__(self, value="", on_click=None):
            self.value = value
            self.states = SimpleNamespace(is_displayed=True)
            self.on_click = on_click
        def click(self):
            if self.on_click:
                self.on_click()
            return True

    field = Element()
    option = Element(on_click=lambda: setattr(field, "value", "普通膳食营养食品"))
    class Page:
        def ele(self, selector, timeout=.1):
            if "property-item" in selector:
                return field
            if "listbox" in selector:
                return option
            return None
    workflow = PddPage(Page(), Runtime(tmp_path))
    workflow._action_pause = lambda: None
    assert workflow.nutrition_type() is True
    assert field.value == "普通膳食营养食品"


def test_nutrition_type_accepts_a_non_empty_default_selection(tmp_path):
    class Element:
        def __init__(self, value):
            self.value = value
            self.states = SimpleNamespace(is_displayed=True)
            self.clicked = False
        def click(self):
            self.clicked = True
            return True

    field = Element("营养食品类型默认值")
    class Page:
        def ele(self, selector, timeout=.1):
            if "property-item" in selector:
                return field
            raise AssertionError("已有默认营养食品类型时不应打开选项列表")

    workflow = PddPage(Page(), Runtime(tmp_path))
    workflow._action_pause = lambda: None
    assert workflow.nutrition_type() is True
    assert field.clicked is False


def test_health_approval_skips_absent_field_and_rejects_missing_metadata(tmp_path):
    workflow = PddPage(object(), Runtime(tmp_path))
    workflow._property_field = lambda label: None
    assert workflow.health_approval("") is False
    workflow._property_field = lambda label: SimpleNamespace(value="")
    with pytest.raises(FlowError, match="接口缺少批准文号"):
        workflow.health_approval("")


def test_health_approval_matches_required_label_from_reported_html(tmp_path):
    from lxml import html
    document = html.fromstring((ROOT / "tests/fixtures/health-approval.html").read_text(encoding="utf-8"))
    class Element:
        states = SimpleNamespace(is_displayed=True)
        def __init__(self, node):
            self.node = node
        @property
        def value(self):
            return self.node.get("value", "")
        def ele(self, selector, timeout=.1):
            matches = self.node.xpath('.//input')
            return Element(matches[0]) if matches else None
        def run_js(self, script):
            assert script == "this.blur()"
    class Page:
        def ele(self, selector, timeout=.1):
            matches = document.xpath(selector.removeprefix('xpath:'))
            return Element(matches[0]) if matches else None
    workflow = PddPage(Page(), Runtime(tmp_path))
    writes = []
    def fill(field, value, label, clear=False):
        writes.append((label, value, clear))
        field.node.set("value", value)
    workflow._input_element = fill
    assert workflow.health_approval("国食健字G20050001") is True
    assert writes == [("保健品批准文号", "国食健字G20050001", True)]
    assert document.xpath('.//input')[0].get('value') == "国食健字G20050001"


def test_health_approval_reads_back_from_current_field(tmp_path):
    workflow = PddPage(object(), Runtime(tmp_path), timeout=.01)
    field = SimpleNamespace(value="页面旧值", run_js=lambda script: None)
    workflow._property_field = lambda label: field
    writes = []
    def fill(element, value, label, clear=False):
        writes.append((value, label, clear))
        element.value = value
    workflow._input_element = fill
    assert workflow.health_approval("国食健注G20260001") is True
    assert workflow.health_approval("国食健注G20260001") is True
    assert writes == [("国食健注G20260001", "保健品批准文号", True)]
    field.value = ""
    workflow._input_element = lambda *a, **kw: None
    with pytest.raises(FlowError, match="输入回读失败"):
        workflow.health_approval("国食健注G20260001")


def test_nutrition_type_accepts_default_that_appears_after_dropdown_open(tmp_path):
    class Element:
        def __init__(self):
            self.value = ""
            self.states = SimpleNamespace(is_displayed=True)
        def click(self):
            self.value = "营养食品类型默认值"
            return True

    field = Element()
    class Page:
        def ele(self, selector, timeout=.1):
            if "property-item" in selector:
                return field
            return None

    workflow = PddPage(Page(), Runtime(tmp_path))
    workflow._action_pause = lambda: None
    assert workflow.nutrition_type() is True
    assert field.value == "营养食品类型默认值"


def test_missing_brand_is_skipped_and_batch_continues(inputs, tmp_path):
    runtime = Runtime(tmp_path / "work")
    events = []
    class Workflow:
        step = "category"
        def category(self, product):
            raise FlowError("BRAND_NOT_FOUND", "品牌不存在：不存在品牌")
    result = main.run(inputs, runtime, page_factory=lambda: object(),
                      fetch=lambda *args: ({"brandName": "不存在品牌", "commonTitle": "芳香护理液"}, ["one.jpg"]),
                      workflow_factory=lambda *args, **kwargs: Workflow())
    assert result["status"] == "SUCCEEDED"
    assert result["items"][0]["status"] == "SKIPPED"
    assert result["items"][0]["errorCode"] == "BRAND_NOT_FOUND"


def test_product_error_does_not_stop_batch(inputs, tmp_path):
    from openpyxl import load_workbook
    book = load_workbook(inputs["excelPath"])
    book.active.append(["999001", 20])
    book.save(inputs["excelPath"])
    runtime = Runtime(tmp_path / "work")
    calls = []
    def fetch(product_id, directory):
        calls.append(product_id)
        if product_id == "888120":
            raise FlowError("PRODUCT_DATA_INVALID", "详情接口失败")
        return ({"brandName": "交悦", "commonTitle": "芳香护理液"}, ["one.jpg"])
    result = main.run(inputs, runtime, page_factory=lambda: object(), fetch=fetch,
                      workflow_factory=lambda *args, **kwargs: workflow_factory([], runtime)())
    assert result["status"] == "FAILED"
    assert calls == ["888120", "999001"]
    assert len(result["items"]) == 2
    book.close()


def test_previous_submission_checkpoint_does_not_block_retry(inputs, tmp_path):
    runtime = Runtime(tmp_path / "work")
    runtime.checkpoint(read_products(inputs)[0], "SUBMITTING")
    events, fetch = [], Mock(return_value=({"brandName": "交悦", "commonTitle": "芳香护理液"}, ["one.jpg"]))
    result = main.run(inputs, runtime, page_factory=lambda: object(), fetch=fetch, workflow_factory=workflow_factory(events, runtime))
    assert result["status"] == "SUCCEEDED"
    assert result["items"][0]["status"] == "SUCCEEDED"
    assert result["items"][0]["uploadStatus"] == "SUCCEEDED"
    assert events == ["category", "form", "publish"]
    fetch.assert_called_once()


def test_prepare_does_not_publish(inputs, tmp_path):
    events, runtime = [], Runtime(tmp_path / "work")
    result = main.run({**inputs, "mode": "prepare"}, runtime, page_factory=lambda: object(),
                      fetch=lambda *a: ({"brandName": "交悦", "commonTitle": "芳香护理液"}, ["one.jpg"]), workflow_factory=workflow_factory(events, runtime))
    assert events == ["category", "form"]
    assert result["items"][0]["status"] == "PREPARED"


def test_validation_never_opens_browser(inputs, tmp_path):
    factory = Mock()
    result = main.run({**inputs, "mode": "validate"}, Runtime(tmp_path / "work"), page_factory=factory)
    assert result["items"][0]["status"] == "VALIDATED"
    factory.assert_not_called()


def test_platform_execution_forces_publish_and_local_mode_stays_development_config():
    assert main.execution_inputs({'excelPath': 'items.xlsx', 'mode': 'validate'}, 'platform')['mode'] == 'publish'
    assert main.execution_inputs({'excelPath': 'items.xlsx', 'mode': 'prepare'}, None)['mode'] == 'prepare'
    assert main.execution_inputs({'excelPath': 'items.xlsx'}, None)['mode'] == 'publish'


def test_click_without_success_is_page_timeout(tmp_path):
    runtime = Runtime(tmp_path)
    workflow = PddPage(Mock(), runtime)
    workflow.wait = Mock(side_effect=[True, FlowError("PAGE_TIMEOUT", "超时")])
    workflow.click = Mock()
    product = {"productId": "888120"}
    with pytest.raises(FlowError) as error:
        workflow.publish(product)
    assert error.value.code == "PAGE_TIMEOUT"
    assert runtime.checkpoint(product) is None
    workflow.click.assert_called_once_with("submit")


@pytest.mark.parametrize("url,expected", [
    ("https://mms.pinduoduo.com/goods/goods_add/success?id=1", True),
    ("https://mms.pinduoduo.com/goods/add?return=success", False),
    ("https://example.com/goods/success", False),
])
def test_success_requires_positive_evidence(tmp_path, url, expected):
    workflow = PddPage(SimpleNamespace(url=url), Runtime(tmp_path))
    workflow.visible = lambda *a: None
    assert workflow.succeeded() == expected


def test_xpath_literal_with_quotes():
    from lxml import etree
    root = etree.XML('<root/>')
    value = '交悦\'s "brand"'
    assert root.xpath(xpath_literal(value)) == value


def test_real_snapshot_selectors():
    from lxml import html
    root = html.fromstring((ROOT / "tests/fixtures/form.html").read_text(encoding="utf-8"))
    for key in ("title", "brand", "uploadEntry", "upload", "reference", "discount", "skuRows"):
        assert len(root.cssselect(SELECTORS[key][4:])) == 1, key
    assert len(root.cssselect('[data-e2e-id="e2e-sku-table"] tbody tr td.sku-input input')) == 5
    assert root.xpath(SELECTORS["submit"][6:])
    assert "已上传" in root.xpath(SELECTORS["uploadStatus"][6:])[0].text_content()


def test_download_validates_image_bytes(tmp_path):
    from io import BytesIO
    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (800, 800)).save(buf, format="JPEG")
    api = Mock()
    api.json.return_value = {"product": {"productCode": 888120, "brandName": "交悦"}, "images": [{"imageUrl": "/one.jpg"}]}
    response = Mock()
    response.iter_content.return_value = [buf.getvalue()]
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    session = Mock()
    session.get.side_effect = [api, response]
    _, files = fetch_product("888120", tmp_path, session)
    assert Path(files[0]).read_bytes() == buf.getvalue()
    session.get.side_effect = [api, response]
    response.iter_content.return_value = [b'<html>error</html>']
    with pytest.raises(FlowError) as error:
        fetch_product("888120", tmp_path, session)
    assert error.value.code == "IMAGE_INVALID"


def test_cli_without_platform_environment(inputs, tmp_path, monkeypatch):
    for key in ("RPA_INPUT_FILE", "RPA_OUTPUT_FILE", "RPA_BROWSER_SPEC_FILE", "RPA_EXECUTION_ID"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(main.browser, "open", Mock(side_effect=AssertionError("validate must not launch")))
    inputs.update(mode="validate", excelPath="products.xlsx", workDir="work")
    path = tmp_path / "input.json"
    path.write_text(json.dumps(inputs), encoding="utf-8")
    output = tmp_path / "output.json"
    assert main.main(["--input", str(path), "--output", str(output)]) == 0
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["logOutput"] == "console"
    assert result["executionId"].startswith("local-")
    assert "logPath" not in result


def test_login_only_needs_no_catalog_or_prices(tmp_path, monkeypatch):
    from contextlib import contextmanager
    page = Mock()
    configs = []
    @contextmanager
    def opened(config):
        configs.append(config)
        yield SimpleNamespace(page=page)
    monkeypatch.setattr(main.browser, "open", opened)
    path = tmp_path / "input.json"
    path.write_text(json.dumps({"browser": {"profileDir": "profile"}, "workDir": "work"}), encoding="utf-8")
    assert main.main(["--input", str(path), "--login-only"]) == 0
    assert configs[0]["profileDir"] == str(tmp_path / "profile")
    assert configs[0]["keepOpen"] is True
    page.get.assert_called_once_with("https://mms.pinduoduo.com/")


def test_sdk_browser_used_and_closed_by_runner(inputs, tmp_path, monkeypatch):
    from contextlib import contextmanager
    events = []
    @contextmanager
    def opened(config):
        events.append("open")
        try:
            yield SimpleNamespace(page=object())
        finally:
            events.append("close")
    monkeypatch.setattr(main.browser, "open", opened)
    runtime = Runtime(tmp_path / "work")
    result = main.run(inputs, runtime, fetch=lambda *a: ({"brandName": "交悦", "commonTitle": "芳香护理液"}, ["image.jpg"]), workflow_factory=workflow_factory(events, runtime))
    assert events == ["open", "category", "form", "publish", "close"]
    assert result["status"] == "SUCCEEDED"

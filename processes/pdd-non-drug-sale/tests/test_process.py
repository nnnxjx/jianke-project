import importlib.util
import json
from pathlib import Path
import sys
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
    book.active.append(["id", "商家商品编号", "商品名称", "通用名", "规格", "处方类型", "库存", "价格"])
    book.active.append(["888120", "000123", "芳香护理液(交悦)", "芳香护理液", "25毫升", "非药品", 99, 10.735])
    book.save(path)
    return {"excelPath": str(path), "pricing": {"groupMultiplier": 1, "singleMultiplier": 1.1, "referenceMultiplier": 1.2}, "mode": "publish"}


def test_excel_mapping_and_decimal_rounding(inputs):
    product, = read_products(inputs)
    assert product["skuCode"] == "000123"
    assert product["title"] == "芳香护理液(交悦) 25毫升"
    assert product["groupPrice"] == "10.74"
    assert product["singlePrice"] == "11.81"
    assert product["referencePrice"] == "12.88"


def test_pricing_never_guessed(inputs):
    inputs["pricing"] = {}
    with pytest.raises(FlowError) as error:
        read_products(inputs)
    assert error.value.code == "PRICING_REQUIRED"


def test_long_kit_title_preserves_full_name(inputs):
    from openpyxl import load_workbook
    book = load_workbook(inputs["excelPath"])
    book.active["C2"] = "涨潮水护理液*活力护理液(套装)(交悦)"
    book.active["E2"] = "涨潮护理液1.5ml*2支+活力护理液1.5ml*2支"
    book.save(inputs["excelPath"])
    assert read_products(inputs)[0]["title"] == book.active["C2"].value
    book.close()


def test_explicit_prices_override_multipliers():
    assert prices({"价格": 99, "拼单价": 10, "单买价": 11, "商品参考价": 12}, {})["groupPrice"] == "10.00"


@pytest.mark.parametrize("value", [0, -1, "NaN", "Infinity", "oops"])
def test_bad_price_rejected(value):
    with pytest.raises(FlowError):
        prices({"拼单价": value, "单买价": 11, "商品参考价": 12}, {})


@pytest.mark.parametrize("patch", [{"productIds": ["999"]}, {"limit": 0}])
def test_missing_ids_and_invalid_limit(inputs, patch):
    with pytest.raises(FlowError):
        read_products({**inputs, **patch})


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
    fetch = Mock(return_value=({"brandName": "交悦"}, ["one.jpg"]))
    args = dict(page_factory=lambda: object(), fetch=fetch, workflow_factory=workflow_factory(events, runtime))
    result = main.run(inputs, runtime, **args)
    assert result["items"][0]["status"] == "SUCCEEDED"
    assert events == ["category", "form", "publish"]
    inputs["pricing"]["groupMultiplier"] = 1.01
    result = main.run(inputs, runtime, **args)
    assert result["items"][0]["status"] == "SKIPPED"
    assert fetch.call_count == 1


def test_unknown_submission_never_retried(inputs, tmp_path):
    runtime = Runtime(tmp_path / "work")
    runtime.checkpoint(read_products(inputs)[0], "SUBMITTING")
    factory, fetch = Mock(), Mock()
    result = main.run(inputs, runtime, page_factory=factory, fetch=fetch)
    assert result["status"] == "FAILED"
    assert result["items"][0]["status"] == "SUBMIT_UNKNOWN"
    factory.assert_not_called()
    fetch.assert_not_called()


def test_prepare_does_not_publish(inputs, tmp_path):
    events, runtime = [], Runtime(tmp_path / "work")
    result = main.run({**inputs, "mode": "prepare"}, runtime, page_factory=lambda: object(),
                      fetch=lambda *a: ({"brandName": "交悦"}, ["one.jpg"]), workflow_factory=workflow_factory(events, runtime))
    assert events == ["category", "form"]
    assert result["items"][0]["status"] == "PREPARED"


def test_validation_never_opens_browser(inputs, tmp_path):
    factory = Mock()
    result = main.run({**inputs, "mode": "validate"}, Runtime(tmp_path / "work"), page_factory=factory)
    assert result["items"][0]["status"] == "VALIDATED"
    factory.assert_not_called()


def test_click_without_success_is_unknown(tmp_path):
    runtime = Runtime(tmp_path)
    workflow = PddPage(Mock(), runtime)
    workflow.wait = Mock(side_effect=[True, FlowError("PAGE_TIMEOUT", "超时")])
    workflow.click = Mock()
    product = {"productId": "888120"}
    with pytest.raises(FlowError) as error:
        workflow.publish(product)
    assert error.value.code == "SUBMIT_UNKNOWN"
    assert runtime.checkpoint(product)["status"] == "SUBMITTING"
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
    for key in ("title", "brand", "upload", "reference", "discount", "skuRows"):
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
    result = main.run(inputs, runtime, fetch=lambda *a: ({"brandName": "交悦"}, ["image.jpg"]), workflow_factory=workflow_factory(events, runtime))
    assert events == ["open", "category", "form", "publish", "close"]
    assert result["status"] == "SUCCEEDED"

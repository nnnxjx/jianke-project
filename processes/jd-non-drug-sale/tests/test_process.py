import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from modules.catalog import FlowError, image_urls, prices, read_products
from modules.runtime import Runtime, redact
from workflows.jd import CATEGORY_URL, SELECTORS, JdPage, column_item_xpath, column_xpath

spec = importlib.util.spec_from_file_location("jd_process_main", ROOT / "src/main.py")
main = importlib.util.module_from_spec(spec)
spec.loader.exec_module(main)


class Element:
    def __init__(self, text="", value="", visible=True, enabled=True):
        self.text, self.value = text, value
        self.visible, self.enabled = visible, enabled
        self.clicks, self.inputs = 0, []

    @property
    def states(self):
        return SimpleNamespace(is_displayed=self.visible, is_enabled=self.enabled)

    def attr(self, name):
        return None

    def click(self):
        self.clicks += 1
        return True

    def input(self, value, clear=True):
        self.inputs.append(value)
        self.value = str(value)

    def run_js(self, script):
        return None


class FakePage:
    def __init__(self, url=CATEGORY_URL):
        self.url = url
        self.elements, self.lists, self.snapshots = {}, {}, {}
        self.visits, self.screenshots = [], []

    def snapshot_response(self, index, *responses):
        self.snapshots[index] = list(responses)

    def set(self, locator, element):
        self.elements[locator] = element

    def ele(self, locator, timeout=0.1):
        return self.elements.get(locator)

    def eles(self, locator):
        return self.lists.get(locator, [])

    def get(self, url):
        self.visits.append(url)
        self.url = url

    def run_js(self, script, *args):
        queue = self.snapshots.get(args[0] if args else None)
        if not queue:
            return None
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def get_screenshot(self, path=None):
        self.screenshots.append(path)
        return path


class Recorder:
    def __init__(self, work):
        self.work = Path(work)
        self.events, self.states = [], {}

    def log(self, event, message, step, level="INFO", **fields):
        self.events.append((event, step, fields))

    def checkpoint(self, product, status=None, **fields):
        if status is not None:
            self.states[product["productId"]] = status
        current = self.states.get(product["productId"])
        return {"status": current} if current else None


@pytest.fixture
def inputs(tmp_path):
    path = tmp_path / "products.xlsx"
    book = Workbook()
    book.active.append(["商品ID", "通用名", "品牌", "商品规格", "类目一", "类目二", "类目三", "类目四",
                        "批准文号", "剂型", "药品剂型", "商品类别", "国产/进口", "药品分类",
                        "规格", "价格", "库存", "商家sku"])
    book.active.append(["888120", "", "交悦", "25毫升", "个护健康", "护理液", "私处护理", None,
                        "粤G妆网备字2020000", "", "", "", "", "", "1", 10.735, 99, "000123"])
    book.save(path)
    return {"excelPath": str(path), "mode": "publish",
            "pricing": {"jdPriceMultiplier": 0.9, "marketPriceMultiplier": 1.2}}


def test_excel_mapping_and_price_rounding(inputs):
    product, = read_products(inputs)
    assert product["skuCode"] == "000123"
    assert product["categories"] == ["个护健康", "护理液", "私处护理"]
    assert product["productSpec"] == "25毫升"
    assert product["spec"] == "1"
    assert product["jdPrice"] == "9.66"
    assert product["marketPrice"] == "10.74"


def test_pricing_never_guessed():
    with pytest.raises(FlowError) as error:
        prices({}, {})
    assert error.value.code == "INPUT_INVALID"
    with pytest.raises(FlowError) as error:
        prices({"价格": 12}, {})
    assert error.value.code == "PRICING_REQUIRED"


def test_market_price_below_jd_rejected():
    with pytest.raises(FlowError) as error:
        prices({"京东价": 10, "市场价": 9}, {})
    assert error.value.code == "INPUT_INVALID"


@pytest.mark.parametrize("value", [0, -1, "NaN", "Infinity", "oops"])
def test_bad_price_rejected(value):
    with pytest.raises(FlowError):
        prices({"京东价": value, "市场价": 12}, {})


def test_drug_category_and_missing_level_rejected(inputs):
    book = load_workbook(inputs["excelPath"])
    book.active["E2"] = "医药保健"
    book.save(inputs["excelPath"])
    with pytest.raises(FlowError) as error:
        read_products(inputs)
    assert error.value.code == "NON_DRUG_REQUIRED"
    book.active["E2"] = "个护健康"
    book.active["G2"] = None
    book.save(inputs["excelPath"])
    with pytest.raises(FlowError) as error:
        read_products(inputs)
    assert error.value.code == "INPUT_INVALID"
    book.close()


@pytest.mark.parametrize("patch", [{"productIds": ["999"]}, {"limit": 0}])
def test_missing_ids_and_invalid_limit(inputs, patch):
    with pytest.raises(FlowError):
        read_products({**inputs, **patch})


def test_api_images_use_sma_and_filter_hidden():
    payload = {"product": {"brandName": "交悦"}, "images": [
        {"smaImageUrl": "/img750/a.jpg"}, {"smaImageUrl": "/img750/a.jpg"},
        {"smaImageUrl": "/hidden.jpg", "imageUsage": 3},
        {"smaImageUrl": "https://example.com/b.png"}]}
    product, urls = image_urls({"mainData": payload})
    assert product["brandName"] == "交悦"
    assert urls == ["https://img.tianditao.com/img800/a.jpg", "https://example.com/b.png"]


def test_api_rejects_drugs_and_empty_images():
    for payload in [{"product": {"drug": True}}, {"product": {}}, {"mainData": None}]:
        with pytest.raises(FlowError):
            image_urls(payload)


def test_workdir_lock(tmp_path):
    with Runtime(tmp_path) as runtime:
        assert runtime.lock.exists()
        with pytest.raises(FlowError) as error:
            Runtime(tmp_path).__enter__()
        assert error.value.code == "WORKDIR_BUSY"
    assert not runtime.lock.exists()


def test_checkpoint_and_result_status(tmp_path):
    with Runtime(tmp_path) as runtime:
        product = {"productId": "888120"}
        runtime.checkpoint(product, "SUCCEEDED")
        assert runtime.checkpoint(product)["status"] == "SUCCEEDED"
        assert runtime.complete([{"status": "FAILED"}])["status"] == "FAILED"
    assert redact({"token": "private"}) == {"token": "***"}


def test_category_walks_levels_and_advances(tmp_path):
    page = FakePage()
    page.set(SELECTORS["categoryContent"], Element("类目选择"))
    for index, name in enumerate(["个护健康", "护理液", "私处护理"], 1):
        page.set(column_xpath(index), Element(f"column-{index}"))
        page.set(column_item_xpath(index, name), Element(name))
    page.set(SELECTORS["next"], Element("下一步"))
    page.set(SELECTORS["content"], Element("编辑页"))
    page.snapshot_response(2, {"count": 0, "text": ""}, {"count": 3, "text": "a|b|c"})
    page.snapshot_response(3, {"count": 0, "text": ""}, {"count": 2, "text": "d|e"})
    recorder = Recorder(tmp_path)
    JdPage(page, recorder, timeout=1).category(
        {"productId": "888120", "categories": ["个护健康", "护理液", "私处护理"]})
    assert page.elements[SELECTORS["next"]].clicks == 1
    assert recorder.events[-1][0] == "category.selected"


def test_category_searches_when_search_box_present(tmp_path):
    page = FakePage()
    page.set(SELECTORS["categoryContent"], Element("类目选择"))
    page.set(SELECTORS["categorySearch"], Element("搜索"))
    page.set(SELECTORS["next"], Element("下一步"))
    page.set(SELECTORS["content"], Element("编辑页"))
    option = Element("个护健康 > 护理液 > 私处护理")
    page.lists[SELECTORS["searchOptions"]] = [option]
    recorder = Recorder(tmp_path)
    JdPage(page, recorder, timeout=1).category(
        {"productId": "888120", "categories": ["个护健康", "护理液", "私处护理"]})
    assert page.elements[SELECTORS["categorySearch"]].inputs == ["私处护理"]
    assert option.clicks == 1
    assert page.elements[SELECTORS["next"]].clicks == 1
    assert any(event[0] == "category.searched" for event in recorder.events)


def test_category_falls_back_to_levels_when_no_search_match(tmp_path):
    page = FakePage()
    page.set(SELECTORS["categoryContent"], Element("类目选择"))
    page.set(SELECTORS["categorySearch"], Element("搜索"))
    page.set(SELECTORS["next"], Element("下一步"))
    page.set(SELECTORS["content"], Element("编辑页"))
    page.lists[SELECTORS["searchOptions"]] = [Element("其它 > 不匹配 > 路径")]
    page.snapshot_response(2, {"count": 0, "text": ""}, {"count": 3, "text": "a|b|c"})
    page.snapshot_response(3, {"count": 0, "text": ""}, {"count": 2, "text": "d|e"})
    for index, name in enumerate(["个护健康", "护理液", "私处护理"], 1):
        page.set(column_xpath(index), Element(f"column-{index}"))
        page.set(column_item_xpath(index, name), Element(name))
    recorder = Recorder(tmp_path)
    JdPage(page, recorder, timeout=1).category(
        {"productId": "888120", "categories": ["个护健康", "护理液", "私处护理"]})
    assert any(event[0] == "category.search_fallback" for event in recorder.events)
    assert page.elements[SELECTORS["next"]].clicks == 1
    assert recorder.events[-1][0] == "category.selected"


def test_wait_timeout_raises_page_timeout(tmp_path):
    workflow = JdPage(FakePage(), Recorder(tmp_path), timeout=.2)
    with pytest.raises(FlowError) as error:
        workflow.click("submit")
    assert error.value.code == "PAGE_TIMEOUT"


def test_fill_reads_back_value(tmp_path):
    page = FakePage()
    element = Element()
    page.set(SELECTORS["title"], element)
    JdPage(page, Recorder(tmp_path), timeout=1).fill("title", "芳香护理液(交悦) 25毫升")
    assert element.value == "芳香护理液(交悦) 25毫升"


def test_run_validate_returns_validated_without_browser(inputs, tmp_path):
    with Runtime(tmp_path) as runtime:
        result = main.run({**inputs, "mode": "validate"}, runtime)
    assert result["items"][0]["status"] == "VALIDATED"
    assert result["status"] == "SUCCEEDED"


def test_prepare_requires_single_product(inputs, tmp_path):
    book = load_workbook(inputs["excelPath"])
    book.active.append(["888121", "", "", "10毫升", "个护健康", "护理液", "私处护理", None,
                        "", "", "", "", "", "", "1", 9.9, 1, "000124"])
    book.save(inputs["excelPath"])
    book.close()
    with Runtime(tmp_path) as runtime:
        with pytest.raises(FlowError) as error:
            main.run({**inputs, "mode": "prepare"}, runtime)
    assert error.value.code == "INPUT_INVALID"


def test_flat_sheet_uses_default_categories_and_stock(tmp_path):
    path = tmp_path / "flat.xlsx"
    book = Workbook()
    book.active.append(["ID", "商品名称", "规格", "价格"])
    book.active.append([910332, "紫花地丁抑菌膏(西域霸王)", "30G/瓶", 12.9])
    book.save(path)
    product, = read_products({"excelPath": str(path), "categories": ["个护健康", "护理液", "私处护理"],
                              "stock": 999, "pricing": {"jdPriceMultiplier": 1}})
    assert product["productId"] == "910332"
    assert product["title"] == "紫花地丁抑菌膏(西域霸王)"
    assert product["productSpec"] == "30G/瓶"
    assert product["spec"] == ""
    assert product["stock"] == "999"
    assert product["jdPrice"] == "12.90"
    assert product["marketPrice"] == "12.90"


@pytest.mark.parametrize("patch", [{"categories": ["个护健康", "护理液", "私处护理"]}, {"stock": 999}])
def test_flat_sheet_requires_categories_and_stock(tmp_path, patch):
    path = tmp_path / "flat.xlsx"
    book = Workbook()
    book.active.append(["ID", "商品名称", "规格", "价格"])
    book.active.append([910332, "紫花地丁抑菌膏(西域霸王)", "30G/瓶", 12.9])
    book.save(path)
    with pytest.raises(FlowError) as error:
        read_products({"excelPath": str(path), "pricing": {"marketPriceMultiplier": 1.2}, **patch})
    assert error.value.code == "INPUT_INVALID"


def test_duplicate_ids_rejected_unless_skip_requested(tmp_path):
    path = tmp_path / "flat.xlsx"
    book = Workbook()
    book.active.append(["ID", "商品名称", "规格", "价格"])
    book.active.append([910332, "紫花地丁抑菌膏(西域霸王)", "30G/瓶", 12.9])
    book.active.append([910332, "紫花地丁抑菌膏(西域霸王)", "30G/瓶", 12.9])
    book.save(path)
    base = {"excelPath": str(path), "categories": ["个护健康", "护理液", "私处护理"],
            "stock": 999, "pricing": {"jdPriceMultiplier": 1}}
    with pytest.raises(FlowError) as error:
        read_products(base)
    assert error.value.code == "INPUT_INVALID"
    assert len(read_products({**base, "skipDuplicates": True})) == 1

import ast
import re
from pathlib import Path
from datetime import datetime
import requests


ROOT = Path(__file__).resolve().parents[1]
MAIN_FILE = ROOT / "src" / "pdd_sale" / "main.py"
BASE_FLOW_FILE = ROOT / "src" / "pdd_sale" / "base_flow.py"
CHROME_FILE = ROOT / "src" / "pdd_sale" / "main_chrome.py"
EDGE_FILE = ROOT / "src" / "pdd_sale" / "main_edge.py"
SPEC_FILE = ROOT / "pdd_sale.spec"
BUILD_MANIFEST_FILE = ROOT / "requirements-pdd-sale-build.txt"
BUILD_SCRIPT_FILE = ROOT / "build_pdd_sale.ps1"


def read_main_text() -> str:
    return MAIN_FILE.read_text(encoding="utf-8")


def read_base_flow_text() -> str:
    return BASE_FLOW_FILE.read_text(encoding="utf-8")


def load_parse_simple_date() -> object:
    tree = ast.parse(read_base_flow_text(), filename=str(BASE_FLOW_FILE))

    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_parse_simple_date":
            module = ast.Module(body=[node], type_ignores=[])
            namespace = {"datetime": datetime}
            exec(compile(module, filename=str(BASE_FLOW_FILE), mode="exec"), namespace)
            return namespace[node.name]

    raise AssertionError(
        "Could not locate _parse_simple_date() in pdd_sale main module"
    )


def read_spec_text() -> str:
    return SPEC_FILE.read_text(encoding="utf-8")


def read_build_manifest_lines() -> list[str]:
    return [
        line.strip()
        for line in BUILD_MANIFEST_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def read_build_script_text() -> str:
    return BUILD_SCRIPT_FILE.read_text(encoding="utf-8")


def main_import_statements() -> set[str]:
    tree = ast.parse(read_main_text(), filename=str(MAIN_FILE))
    imports: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imports.add(node.module)

    return imports


def spec_analysis_call() -> ast.Call:
    tree = ast.parse(read_spec_text(), filename=str(SPEC_FILE))

    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not isinstance(node.value, ast.Call):
            continue
        if not isinstance(node.value.func, ast.Name):
            continue
        if node.value.func.id == "Analysis":
            return node.value

    raise AssertionError("Could not locate the Analysis() call in pdd_sale.spec")


def spec_exe_call() -> ast.Call:
    tree = ast.parse(read_spec_text(), filename=str(SPEC_FILE))

    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not isinstance(node.value, ast.Call):
            continue
        if not isinstance(node.value.func, ast.Name):
            continue
        if node.value.func.id == "EXE":
            return node.value

    raise AssertionError("Could not locate the EXE() call in pdd_sale.spec")


def keyword_value(call: ast.Call, keyword_name: str) -> ast.expr:
    for keyword in call.keywords:
        if keyword.arg == keyword_name:
            return keyword.value

    raise AssertionError(f"Could not locate `{keyword_name}=` in spec call")


def literal_runtime_datas() -> list[tuple[object, ...]]:
    datas_value = keyword_value(spec_analysis_call(), "datas")
    return ast.literal_eval(datas_value)


def test_pdd_sale_main_excludes_packaging_hostile_imports() -> None:
    imports = main_import_statements()

    assert "doctest" not in imports
    assert "numpy.matrixlib.defmatrix" not in imports


def test_parse_simple_date_accepts_datetime_suffix() -> None:
    parse_simple_date = load_parse_simple_date()

    assert parse_simple_date("2026-04-21 00:00:00") == datetime(2026, 4, 21)


def test_pdd_sale_spec_disables_debug_builds() -> None:
    debug_value = keyword_value(spec_exe_call(), "debug")

    assert isinstance(debug_value, ast.Constant)
    assert debug_value.value is False


def test_pdd_sale_spec_keeps_python_archive_enabled() -> None:
    noarchive_value = keyword_value(spec_analysis_call(), "noarchive")

    assert isinstance(noarchive_value, ast.Constant)
    assert noarchive_value.value is False


def test_pdd_sale_spec_does_not_bundle_entire_resources_tree() -> None:
    datas = literal_runtime_datas()

    assert ("resources", "resources") not in datas


def test_pdd_sale_spec_includes_stealth_script_as_runtime_data() -> None:
    datas = literal_runtime_datas()

    assert ("resources/stealth.min.js", "resources") in datas


def test_pdd_sale_spec_keeps_app_icon_out_of_runtime_datas() -> None:
    datas = literal_runtime_datas()

    assert ("resources/icon/pdd.ico", "resources/icon") not in datas


def test_pdd_sale_build_manifest_lists_required_packages() -> None:
    assert read_build_manifest_lines() == [
        "pyinstaller",
        "pandas",
        "openpyxl",
        "selenium",
        "requests",
        "beautifulsoup4",
        "pyautogui",
        "pyperclip",
        "webdriver-manager",
        "undetected-chromedriver",
    ]


def test_build_script_exists_and_uses_uv() -> None:
    assert BUILD_SCRIPT_FILE.exists()

    script = read_build_script_text()

    assert re.search(r"Get-Command\s+uv", script)
    assert re.search(r"uv\s+venv\s+\$VenvPath", script)
    assert re.search(
        r"uv\s+pip\s+install\s+--python\s+\$PythonPath\s+--upgrade\s+-r\s+\$RequirementsPath",
        script,
    )
    assert re.search(r"Push-Location\s+\$Root", script)
    assert re.search(r"--distpath\s+\$DistPath", script)
    assert re.search(r"--workpath\s+\$WorkPath", script)
    assert re.search(r"\$PythonPath\s+-m\s+PyInstaller[\s\S]*\$SpecPath", script)
    assert ".venv-pdd-sale-build" in script
    assert "requirements-pdd-sale-build.txt" in script
    assert "pdd_sale.spec" in script


def test_pdd_sale_base_flow_exists() -> None:
    assert BASE_FLOW_FILE.exists()


def test_pdd_sale_base_flow_defines_category_page_mode_helpers() -> None:
    tree = ast.parse(read_base_flow_text(), filename=str(BASE_FLOW_FILE))
    method_names = {
        node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
    }

    assert "detect_category_page_mode" in method_names
    assert "initialize_legacy_category_page" in method_names
    assert "prepare_ab_category_page" in method_names
    assert "wait_for_ab_category_ready" in method_names
    assert "wait_for_ab_standard_properties_ready" in method_names


def test_pdd_sale_base_flow_defines_ab_category_handlers() -> None:
    tree = ast.parse(read_base_flow_text(), filename=str(BASE_FLOW_FILE))
    method_names = {
        node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
    }

    assert "handle_ab_otc_category" in method_names
    assert "handle_ab_rx_category" in method_names


def test_pdd_sale_base_flow_process_routes_by_detected_page_mode() -> None:
    text = read_base_flow_text()

    assert "page_mode = self.detect_category_page_mode()" in text
    assert 'if page_mode == "legacy":' in text
    assert 'elif page_mode == "ab":' in text
    assert "当前商品分类页面布局不支持" in text


def test_pdd_sale_base_flow_recognizes_ab_category_page_markers() -> None:
    text = read_base_flow_text()

    assert "goodsCarouselId" in text
    assert "goodsNameId" in text
    assert "selectedCateId" in text
    assert "standardPropertyId" in text
    assert "bottomSubmitBtnId" in text


def test_pdd_sale_base_flow_waits_for_ab_standard_properties_before_next_step() -> None:
    text = read_base_flow_text()

    assert "properties.[0]" in text
    assert "品牌" in text
    assert "药品通用名" in text
    assert "药品规格" in text
    assert "批准文号" in text
    assert "wait_for_ab_standard_properties_ready()" in text


def test_pdd_sale_base_flow_ab_readiness_keeps_category_and_property_panels() -> None:
    text = read_base_flow_text()

    assert '//*[@id="selectedCateId"]' in text
    assert '//*[@id="standardPropertyId"]' in text
    assert "has_recommendation_panel" in text


def test_pdd_sale_base_flow_ab_readiness_recognizes_manual_category_fallback_ui() -> (
    None
):
    text = read_base_flow_text()

    assert (
        "\u6682\u65e0\u63a8\u8350\u7684\u5206\u7c7b\uff0c\u70b9\u51fb\u624b\u52a8\u9009\u62e9\u5206\u7c7b"
        in text
    )
    assert "choose_cate_new" in text
    assert (
        'contains(.,"\u6682\u65e0\u63a8\u8350\u7684\u5206\u7c7b\uff0c\u70b9\u51fb\u624b\u52a8\u9009\u62e9\u5206\u7c7b")'
        in text
    )
    assert 'contains(@class,"catePredictList_chooseByUser")' in text


def test_pdd_sale_base_flow_ab_readiness_no_longer_requires_checked_recommendation() -> (
    None
):
    text = read_base_flow_text()
    start = text.index("def wait_for_ab_category_ready")
    end = text.index("def get_expected_ab_first_category", start)
    block = text[start:end]

    assert "chooseCategory" in block
    assert 'contains(@class,"checked")' not in block
    assert "has_selected_item" not in block
    assert '@data-tracking-viewid="choose_cate_new"' in block
    assert (
        '//*[@id="selectedCateId"]//button[@data-tracking-viewid="choose_cate_new"]'
        not in block
    )


def test_pdd_sale_base_flow_keeps_ab_pre_and_post_property_waits() -> None:
    text = read_base_flow_text()

    assert "time.sleep(random.uniform(2, 3))" in text
    assert "time.sleep(random.uniform(1, 2))" in text


def test_pdd_sale_base_flow_rx_wait_order_is_stable() -> None:
    text = read_base_flow_text()
    start = text.index("def handle_ab_rx_category")
    end = text.index("def handle_ab_otc_category")
    block = text[start:end]

    assert block.index("self.wait_after_ui_action()") < block.index(
        "if not self.wait_for_ab_standard_properties_ready():"
    )
    assert block.index(
        "if not self.wait_for_ab_standard_properties_ready():"
    ) < block.rindex("self.wait_after_ui_action()")


def test_pdd_sale_base_flow_otc_wait_order_is_stable() -> None:
    text = read_base_flow_text()
    start = text.index("def handle_ab_otc_category")
    end = text.index("def handle_rx_category")
    block = text[start:end]

    assert block.index("time.sleep(random.uniform(2, 3))") < block.index(
        "if not self.wait_for_ab_standard_properties_ready():"
    )
    assert block.index(
        "if not self.wait_for_ab_standard_properties_ready():"
    ) < block.index("time.sleep(random.uniform(1, 2))")
    assert block.index("time.sleep(random.uniform(1, 2))") < block.index(
        "if not self.proceed_ab_category_to_goods_form():"
    )


def test_pdd_sale_base_flow_ab_otc_search_uses_approval_number_input() -> None:
    text = read_base_flow_text()
    start = text.index("def handle_ab_otc_category")
    end = text.index("def handle_rx_category")
    block = text[start:end]

    assert 'find_property_input_by_label("批准文号")' in block
    assert "scrollIntoView" in block
    assert "search_placeholder" not in block
    assert 'f"{brand} {tongyongming}"' not in block
    assert '"当前品牌+通用名不存在标品"' not in block
    assert '"当前批药准字不存在标品"' in block


def test_pdd_sale_base_flow_legacy_otc_search_uses_approval_number_input() -> None:
    text = read_base_flow_text()
    start = text.index("def handle_otc_category")
    end = text.index("def otc_select_category")
    block = text[start:end]

    assert "search_standard_product(" in block
    assert 'find_property_input_by_label("批准文号")' in block
    assert "search_placeholder" not in block
    assert 'f"{brand} {tongyongming}"' not in block
    assert '"当前批药准字不存在标品"' in block


def test_pdd_sale_base_flow_keeps_server_verify_disabled() -> None:
    text = read_base_flow_text()

    assert "# if not self.server_verify(df):" in text
    assert "#     return False" in text


def test_pdd_sale_base_flow_preserves_legacy_otc_locator_setup() -> None:
    text = read_base_flow_text()

    assert "beast-core-tab-top" in text
    assert "cate_tree_tab" in text
    assert 'find_property_input_by_label("批准文号")' in text


def test_pdd_sale_base_flow_defines_canonical_class() -> None:
    text = read_base_flow_text()

    assert "class BasePDDSaleFlow:" in text
    assert "def _create_browser(self):" in text


def test_pdd_sale_base_flow_otc_drug_name_uses_excel_drug_name() -> None:
    text = read_base_flow_text()

    assert "def fill_otc_basic_info(" in text
    assert "drug_name," in text
    assert '("药品名称", drug_name, "input")' in text
    assert 'otc_drug_name = f"{brand} {tongyongming}"' not in text


def test_pdd_sale_base_flow_otc_uses_label_based_property_locators() -> None:
    text = read_base_flow_text()

    assert "self.fill_property_dropdown_by_label(" in text
    assert "goods-propertys" not in text


def test_pdd_sale_base_flow_otc_remaining_shelf_life_uses_generic_label_locator() -> (
    None
):
    text = read_base_flow_text()

    assert 'label[contains(.,"剩余保质期")]' in text
    assert "following-sibling::div//input" in text


def test_pdd_sale_base_flow_uses_shared_property_input_helper() -> None:
    text = read_base_flow_text()

    assert "def find_property_input_by_label(" in text
    assert "def fill_property_input_by_label(" in text
    assert "def fill_property_dropdown_by_label(" in text
    assert "self.find_property_input_by_label(label)" in text
    assert "self.fill_property_dropdown_by_label(" in text
    assert "self.fill_property_input_by_label(field_name, field_value)" in text
    assert '("剩余保质期", shelf_life, "dropdown")' in text
    assert 'self.find_property_input_by_label("到期日期")' in text
    assert 'contains(@class,"property-item")' in text
    assert 'contains(@class,"property-item-label")' in text


def test_pdd_sale_base_flow_defines_otc_fallback_helpers() -> None:
    tree = ast.parse(read_base_flow_text(), filename=str(BASE_FLOW_FILE))
    method_names = {
        node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
    }

    assert "get_otc_effective_period_value_and_unit" in method_names
    assert "get_otc_drug_category_from_approval" in method_names


def test_pdd_sale_base_flow_otc_category_defaults_to_middle_herb_when_unknown() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)

    assert flow.get_otc_drug_category_from_approval("国药准字A123") == "中药"


def test_pdd_sale_base_flow_otc_category_maps_z_h_s() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)

    assert flow.get_otc_drug_category_from_approval("国药准字Z37021269") == "中药"
    assert flow.get_otc_drug_category_from_approval("国药准字H2010XXXX") == "化学药"
    assert flow.get_otc_drug_category_from_approval("国药准字S2010XXXX") == "生物制品"


def test_pdd_sale_base_flow_otc_mass_date_under_30_uses_days() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)

    assert flow.get_otc_effective_period_value_and_unit(30) == (30, "天")


def test_pdd_sale_base_flow_otc_mass_date_over_30_uses_rounded_months() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)

    assert flow.get_otc_effective_period_value_and_unit(45) == (2, "月")


def test_pdd_sale_base_flow_otc_mass_date_empty_returns_none() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)

    assert flow.get_otc_effective_period_value_and_unit("") is None


def test_pdd_sale_base_flow_otc_basic_info_mentions_new_fields() -> None:
    text = read_base_flow_text()

    assert '("生产企业", str(manufacturer or "").strip(), "input")' in text
    assert 'find_property_input_by_label("有效期")' in text
    assert '("使用剂量", str(dosage or "").strip(), "input")' in text
    assert (
        '("产品剂型", str(formulation or "").strip(), "searchable_dropdown")'
        in text
    )
    assert "self.get_otc_drug_category_from_approval(approval_no)" in text
    assert '("用法", dosage, "dropdown")' in text
    assert '("剩余保质期", shelf_life, "dropdown")' in text


def test_pdd_sale_base_flow_rx_basic_info_fills_permit_holder() -> None:
    text = read_base_flow_text()
    start = text.index("def fill_rx_basic_info")
    end = text.index("def handle_otc_category")
    block = text[start:end]

    assert 'permit_holder = df["上市许可持有人"]' in block
    assert (
        'self.fill_property_input_by_label("上市许可持有人", permit_holder)'
        in block
    )


def test_pdd_sale_base_flow_otc_effective_period_uses_select_header() -> None:
    text = read_base_flow_text()

    assert (
        'effective_period_input = self.find_property_input_by_label("有效期")' in text
    )
    assert "use_select_header=False" in text
    assert (
        'select_xpath = f\'//label[contains(.,"{label}")]/ancestor::*[@data-testid="beast-core-form-item"][1]//div[@data-testid="beast-core-select-header"]\''
        in text
    )


def test_pdd_sale_base_flow_otc_basic_info_uses_product_fallback_fields() -> None:
    text = read_base_flow_text()

    assert 'productData["product"]["manufacturer"]' in text
    assert 'productData["product"]["massDate"]' in text
    assert 'productData["product"]["dosage"]' in text
    assert 'productData["product"].get("formulation")' in text
    assert 'df["批准文号"]' in text


def test_pdd_sale_base_flow_otc_skips_add_spec_type_when_model_is_selected() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    class FakeElement:
        def get_attribute(self, name):
            assert name == "value"
            return "型号"

    class FakeDriver:
        def doesWebElementExist(self, xpath):
            assert "goods-spec-row" in xpath
            return True

        def find_element(self, xpath):
            return FakeElement()

    flow = object.__new__(BasePDDSaleFlow)
    flow.driver = FakeDriver()
    clicked = []
    flow.safe_click = lambda xpath: clicked.append(xpath)

    assert flow.ensure_otc_spec_type("盒") is True
    assert clicked == []


def test_pdd_sale_base_flow_otc_adds_spec_type_when_model_is_not_selected(
    monkeypatch,
) -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow
    from src.pdd_sale import base_flow

    class FakeDriver:
        def doesWebElementExist(self, xpath):
            assert "goods-spec-row" in xpath
            return False

    flow = object.__new__(BasePDDSaleFlow)
    flow.driver = FakeDriver()
    clicked = []
    flow.safe_click = lambda xpath: clicked.append(xpath) or True
    monkeypatch.setattr(base_flow.base, "wait_random_time", lambda *_: None)

    assert flow.ensure_otc_spec_type("盒") is True
    assert clicked == [
        '//button[contains(.,"添加规格类型")]',
        '//input[@placeholder= "规格类型1"]',
        '//div[contains(@class,"dropdownMain")]//ul/li[contains(.,"盒")]',
    ]


def test_pdd_sale_base_flow_dropdown_helper_skips_readonly_fields() -> None:
    text = read_base_flow_text()
    start = text.index("def fill_property_dropdown_by_label")
    end = text.index("def handle_ab_rx_category")
    block = text[start:end]

    assert 'input_element.get_attribute("disabled")' in block
    assert '"readonly"' in block
    assert "if searchable:" in block
    assert "input_element.send_keys(option_text)" in block


def test_pdd_sale_base_flow_legacy_otc_passes_permit_holder() -> None:
    text = read_base_flow_text()
    start = text.index("def handle_otc_category")
    end = text.index("def otc_select_category")
    block = text[start:end]

    assert 'permit_holder = df["上市许可持有人"]' in block
    assert "permit_holder" in block[block.index("self.fill_otc_basic_info(") :]


def test_pdd_sale_base_flow_search_standard_product_accepts_element_input() -> None:
    text = read_base_flow_text()

    assert "def search_standard_product(" in text
    assert 'if hasattr(search_input, "click")' in text
    assert "search_input_element = search_input" in text
    assert "search_input_element.send_keys(biaopin)" in text


def test_pdd_sale_base_flow_legacy_handlers_use_remote_standard_search() -> None:
    text = read_base_flow_text()

    rx_block = text[
        text.index("def handle_rx_category") : text.index("def handle_otc_category")
    ]
    otc_block = text[
        text.index("def handle_otc_category") : text.index("def otc_select_category")
    ]

    assert "search_standard_product(" in rx_block
    assert "search_standard_product(" in otc_block


def test_pdd_sale_base_flow_defines_drug_spec_match_multi_helper() -> None:
    tree = ast.parse(read_base_flow_text(), filename=str(BASE_FLOW_FILE))
    method_names = {
        node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
    }

    assert "match_standard_product_with_remote_service" in method_names


def test_pdd_sale_base_flow_drug_spec_match_multi_helper_uses_remote_service_first() -> (
    None
):
    text = read_base_flow_text()

    assert "drugSpecMatchMulti" in text
    assert "selected_index" in text
    assert "source = (" in text
    assert 'print(f"标品接口返回: {result}")' in text
    assert 'print(f"标品接口最终选择: {eles[selected_index].text}")' in text
    assert "return self.select_matching_standard_product" not in text


def test_pdd_sale_base_flow_remote_match_helper_treats_null_selected_as_no_match() -> (
    None
):
    text = read_base_flow_text()

    assert "selected is None or selected_index is None or selected_index < 0" in text


def test_pdd_sale_base_flow_remote_match_helper_persists_reason_to_error_message() -> (
    None
):
    text = read_base_flow_text()

    assert "reasoning" in text or "reason" in text
    assert "self.error_message" in text


def test_pdd_sale_base_flow_remote_match_helper_posts_multipart_source() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    class StubElement:
        def __init__(self, text):
            self.text = text

    class StubBrowser:
        def __init__(self):
            self.clicked = []

        def execute_script(self, script, element):
            self.clicked.append((script, element.text))

        def quit(self):
            return None

    class StubResponse:
        text = '{"code": "0", "data": "{\\"selected\\": \\"命中\\", \\"selected_index\\": 0}"}'

    flow = object.__new__(BasePDDSaleFlow)
    flow.browser = StubBrowser()
    flow.error_message = ""

    payloads = []

    def fake_post(url, data=None, files=None, json=None, timeout=None, **kwargs):
        payloads.append(
            {
                "url": url,
                "data": data,
                "files": files,
                "json": json,
                "timeout": timeout,
            }
        )
        return StubResponse()

    original_post = requests.post
    requests.post = fake_post
    try:
        matched = flow.match_standard_product_with_remote_service(
            [StubElement("候选A")],
            "品牌",
            "通用名100%",
            "10%*12片",
            "无候选",
        )
    finally:
        requests.post = original_post

    assert matched is True
    assert payloads == [
        {
            "url": "http://mgmt-gateway.tst.jianke.com/connector/common/process/drugSpecMatchMulti",
            "data": None,
            "files": {
                "source": (
                    None,
                    "标准品：品牌\t通用名100%\t10%*12片\n候选列表：\n候选A",
                )
            },
            "json": None,
            "timeout": 30,
        }
    ]
    assert flow.browser.clicked == [("arguments[0].click();", "候选A")]


def test_pdd_sale_base_flow_remote_match_helper_accepts_fenced_json_data() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    class StubElement:
        def __init__(self, text):
            self.text = text

    class StubBrowser:
        def __init__(self):
            self.clicked = []

        def execute_script(self, script, element):
            self.clicked.append((script, element.text))

        def quit(self):
            return None

    class StubResponse:
        text = (
            '{"code": "0", "message": "成功", "data": '
            '"```json\\n{\\n  \\"selected\\": \\"候选B\\",\\n'
            '  \\"selected_index\\": 1,\\n  \\"reasoning\\": \\"命中原因\\"\\n}\\n```"}'
        )

    flow = object.__new__(BasePDDSaleFlow)
    flow.browser = StubBrowser()
    flow.error_message = ""

    original_post = requests.post
    requests.post = lambda *args, **kwargs: StubResponse()
    try:
        matched = flow.match_standard_product_with_remote_service(
            [StubElement("候选A"), StubElement("候选B")],
            "品牌",
            "通用名",
            "规格",
            "无候选",
        )
    finally:
        requests.post = original_post

    assert matched is True
    assert flow.browser.clicked == [("arguments[0].click();", "候选B")]


def test_pdd_sale_base_flow_remote_match_helper_falls_back_when_remote_result_is_contradictory() -> (
    None
):
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    class StubElement:
        def __init__(self, text):
            self.text = text

    class StubBrowser:
        def __init__(self):
            self.clicked = []

        def execute_script(self, script, element):
            self.clicked.append((script, element.text))

        def quit(self):
            return None

    class StubResponse:
        text = (
            '{"code": "0", "message": "成功", "data": '
            '"```json\\n{\\n  \\"selected\\": null,\\n'
            '  \\"selected_index\\": -1,\\n  \\"reasoning\\": \\"候选品6应被选中。\\"\\n}\\n```"}'
        )

    flow = object.__new__(BasePDDSaleFlow)
    flow.browser = StubBrowser()
    flow.error_message = ""

    original_post = requests.post
    requests.post = lambda *args, **kwargs: StubResponse()
    try:
        matched = flow.match_standard_product_with_remote_service(
            [
                StubElement("兰奇妥 甲硝唑氯己定洗剂 300ml/瓶"),
                StubElement("鑫烨 甲硝唑氯己定洗剂 50ml*5瓶/盒"),
                StubElement("佑效 甲硝唑氯己定洗剂 300ml/盒"),
                StubElement("恩威 甲硝唑氯己定洗剂 50ml*3瓶/盒"),
                StubElement("天龙 甲硝唑氯己定洗剂 50ml*6瓶/盒"),
                StubElement("天龙 甲硝唑氯己定洗剂 200ml*1瓶/盒"),
            ],
            "天龙",
            "甲硝唑氯己定洗剂",
            "200ml",
            "无候选",
        )
    finally:
        requests.post = original_post

    assert matched is True
    assert flow.browser.clicked == [
        ("arguments[0].click();", "天龙 甲硝唑氯己定洗剂 200ml*1瓶/盒")
    ]


def test_pdd_sale_base_flow_defines_ab_recommendation_decision_helpers() -> None:
    tree = ast.parse(read_base_flow_text(), filename=str(BASE_FLOW_FILE))
    method_names = {
        node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
    }

    assert "get_expected_ab_first_category" in method_names
    assert "get_selected_ab_recommendation_text" in method_names
    assert "should_use_manual_ab_category_selection" in method_names


def test_pdd_sale_base_flow_expected_ab_first_category_returns_rx() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)

    assert flow.get_expected_ab_first_category("处方药/中成药") == "处方药"


def test_pdd_sale_base_flow_expected_ab_first_category_defaults_to_otc() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)

    assert flow.get_expected_ab_first_category("OTC甲类") == "OTC药品"


def test_pdd_sale_base_flow_selected_ab_recommendation_returns_selected_text() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    class StubDriver:
        def doesWebElementExist(self, xpath):
            return True

    class StubElement:
        text = "OTC药品 > OTC药品 > 妇科用药"

    class StubBrowser:
        def find_element(self, by, xpath):
            return StubElement()

        def quit(self):
            return None

    flow = object.__new__(BasePDDSaleFlow)
    flow.driver = StubDriver()
    flow.browser = StubBrowser()

    assert flow.get_selected_ab_recommendation_text() == "OTC药品 > OTC药品 > 妇科用药"


def test_pdd_sale_base_flow_selected_ab_recommendation_returns_empty_without_selection() -> (
    None
):
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    class StubDriver:
        def doesWebElementExist(self, xpath):
            return False

    class StubBrowser:
        def quit(self):
            return None

    flow = object.__new__(BasePDDSaleFlow)
    flow.driver = StubDriver()
    flow.browser = StubBrowser()

    assert flow.get_selected_ab_recommendation_text() == ""


def test_pdd_sale_base_flow_manual_ab_fallback_uses_no_selected_recommendation() -> (
    None
):
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)
    flow.get_selected_ab_recommendation_text = lambda: ""

    assert flow.should_use_manual_ab_category_selection("OTC甲类") is True


def test_pdd_sale_base_flow_manual_ab_fallback_accepts_matching_first_level() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)
    flow.get_selected_ab_recommendation_text = lambda: "OTC药品 > OTC药品 > 妇科用药"

    assert flow.should_use_manual_ab_category_selection("OTC甲类") is False


def test_pdd_sale_base_flow_manual_ab_fallback_rejects_mismatched_first_level() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)
    flow.get_selected_ab_recommendation_text = lambda: "处方药 > OTC药品 > 妇科用药"

    assert flow.should_use_manual_ab_category_selection("OTC甲类") is True


def test_pdd_sale_base_flow_defines_manual_ab_category_helper() -> None:
    tree = ast.parse(read_base_flow_text(), filename=str(BASE_FLOW_FILE))
    method_names = {
        node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
    }

    assert "select_ab_category_manually" in method_names


def test_pdd_sale_base_flow_manual_ab_helper_supports_both_entry_buttons() -> None:
    text = read_base_flow_text()

    assert '//button[@data-tracking-viewid="choose_cate_new"]' in text
    assert 'data-tracking-viewid="manually_select_product_category"' in text


def test_pdd_sale_base_flow_manual_ab_helper_selects_expected_first_level_category() -> (
    None
):
    text = read_base_flow_text()

    assert 'contains(@class,"content-cat")' in text
    assert 'contains(normalize-space(.),"处方药")' in text
    assert 'contains(normalize-space(.),"OTC药品")' in text


def test_pdd_sale_base_flow_manual_ab_helper_walks_later_category_columns() -> None:
    text = read_base_flow_text()

    assert "item-group-container-v4" in text
    assert "position()=2" in text
    assert "position()=3" in text
    assert "position()=4" in text


def test_pdd_sale_base_flow_manual_ab_helper_selects_otc_second_level_before_defaults() -> (
    None
):
    text = read_base_flow_text()

    assert 'contains(normalize-space(.),"OTC药品")' in text
    assert 'expected_first_category == "OTC药品"' in text
    assert "second_level_default_xpath" in text
    assert "AB分类页手动选择二级分类失败" in text


def test_pdd_sale_base_flow_manual_ab_helper_selects_rx_second_level() -> None:
    text = read_base_flow_text()

    assert 'expected_first_category == "处方药"' in text
    assert "AB分类页手动选择处方药二级分类" not in text


def test_pdd_sale_base_flow_manual_ab_helper_confirms_modal_selection() -> None:
    text = read_base_flow_text()

    assert 'data-testid="beast-core-modal"' in text
    assert 'contains(.,"确认")' in text
    assert "AB分类页手动选择分类确认失败" in text


def test_pdd_sale_base_flow_manual_ab_helper_waits_for_category_panel_return() -> None:
    text = read_base_flow_text()

    assert '//*[@id="selectedCateId"]' in text
    assert '//*[@id="standardPropertyId"]' in text
    assert "AB分类页手动选择分类后页面未恢复可用状态" in text


def test_entry_scripts_import_base_flow() -> None:
    for file_path in (MAIN_FILE, CHROME_FILE, EDGE_FILE):
        text = file_path.read_text(encoding="utf-8")

        assert "base_flow" in text
        assert "BasePDDSaleFlow" in text


def test_entry_scripts_keep_public_pdd_sale_class() -> None:
    for file_path in (MAIN_FILE, CHROME_FILE, EDGE_FILE):
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
        class_names = {
            node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
        }

        assert "PDD_Sale" in class_names


def test_main_py_is_thin_default_browser_wrapper() -> None:
    text = read_main_text()

    assert "class PDD_Sale(BasePDDSaleFlow):" in text
    assert "def _create_browser(self):" in text
    assert "undriver_detection()" in text
    assert "def process_single_product" not in text


def test_chrome_and_edge_are_thin_browser_wrappers() -> None:
    browser_constructors = {
        CHROME_FILE: "detection",
        EDGE_FILE: "edge_detection",
    }
    for file_path, browser_ctor in browser_constructors.items():
        text = file_path.read_text(encoding="utf-8")

        assert "class PDD_Sale(BasePDDSaleFlow):" in text
        assert "def _create_browser(self):" in text
        assert browser_ctor in text
        assert "def process_single_product" not in text
        assert "def fill_otc_basic_info" not in text


def test_edge_detection_uses_dynamic_driver_resolution() -> None:
    driver_file = ROOT / "src" / "common" / "utils" / "driver.py"
    text = driver_file.read_text(encoding="utf-8")

    assert "def _get_edgedriver_path(" in text
    assert "Service(executable_path=_get_edgedriver_path(edge_path))" in text
    assert "msedgedriver140.exe" not in text

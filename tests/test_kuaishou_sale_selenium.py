from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MAIN_SELENIUM_FILE = ROOT / "src" / "kuaishou_sale" / "main_selenium.py"
DRIVER_FILE = ROOT / "src" / "common" / "utils" / "driver.py"


def read_main_selenium_text() -> str:
    return MAIN_SELENIUM_FILE.read_text(encoding="utf-8")


def read_driver_text() -> str:
    return DRIVER_FILE.read_text(encoding="utf-8")


def test_kuaishou_selenium_has_common_post_action_wait() -> None:
    text = read_main_selenium_text()

    assert "def wait_after_ui_action(" in text
    assert "base.wait_random_time(2, 3)" in text
    assert "self.wait_after_ui_action()" in text


def test_kuaishou_selenium_uses_safe_type_wrapper() -> None:
    text = read_main_selenium_text()

    assert "def safe_type(" in text
    assert "self.safe_type('//input[@id=\"standardName\"]', search_title)" in text
    assert '" ant-table-row "' in text
    assert '" ant-table-cell "' in text
    assert "def safe_type_first_existing(" in text
    assert '//tbody/tr[td[1][normalize-space()="{package_label}"]]' in text
    assert 'f"{virtual_row_xpath}//{cell_xpath}[3]//input"' in text
    assert 'f"{legacy_row_xpath}//td[3]//input"' in text


def test_undriver_detection_allows_new_product_popup() -> None:
    text = read_driver_text()

    assert 'chrome_option.add_argument("--disable-popup-blocking")' in text
    assert '"profile.default_content_setting_values.popups": 1' in text


def test_kuaishou_selenium_skips_storage_when_value_exists() -> None:
    text = read_main_selenium_text()

    assert "def get_select_value_by_label(" in text
    assert 'self.get_select_value_by_label("贮藏")' in text
    assert "if not storage_value:" in text


def test_kuaishou_selenium_contains_otc_flow_hooks() -> None:
    text = read_main_selenium_text()

    assert "OTC(非处方药)" in text
    assert "常温(室温)保存（指0℃～30℃）" in text
    assert "产品说明书" in text
    assert "药品注册证书" in text
    assert "商品详情图" in text
    assert "def fill_otc_required_attributes(" in text
    assert "def upload_single_image_field(" in text
    assert "def upload_otc_detail_image(" in text

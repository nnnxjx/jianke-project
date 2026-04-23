from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MAIN_SELENIUM_FILE = ROOT / "src" / "kuaishou_sale" / "main_selenium.py"


def read_main_selenium_text() -> str:
    return MAIN_SELENIUM_FILE.read_text(encoding="utf-8")


def test_kuaishou_selenium_has_common_post_action_wait() -> None:
    text = read_main_selenium_text()

    assert "def wait_after_ui_action(" in text
    assert "base.wait_random_time(2, 3)" in text
    assert "self.wait_after_ui_action()" in text


def test_kuaishou_selenium_uses_safe_type_wrapper() -> None:
    text = read_main_selenium_text()

    assert "def safe_type(" in text
    assert "self.safe_type('//input[@id=\"standardName\"]', search_title)" in text
    assert 'self.safe_type(f"{row_xpath}//td[3]//input", str(price))' in text
    assert 'self.safe_type(f"{row_xpath}//td[4]//input", str(merchant_sku))' in text


def test_kuaishou_selenium_skips_storage_when_value_exists() -> None:
    text = read_main_selenium_text()

    assert "def get_select_value_by_label(" in text
    assert 'self.get_select_value_by_label("贮藏")' in text
    assert "if not storage_value:" in text

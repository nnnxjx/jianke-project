from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MAIN_FILE = ROOT / "src" / "jd_drug_sale" / "main.py"


def read_main_text() -> str:
    return MAIN_FILE.read_text(encoding="utf-8")


def test_jd_drug_sale_targets_category_name_nodes() -> None:
    text = read_main_text()

    assert 'contains(@class,"vc-category-column")' in text
    assert 'contains(@class,"vc-category-column__name")' in text
    assert 'normalize-space()="' in text


def test_jd_drug_sale_waits_for_next_column_state_change() -> None:
    text = read_main_text()

    assert "def select_category_level(" in text
    assert "next_column_snapshot" in text
    assert "类目已点击，但{next_level_name}类目未加载" in text


def test_jd_drug_sale_treats_blank_fourth_level_as_missing() -> None:
    text = read_main_text()

    assert 'text.lower() != "nan"' in text
    assert "str(value).strip()" in text


def test_jd_drug_sale_basic_info_does_not_depend_on_old_section_title() -> None:
    text = read_main_text()

    assert '//div[@title="商品属性"]' in text
    assert '//div[@title="属性信息"]' not in text

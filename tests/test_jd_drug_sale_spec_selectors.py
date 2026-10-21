from lxml import html

from src.jd_drug_sale.jd_selectors import (
    medical_sales_attribute_input_xpath,
    standard_product_drawer_xpath,
    standard_product_setting_input_xpath,
)


OLD_SPEC_FORM = """
<div title="健康销售属性">
  <div class="rcd-row"><div><input value="旧规格"></div></div>
</div>
"""

NEW_SPEC_FORM = """
<div title="健康销售属性">
  <div class="shop-multi-dimensional-base-container">
    <div class="jd-input"><input class="jd-input__inner" type="text" readonly="" placeholder="请设置"></div>
  </div>
</div>
"""

OLD_PRODUCT_DRAWER = """
<div class="rcd-overlay" style="z-index: 1">
  <div aria-modal="true" aria-label="选择标品"><table><tbody><tr><td>旧标品</td></tr></tbody></table></div>
</div>
"""

NEW_PRODUCT_DRAWER = """
<div aria-modal="true" aria-label="选择标品" class="attr-list-drawer jd-drawer open">
  <table class="jd-table__body"><tbody><tr class="jd-table__row"><td>新标品</td></tr></tbody></table>
</div>
"""

OLD_SETTING_DIALOG = """
<div aria-modal="true" aria-label="标品设置">
  <table class="rcd-table__body"><tbody><tr><td><input class="rcd-input__inner"></td></tr></tbody></table>
</div>
"""

HIDDEN_SETTING_DIALOG = """
<div style="display: none">
  <div aria-modal="true" aria-label="标品设置">
    <table class="rcd-table__body"><tbody><tr><td><input class="rcd-input__inner"></td></tr></tbody></table>
  </div>
</div>
"""

NEW_SETTING_DIALOG = """
<div aria-modal="true" aria-label="标品设置">
  <table class="jd-table__body"><tbody><tr><td><input class="jd-input__inner"></td></tr></tbody></table>
</div>
"""


def test_medical_sales_attribute_input_xpath_supports_old_and_new_layouts() -> None:
    xpath = medical_sales_attribute_input_xpath(0)

    assert html.fromstring(OLD_SPEC_FORM).xpath(xpath)
    assert html.fromstring(NEW_SPEC_FORM).xpath(xpath)


def test_standard_product_drawer_xpath_supports_old_and_new_layouts() -> None:
    xpath = standard_product_drawer_xpath()

    assert html.fromstring(OLD_PRODUCT_DRAWER).xpath(xpath)
    assert html.fromstring(NEW_PRODUCT_DRAWER).xpath(xpath)


def test_standard_product_setting_input_xpath_supports_old_and_new_layouts() -> None:
    xpath = standard_product_setting_input_xpath()

    assert html.fromstring(OLD_SETTING_DIALOG).xpath(xpath)
    assert html.fromstring(NEW_SETTING_DIALOG).xpath(xpath)
    assert not html.fromstring(HIDDEN_SETTING_DIALOG).xpath(xpath)

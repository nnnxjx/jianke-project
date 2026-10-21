from lxml import html

from src.jd_drug_sale.jd_selectors import (
    merchant_sku_checkbox_input_xpath,
    merchant_sku_checked_marker_xpath,
    merchant_sku_column_item_xpath,
)


OLD_MERCHANT_SKU_POPOVER = """
<div class="rcd-popper" aria-hidden="false">
  <div class="column-item">
    <label class="rcd-checkbox">
      <span class="rcd-checkbox__input is-checked"><input type="checkbox" value="商家SKU"></span>
      <span class="rcd-checkbox__label">商家SKU</span>
    </label>
  </div>
</div>
"""

NEW_MERCHANT_SKU_POPOVER = """
<div class="jd-popper jd-popover header-config-custom" aria-hidden="false">
  <div class="column-item">
    <label class="jd-checkbox">
      <span class="jd-checkbox__input"><input class="jd-checkbox__original" type="checkbox" value="商家SKU"></span>
      <span class="jd-checkbox__label"><div class="coulumn-item-content">商家SKU</div></span>
    </label>
  </div>
</div>
"""


def test_merchant_sku_column_item_xpath_supports_old_and_new_popovers() -> None:
    xpath = merchant_sku_column_item_xpath()

    assert html.fromstring(OLD_MERCHANT_SKU_POPOVER).xpath(xpath)
    assert html.fromstring(NEW_MERCHANT_SKU_POPOVER).xpath(xpath)


def test_merchant_sku_checkbox_input_xpath_supports_old_and_new_prefixes() -> None:
    xpath = merchant_sku_checkbox_input_xpath()

    assert html.fromstring(OLD_MERCHANT_SKU_POPOVER).xpath(xpath)
    assert html.fromstring(NEW_MERCHANT_SKU_POPOVER).xpath(xpath)


def test_merchant_sku_checked_marker_only_matches_checked_state() -> None:
    xpath = merchant_sku_checked_marker_xpath()

    assert html.fromstring(OLD_MERCHANT_SKU_POPOVER).xpath(xpath)
    assert not html.fromstring(NEW_MERCHANT_SKU_POPOVER).xpath(xpath)


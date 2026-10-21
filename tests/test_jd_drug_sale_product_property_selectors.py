from lxml import html

from src.jd_drug_sale.jd_selectors import (
    product_property_content_xpath,
    product_property_dropdown_option_xpath,
    product_property_dropdown_trigger_xpath,
    product_property_dropdown_value_xpath,
)


OLD_PRODUCT_PROPERTY = """
<div title="商品属性">
  <div class="property-row">
    <div><span title="剂型">剂型</span></div>
    <div class="rcd-form-item__content">
      <div class="adv-select"><span class="rcd-select__placeholder is-has-model-value">胶囊剂</span></div>
    </div>
  </div>
  <div class="property-row">
    <div><span title="使用剂量">使用剂量</span></div>
    <div class="rcd-form-item__content"><input class="rcd-input__inner" value=""></div>
  </div>
</div>
"""

NEW_PRODUCT_PROPERTY = """
<div title="商品属性">
  <div class="shop-dynamic-component">
    <div class="is-required-star shop-dynamic-component-title"><span>剂型</span></div>
    <div class="shop-form-item-tips field-104072">
      <div class="field-104072 adv-select">
        <span class="jd-select-v2__placeholder is-has-model-value">胶囊剂</span>
      </div>
    </div>
  </div>
  <div class="shop-dynamic-component">
    <div class="is-required-star shop-dynamic-component-title"><span>使用剂量</span></div>
    <div class="shop-form-item-tips field-104069">
      <div class="jd-input"><input class="jd-input__inner" value=""></div>
    </div>
  </div>
</div>
"""

OLD_DROPDOWN = """
<div class="rcd-popper" aria-hidden="false">
  <div class="rcd-select-dropdown"><ul><li>胶囊剂</li></ul></div>
</div>
"""

NEW_DROPDOWN = """
<div class="jd-popper jd-select-v2__popper" aria-hidden="false">
  <div class="jd-select-dropdown"><div class="jd-select-dropdown__list"><li>胶囊剂</li></div></div>
</div>
"""

NEW_EMPTY_BOOLEAN_PROPERTY = """
<div title="商品属性">
  <div class="shop-dynamic-component">
    <div class="shop-dynamic-component-title"><span>库内是否按批号管理</span></div>
    <div class="shop-form-item-tips" componentcode="selectSingle">
      <div class="field-110229 adv-select">
        <div class="jd-select-v2 adv-select-native">
          <span class="jd-select-v2__placeholder is-transparent">请选择</span>
        </div>
        <div class="jd-popper jd-select-v2__popper" aria-hidden="false">
          <div class="jd-select-dropdown"><div class="jd-select-dropdown__list"><li>是</li></div></div>
        </div>
      </div>
    </div>
  </div>
</div>
"""


def test_product_property_content_xpath_supports_old_and_new_layouts() -> None:
    dropdown_xpath = product_property_content_xpath("剂型")
    input_xpath = product_property_content_xpath("使用剂量")

    assert html.fromstring(OLD_PRODUCT_PROPERTY).xpath(dropdown_xpath)
    assert html.fromstring(NEW_PRODUCT_PROPERTY).xpath(dropdown_xpath)
    assert html.fromstring(OLD_PRODUCT_PROPERTY).xpath(input_xpath + "//input")
    assert html.fromstring(NEW_PRODUCT_PROPERTY).xpath(input_xpath + "//input")


def test_product_property_dropdown_helpers_support_old_and_new_layouts() -> None:
    trigger_xpath = product_property_dropdown_trigger_xpath("剂型")
    value_xpath = product_property_dropdown_value_xpath("剂型")

    assert html.fromstring(OLD_PRODUCT_PROPERTY).xpath(trigger_xpath)
    assert html.fromstring(NEW_PRODUCT_PROPERTY).xpath(trigger_xpath)
    assert html.fromstring(OLD_PRODUCT_PROPERTY).xpath(value_xpath)
    assert html.fromstring(NEW_PRODUCT_PROPERTY).xpath(value_xpath)


def test_product_property_dropdown_option_supports_old_and_new_prefixes() -> None:
    xpath = product_property_dropdown_option_xpath("胶囊剂")

    assert html.fromstring(OLD_DROPDOWN).xpath(xpath)
    assert html.fromstring(NEW_DROPDOWN).xpath(xpath)


def test_new_empty_boolean_property_is_detected_as_unset_and_can_select_yes() -> None:
    dom = html.fromstring(NEW_EMPTY_BOOLEAN_PROPERTY)
    field_name = "库内是否按批号管理"

    assert dom.xpath(product_property_content_xpath(field_name))
    assert dom.xpath(product_property_dropdown_trigger_xpath(field_name))
    assert not dom.xpath(product_property_dropdown_value_xpath(field_name))
    assert dom.xpath(product_property_dropdown_option_xpath("是"))

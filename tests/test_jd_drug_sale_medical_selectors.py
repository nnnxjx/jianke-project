from lxml import html

from src.jd_drug_sale.jd_selectors import (
    medical_select_empty_xpath,
    medical_select_highlighted_option_xpath,
    medical_select_option_xpath,
)


OLD_EMPTY_DROPDOWN = """
<div class="rcd-popper" aria-hidden="false">
  <p class="rcd-select-dropdown__empty">暂无数据</p>
</div>
"""

NEW_EMPTY_DROPDOWN = """
<div class="jd-popper is-light vc-other-select__popper" aria-hidden="false">
  <div class="jd-select-dropdown vc-other-select__popper">
    <div class="jd-scrollbar is-empty" style="display: none">
      <ul class="jd-scrollbar__view jd-select-dropdown__list"></ul>
    </div>
    <div class="vc-select-empty">「啊啊」未查询到药品信息</div>
  </div>
</div>
"""

NEW_RESULT_DROPDOWN = """
<div class="jd-popper is-light vc-other-select__popper" aria-hidden="false">
  <ul class="jd-scrollbar__view jd-select-dropdown__list">
    <li class="jd-select-dropdown__item">
      <div class="tooltip-wrap"><span><font style="color:#3768FA"></font>胃炎宁颗粒</span></div>
    </li>
  </ul>
</div>
"""

OLD_RESULT_DROPDOWN = """
<div class="rcd-popper" aria-hidden="false">
  <ul class="rcd-select-dropdown__list">
    <li>胃炎宁颗粒</li>
  </ul>
</div>
"""

OLD_BRAND_DROPDOWN = """
<div class="rcd-popper" aria-hidden="false">
  <ul class="rcd-select-dropdown__list">
    <li><font style="color:#3768FA">阿莫西林</font></li>
  </ul>
</div>
"""

NEW_BRAND_DROPDOWN = """
<div class="jd-popper" aria-hidden="false">
  <ul class="jd-select-dropdown__list">
    <li><font style="color: #3768FA">阿莫西林</font></li>
  </ul>
</div>
"""


def test_medical_select_empty_xpath_supports_old_and_new_layouts() -> None:
    xpath = medical_select_empty_xpath()

    assert html.fromstring(OLD_EMPTY_DROPDOWN).xpath(xpath)
    assert html.fromstring(NEW_EMPTY_DROPDOWN).xpath(xpath)


def test_medical_select_option_xpath_supports_new_nested_item_layout() -> None:
    xpath = medical_select_option_xpath("胃炎宁颗粒")

    assert html.fromstring(OLD_RESULT_DROPDOWN).xpath(xpath)
    assert html.fromstring(NEW_RESULT_DROPDOWN).xpath(xpath)


def test_medical_select_highlighted_option_supports_old_and_new_layouts() -> None:
    xpath = medical_select_highlighted_option_xpath("阿莫西林")

    assert html.fromstring(OLD_BRAND_DROPDOWN).xpath(xpath)
    assert html.fromstring(NEW_BRAND_DROPDOWN).xpath(xpath)

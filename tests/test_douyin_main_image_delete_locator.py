"""Locator regressions derived from the 3039 main-image HTML captured on 2026-11-11."""
from unittest.mock import Mock

from lxml import html
import pytest

from src.douyin_sale.main import DyShelvesSelenium


def main_delete_xpath():
    bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
    bot._delete_existing_images = Mock(return_value=True)
    assert bot._delete_existing_main_images()
    return bot._delete_existing_images.call_args.args[2]


@pytest.mark.parametrize("suffix", ["hi9wZ", "changed"])
def test_current_plain_div_actions_need_no_relation_attribute_or_button_role(suffix):
    # Same ancestor attributes, action nesting and four-card layout as the saved DOM.
    card = f'''<div role="button" aria-roledescription="sortable">
      <div class="styles-module_imgWrapper__bsD36 material-button">
        <picture><img></picture>
        <div class="styles-module_controls__kkw27 styles-module_hoverWrapper__otzWg">
          <div class="styles-module_hoverBottomWrapper__YPnf1">
            <div class="styles-module_actionAfter__{suffix}"><div>编辑</div></div>
            <div class="styles-module_actionAfter__{suffix}" data-test="delete"><div>删除</div></div>
          </div>
        </div>
      </div>
    </div>'''
    page = html.fromstring('<div attr-field-id="主图">' + card * 4 + '</div>')
    assert not page.xpath('//*[@data-b-relation-ship]')
    selected = page.xpath(main_delete_xpath())
    assert len(selected) == 4
    assert all(node.get('data-test') == 'delete' for node in selected)


def test_locator_excludes_edit_actions_and_other_image_regions():
    page = html.fromstring('''<main>
      <div attr-field-id="主图">
        <div class="styles-module_actionAfter__hi9wZ">编辑</div>
        <div class="styles-module_actionAfter__hi9wZ">批量删除</div>
        <div class="styles-module_actionAfter__hi9wZ" id="target"><div> 删除 </div></div>
      </div>
      <div attr-field-id="商品详情"><div class="styles-module_actionAfter__hi9wZ">删除</div></div>
      <div class="styles-module_actionAfter__hi9wZ">删除</div>
    </main>''')
    assert [node.get('id') for node in page.xpath(main_delete_xpath())] == ['target']


@pytest.mark.parametrize("markup", [
    '<div data-b-relation-ship="主图"><div class="upload_actionAfter">删除</div></div>',
    '<div attr-field-id="主图"><button aria-label="删除"></button></div>',
    '<div attr-field-id="主图"><div role="button" title="删除"></div></div>',
])
def test_existing_delete_structures_remain_supported(markup):
    assert len(html.fromstring(markup).xpath(main_delete_xpath())) == 1

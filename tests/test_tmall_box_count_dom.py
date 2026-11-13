"""Execute the actual box-count reader against legacy and dropdown DOM fixtures."""

import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from src.tmall_sale.main import READ_BOX_COUNT_SCRIPT


def read_state(html):
    root = Path(__file__).resolve().parents[1]
    node = shutil.which('node')
    if not node:
        bundled = Path(os.environ.get('USERPROFILE', '')) / '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
        node = str(bundled) if bundled.is_file() else None
    jsdom = root / 'apps/web/node_modules/jsdom'
    if not node or not jsdom.is_dir():
        pytest.skip('DOM fixture requires Node and the Web jsdom dependency')
    script = r'''
const fs = require('fs');
const {html, reader, jsdom} = JSON.parse(fs.readFileSync(0, 'utf8'));
const {JSDOM} = require(jsdom);
const window = new JSDOM(html, {runScripts: 'outside-only'}).window;
window.HTMLElement.prototype.getClientRects = function() {
  return this.closest('[hidden]') ? [] : [{}];
};
console.log(JSON.stringify(window.eval('(function(){' + reader + '})()')));
'''
    result = subprocess.run([node, '-e', script], input=json.dumps({
        'html': html, 'reader': READ_BOX_COUNT_SCRIPT, 'jsdom': str(jsdom),
    }), text=True, encoding='utf-8', capture_output=True, check=True, timeout=15)
    return json.loads(result.stdout)


def dropdown(value='1盒', *, placeholder='', search='', expanded=False, hidden=False, wrapped=False):
    selected = f'<em title="{value}">{value}</em>' if value else ''
    box = f'''<span class="next-select-single" aria-expanded="{str(expanded).lower()}">
      <span class="next-select-values">{selected}<span class="next-select-trigger-search">
        <input role="combobox" placeholder="{placeholder}" value="{search}">
      </span></span></span>'''
    if wrapped:
        box = f'<div class="sell-measurement-sale-props-item">{box}</div>'
    return f'''<li class="sell-component-common-sale-props-option-item" {'hidden' if hidden else ''}>
      <span class="next-select-single first-item"><span class="next-select-values"><em title="15g">15g</em></span></span>
      {box}</li>'''


@pytest.mark.parametrize('value', ['1盒', '', '2盒'])
def test_legacy_measurement_reads_only_its_input(value):
    html = f'<div id="struct-saleProp"><div class="sell-measurement-sale-props-item"><input placeholder="盒数(必选)" value="{value}"></div></div>'
    assert read_state(html) == {'values': [value], 'expanded': False}


@pytest.mark.parametrize('placeholder', ['', '盒数(必选)'])
@pytest.mark.parametrize('wrapped', [False, True])
def test_dropdown_reads_selected_em_while_search_input_is_empty(placeholder, wrapped):
    html = f'<div id="struct-saleProp">{dropdown(placeholder=placeholder, wrapped=wrapped)}</div>'
    assert read_state(html) == {'values': ['1盒'], 'expanded': False}


def test_search_text_and_checked_popup_option_are_not_a_saved_selection():
    html = f'''<div id="struct-saleProp">{dropdown(value='', search='1盒')}</div>
      <div class="sell-o-select-options"><div class="options-item selected" title="1盒">1盒</div></div>'''
    assert read_state(html) == {'values': [''], 'expanded': False}


def test_dropdown_reports_open_menu_even_if_value_is_selected():
    assert read_state(f'<div id="struct-saleProp">{dropdown(expanded=True)}</div>') == {
        'values': ['1盒'], 'expanded': True,
    }


def test_hidden_duplicate_does_not_supply_or_override_the_visible_value():
    html = f'<div id="struct-saleProp">{dropdown(hidden=True)}{dropdown(value="2盒")}</div>'
    assert read_state(html) == {'values': ['2盒'], 'expanded': False}


def test_multiple_visible_box_values_remain_distinct_for_conflict_detection():
    html = f'<div id="struct-saleProp">{dropdown()}{dropdown(value="2盒")}</div>'
    assert read_state(html) == {'values': ['1盒', '2盒'], 'expanded': False}


def test_product_name_sku_and_unrelated_options_do_not_count_as_box_value():
    html = '''<div id="struct-saleProp"><li class="sell-component-common-sale-props-option-item">
      <span class="next-select-single first-item"><span class="next-select-values"><em title="1盒">1盒</em></span></span>
      </li></div><tr class="sku-table-row"><td>15g × 1盒</td></tr>
      <div class="sell-o-select-options"><div title="1盒">1盒</div></div>'''
    assert read_state(html) == {'values': [], 'expanded': False}

import json
import os
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest
from selenium.common.exceptions import TimeoutException, WebDriverException

from src.tmall_sale import main as module
from src.tmall_sale import product_identity as identity


SOURCE = {'commonTitle': '乳核内消胶囊', 'manufacturer': '黑龙江省济仁药业有限公司', 'approvalNumber': '国药准字Z20090509'}
MATCH = {key: [value] for key, value in SOURCE.items()}
WRONG = {'commonTitle': ['右旋酮洛芬肠溶片'], 'manufacturer': ['湖北安联药业有限公司'], 'approvalNumber': ['国药准字H20030967']}


class PollingWait:
    def __init__(self, browser, _timeout, **_kwargs):
        self.browser = browser

    def until(self, condition):
        for _ in range(3):
            value = condition(self.browser)
            if value:
                return value
        raise TimeoutException()


def subject(monkeypatch, responses):
    flow = module.TmallShelve.__new__(module.TmallShelve)
    flow.error_message = ''
    flow.messages = []
    flow.trace = flow.messages.append
    queue = list(responses)

    def execute(script):
        if script != identity.READ_IDENTITY_SCRIPT:
            return None
        result = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(result, Exception):
            raise result
        return result

    flow.browser = SimpleNamespace(execute_script=execute)
    monkeypatch.setattr(module, 'WebDriverWait', PollingWait)
    return flow


def test_exactly_the_three_requested_fields_are_used():
    assert [key for key, _label in identity.IDENTITY_FIELDS] == ['commonTitle', 'manufacturer', 'approvalNumber']
    assert identity.compare_identity(SOURCE, SOURCE) == ''


@pytest.mark.parametrize('extra', [{}, {'packing': ''}, {'packing': '完全不同的规格', 'unit': '其他单位'}])
def test_specifications_are_not_required_or_compared(extra):
    assert identity.compare_identity({**SOURCE, 'packing': '10粒'}, {**SOURCE, **extra}) == ''


def test_three_fields_allow_only_format_normalization():
    actual = {**SOURCE, 'commonTitle': ' 乳核 内消胶囊 ',
              'manufacturer': ' 黑龙江省 济仁药业有限公司 ', 'approvalNumber': ' 国药准字Ｚ２００９０５０９ '}
    assert identity.compare_identity(SOURCE, actual) == ''


@pytest.mark.parametrize('key,value,label', [
    ('commonTitle', '右旋酮洛芬肠溶片', '药品通用名'),
    ('commonTitle', '乳核内消胶囊正品旗舰店', '药品通用名'),
    ('manufacturer', '湖北安联药业有限公司', '生产企业'),
    ('approvalNumber', '国药准字H20030967', '批准文号'),
])
def test_each_field_conflict_is_reported(key, value, label):
    assert label + '不一致' in identity.compare_identity(SOURCE, {**SOURCE, key: value})


@pytest.mark.parametrize('current,annotated', [
    ('津药达仁堂集团股份有限公司乐仁堂制药厂', '津药达仁堂集团股份有限公司乐仁堂制药厂(原天津中新药业集团股份有限公司乐仁堂制药厂)'),
    ('山西旺龙药业集团有限公司', '山西旺龙药业集团有限公司（原山西旺龙神农药业有限公司）'),
    ('当前厂家(集团)有限公司', ' 当前厂家（集团）有限公司 （ 原 旧厂家有限公司 ） '),
])
def test_only_trailing_old_name_annotation_is_removed(current, annotated):
    assert identity.normalize_manufacturer(annotated) == identity.clean(current)
    assert identity.compare_identity({**SOURCE, 'manufacturer': annotated}, {**SOURCE, 'manufacturer': current}) == ''
    assert identity.compare_identity({**SOURCE, 'manufacturer': current}, {**SOURCE, 'manufacturer': annotated}) == ''


@pytest.mark.parametrize('manufacturer', [
    '当前厂家(集团)', '当前厂家(受托生产)', '当前厂家(曾用名旧厂家)',
    '当前厂家(原旧厂家)分厂', '当前厂家(原)', '当前厂家(原旧厂家(分厂))',
])
def test_other_brackets_or_nonterminal_annotations_are_preserved(manufacturer):
    assert identity.normalize_manufacturer(manufacturer) == identity.clean(manufacturer)
    assert '生产企业不一致' in identity.compare_identity(
        {**SOURCE, 'manufacturer': '当前厂家'}, {**SOURCE, 'manufacturer': manufacturer},
    )


def test_old_name_is_not_an_alias_for_the_current_manufacturer():
    assert '生产企业不一致' in identity.compare_identity(
        {**SOURCE, 'manufacturer': '当前厂家(原旧厂家)'}, {**SOURCE, 'manufacturer': '旧厂家'},
    )


@pytest.mark.parametrize('key', ['commonTitle', 'approvalNumber'])
def test_annotation_removal_applies_only_to_manufacturer(key):
    assert identity.compare_identity(SOURCE, {**SOURCE, key: SOURCE[key] + '(原旧名)'})


def test_annotation_without_a_current_company_is_missing():
    product = {**SOURCE, 'manufacturer': '(原旧厂家)'}
    assert '健客生产企业缺失' in identity.compare_identity(product, product)


def test_distinct_company_names_are_not_automatically_merged():
    assert '生产企业不一致' in identity.compare_identity(
        {**SOURCE, 'manufacturer': '仲景宛西制药股份有限公司'},
        {**SOURCE, 'manufacturer': '河南省宛西制药股份有限公司'},
    )


def test_trailing_manufacturer_annotation_passes_in_the_flow(monkeypatch):
    flow = subject(monkeypatch, [MATCH])
    assert flow.verify_product_identity({'product': {**SOURCE, 'manufacturer': SOURCE['manufacturer'] + '(原旧厂家)'}}) is True


def test_316604_incident_reports_name_manufacturer_and_approval_not_specs():
    reason = identity.compare_identity(SOURCE, {key: values[0] for key, values in WRONG.items()})
    for text in ('药品通用名不一致', '生产企业不一致', '批准文号不一致', 'Z20090509', 'H20030967'):
        assert text in reason
    assert '规格' not in reason


@pytest.mark.parametrize('placeholder', ['nan', '暂无', '请选择', '--'])
def test_matching_placeholders_never_count_as_identity(placeholder):
    product = {key: placeholder for key in SOURCE}
    assert '缺失' in identity.compare_identity(product, product)


@pytest.mark.parametrize('data', [None, {}, {'product': None}, {'product': []}])
def test_unavailable_source_stops_without_reading_page(monkeypatch, data):
    flow = subject(monkeypatch, [AssertionError('must not read page')])
    assert flow.verify_product_identity(data) is False
    assert '健客商品资料不可用' in flow.error_message


@pytest.mark.parametrize('key', list(SOURCE))
def test_missing_source_field_stops_without_waiting(monkeypatch, key):
    flow = subject(monkeypatch, [AssertionError('must not read page')])
    assert flow.verify_product_identity({'product': {**SOURCE, key: ' '}}) is False
    assert '健客' in flow.error_message and '缺失' in flow.error_message


def test_permit_holder_is_not_used_instead_of_manufacturer():
    source = {**SOURCE, 'manufacturer': '', 'permitHolder': SOURCE['manufacturer']}
    assert '健客生产企业缺失' in identity.compare_identity(source, SOURCE)


def test_delayed_page_fields_are_read_again(monkeypatch):
    flow = subject(monkeypatch, [{}, MATCH])
    assert flow.verify_product_identity({'product': SOURCE}) is True
    assert '生产企业=' + SOURCE['manufacturer'] in flow.messages[-1]


@pytest.mark.parametrize('fields', [None, {}, {'approvalNumber': ['国药准字Z20090509']},
    {**MATCH, 'commonTitle': []}, {**MATCH, 'manufacturer': []},
    {**MATCH, 'manufacturer': ['厂家甲', '厂家乙']}, WebDriverException('cannot read')])
def test_missing_ambiguous_or_unreadable_page_stops(monkeypatch, fields):
    flow = subject(monkeypatch, [fields])
    assert flow.verify_product_identity({'product': SOURCE}) is False
    assert '页面身份字段读取失败' in flow.error_message


def test_timeout_log_identifies_missing_manufacturer(monkeypatch):
    flow = subject(monkeypatch, [{**MATCH, 'manufacturer': []}])
    assert flow.verify_product_identity({'product': SOURCE}) is False
    assert '药品通用名=乳核内消胶囊' in flow.error_message
    assert '批准文号=国药准字Z20090509' in flow.error_message
    assert '生产企业=<未读取或存在歧义>' in flow.error_message


@pytest.mark.parametrize('fields,success', [
    (MATCH, True), (WRONG, False), ({}, False),
    ({**MATCH, 'commonTitle': ['其他药品']}, False),
    ({**MATCH, 'manufacturer': ['其他厂家']}, False),
])
def test_guard_runs_before_all_upload_and_publish_steps(monkeypatch, fields, success):
    flow = subject(monkeypatch, [fields])
    events = []
    flow.search = lambda _row: events.append('search') or True
    monkeypatch.setattr(module, 'getProduct', lambda _code: events.append('getProduct') or {'product': SOURCE})
    monkeypatch.setattr(module.time, 'sleep', lambda _seconds: None)
    class FlowWait(PollingWait):
        def until(self, condition):
            return super().until(condition) if condition.__name__ == 'read_identity' else object()
    monkeypatch.setattr(module, 'WebDriverWait', FlowWait)
    for name in ('basic_info', 'sale_info', 'transfer_info', 'image_info', 'submit'):
        setattr(flow, name, lambda *_args, name=name: events.append(name) or True)
    assert flow.single_handle({'商品编码': '316604', '类型': '处方药'}) is success
    assert events == ['search', 'getProduct'] + (
        ['basic_info', 'sale_info', 'transfer_info', 'image_info', 'submit'] if success else []
    )


def read_dom(html):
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
        'html': html, 'reader': identity.READ_IDENTITY_SCRIPT, 'jsdom': str(jsdom),
    }), text=True, encoding='utf-8', capture_output=True, check=True, timeout=15)
    return json.loads(result.stdout)


@pytest.mark.parametrize('extra,expected', [
    ('', MATCH),
    ('<div hidden><label>生产企业</label><input value="wrong"></div>', MATCH),
    ('<div><label>生产企业</label><input value="other"></div>', {**MATCH, 'manufacturer': [SOURCE['manufacturer'], 'other']}),
])
def test_dom_reader_finds_readonly_fields_and_ignores_specifications(extra, expected):
    fields = ''.join(f'<section><div><span>*{label}</span></div><div><input disabled value="{SOURCE[key]}"></div></section>'
                     for key, label in identity.IDENTITY_FIELDS)
    html = f'''<div><label>生产企业</label><input value="outside"></div><div id="base-card">{fields}
       <section><label>药品规格</label><input value="任意规格"></section>{extra}</div>'''
    assert read_dom(html) == expected


@pytest.mark.parametrize('split', [False, True])
def test_otc_text_card_includes_manufacturer_and_ignores_both_specs(split):
    values = [('药品通用名', '解毒痤疮丸'), ('生产企业', '江西汇仁药业股份有限公司'), ('批准文号', '国药准字Z20040038')]
    fields = ''.join(f'<div><span>{label}： </span><span>{value}</span></div>' if split else f'<div>{label}: {value}</div>'
                     for label, value in values)
    html = f'''<main><nav><span>产品信息</span><span>基础信息</span></nav>
      <section><h3>产品信息</h3><div>{fields}<div>规格: 6g*15袋/盒</div><div>药品包装规格: 6g*15袋</div>
        <div hidden>生产企业: hidden</div></div></section>
      <div id="base-card"><div><label>生产企业</label><input value="wrong-basic"></div></div>
      <aside>生产企业: wrong-outside</aside></main>'''
    assert read_dom(html) == {
        'commonTitle': ['解毒痤疮丸'], 'manufacturer': ['江西汇仁药业股份有限公司'], 'approvalNumber': ['国药准字Z20040038'],
    }


def test_unrelated_text_without_product_card_heading_is_ignored():
    html = '<aside>药品通用名: wrong<br>生产企业: wrong<br>批准文号: wrong</aside>'
    assert read_dom(html) == {key: [] for key in SOURCE}


def test_permit_holder_label_is_not_read_as_manufacturer():
    html = '''<section><h3>产品信息</h3><div>药品通用名: 解毒痤疮丸</div><div>批准文号: 国药准字Z20040038</div>
       <div>上市许可持有人: 江西汇仁药业股份有限公司</div></section>'''
    assert read_dom(html)['manufacturer'] == []

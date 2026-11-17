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
MATCH = {key: [SOURCE[key]] for key, _label in identity.IDENTITY_FIELDS}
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


def test_fields_allow_format_normalization():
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


def test_common_title_does_not_strip_old_name_annotations():
    assert identity.compare_identity(SOURCE, {**SOURCE, 'commonTitle': SOURCE['commonTitle'] + '(原旧名)'})


@pytest.mark.parametrize('left,right', [
    ('国药准字HJ20171302(原国药准字J20180056)', '国药准字HJ20171302'),
    (' 国药准字ＨＪ２０１７１３０２ （ 原 国药准字Ｊ２０１８００５６ ） ', ' 国药准字 hj20171302 '),
    ('国药准字HJ20171302(原国药准字J20180056)', '国药准字HJ20171302(原国药准字J20100001)'),
    ('国药准字HJ20171302(备注)(原国药准字J20180056)', '国药准字HJ20171302'),
    ('国药准字HJ20171302(其他说明)', '国药准字HJ20171302'),
])
def test_approval_accepts_only_same_current_number_ignoring_parentheses(left, right):
    assert identity.approval_numbers_match(left, right)
    assert identity.approval_numbers_match(right, left)
    assert identity.compare_identity({**SOURCE, 'approvalNumber': left}, {**SOURCE, 'approvalNumber': right}) == ''


@pytest.mark.parametrize('left,right', [
    ('国药准字HJ20171302(原国药准字J20180056)', '国药准字J20180056'),
    ('国药准字HJ20171302', '国药准字J20180056'),
    ('国药准字HJ20171302', '国药准字J20171302'),
    ('国药准字HJ20171302(原国药准字J20180056)', '国药准字J20180057'),
    ('国药准字HJ20171302(原国药准字J20180056)', '国药准字HJ20999999(原国药准字J20180056)'),
    ('国药准字HJ20171302(原国药准字J20180056)', 'J20180056'),
    ('国药准字HJ20171302(原国药准字J20180056)', '国药准字J2018005'),
    ('国药准字HJ20171302(原国药准字J20180056)', '国药准字J201800560'),
    ('国药准字HJ20171302(原国药准字J20180056)其他说明', '国药准字J20180056'),
    ('国药准字HJ20171302(参考国药准字J20180056)', '国药准字J20180056'),
    ('国药准字HJ20171302(原国药准字J20180056)(原国药准字J20100001)', '国药准字J20180056'),
    ('国药准字HJ20171302(原国药准字J20180056(旧))', '国药准字J20180056'),
    ('(原国药准字J20180056)', '国药准字J20180056'),
    ('(原国药准字J20180056)', '(原国药准字J20180056)'),
    ('', ''), (None, '国药准字J20180056'),
])
def test_approval_rejects_old_number_partial_or_malformed_matches(left, right):
    assert not identity.approval_numbers_match(left, right)
    assert not identity.approval_numbers_match(right, left)


def test_flow_matches_only_current_approval_and_still_checks_common_title(monkeypatch):
    source = {**SOURCE, 'approvalNumber': '国药准字HJ20171302(原国药准字J20180056)'}
    page = {**MATCH, 'approvalNumber': ['国药准字HJ20171302']}
    flow = subject(monkeypatch, [page])
    assert flow.verify_product_identity({'product': source}) is True
    flow = subject(monkeypatch, [{**page, 'approvalNumber': ['国药准字J20180056']}])
    assert flow.verify_product_identity({'product': source}) is False
    assert '批准文号不一致' in flow.error_message
    flow = subject(monkeypatch, [{**page, 'commonTitle': ['其他药品']}])
    assert flow.verify_product_identity({'product': source}) is False
    assert '药品通用名不一致' in flow.error_message
    assert '批准文号不一致' not in flow.error_message


@pytest.mark.parametrize('expected,actual', [
    ('北京诺华制药有限公司(中美天津史克制药有限公司委托)', '北京诺华制药有限公司'),
    ('北京诺华制药有限公司委托', '北京诺华制药有限公司'),
    (' 北京 诺华\t制药有限公司 ', '北京诺华制药有限公司委托'),
    ('Beijing Novartis Co.,Ltd 委托', ' beijing\tnovartis CO.,LTD '),
    ('北京诺华制药有限公司', '北京诺华制药有限公司'),
])
def test_manufacturer_accepts_bidirectional_containment_after_normalization(expected, actual):
    assert identity.manufacturers_match(expected, actual)
    assert identity.manufacturers_match(actual, expected)
    assert identity.compare_identity({**SOURCE, 'manufacturer': expected}, {**SOURCE, 'manufacturer': actual}) == ''


@pytest.mark.parametrize('expected,actual', [
    ('北京诺华制药有限公司', '中美天津史克制药有限公司'),
    ('北京诺华制药有限公司', '北京诺华医药有限公司'),
    ('', '北京诺华制药有限公司'), (' ', '北京诺华制药有限公司'),
    (None, '北京诺华制药有限公司'), ('nan', '北京诺华制药有限公司'),
    ('请选择', '北京诺华制药有限公司'), ('', ''),
    (['厂家甲', '厂家乙'], '北京诺华制药有限公司'),
])
def test_manufacturer_rejects_empty_or_non_containing_names(expected, actual):
    assert not identity.manufacturers_match(expected, actual)
    assert not identity.manufacturers_match(actual, expected)
    assert '生产企业' in identity.compare_identity({**SOURCE, 'manufacturer': expected}, {**SOURCE, 'manufacturer': actual})


def test_manufacturer_flow_retains_raw_names_and_clears_previous_success_details(monkeypatch):
    expected = ' 北京 诺华制药有限公司(中美天津史克制药有限公司委托) '
    actual = '北京诺华制药有限公司'
    flow = subject(monkeypatch, [{**MATCH, 'manufacturer': [actual]}])
    assert flow.verify_product_identity({'product': {**SOURCE, 'manufacturer': expected}}) is True
    assert flow.identity_result_detail == f'生产企业：预期={expected}，页面={actual}'
    assert flow.verify_product_identity({'product': {**SOURCE, 'manufacturer': '其他厂家'}}) is False
    assert flow.identity_result_detail == ''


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


@pytest.mark.parametrize('key', [key for key, _label in identity.IDENTITY_FIELDS])
def test_missing_source_field_stops_without_waiting(monkeypatch, key):
    flow = subject(monkeypatch, [AssertionError('must not read page')])
    assert flow.verify_product_identity({'product': {**SOURCE, key: ' '}}) is False
    assert '健客' in flow.error_message and '缺失' in flow.error_message


def test_permit_holder_is_not_a_substitute_for_missing_manufacturer():
    source = {**SOURCE, 'manufacturer': '', 'permitHolder': SOURCE['manufacturer']}
    assert '健客生产企业缺失' in identity.compare_identity(source, SOURCE)


def test_delayed_page_fields_are_read_again(monkeypatch):
    flow = subject(monkeypatch, [{}, MATCH])
    assert flow.verify_product_identity({'product': SOURCE}) is True
    assert '批准文号=' + SOURCE['approvalNumber'] in flow.messages[-1]
    assert '生产企业=' + SOURCE['manufacturer'] in flow.messages[-1]


@pytest.mark.parametrize('fields', [None, {}, {'approvalNumber': ['国药准字Z20090509']},
    {**MATCH, 'commonTitle': []}, {**MATCH, 'approvalNumber': []},
    {**MATCH, 'manufacturer': []}, {**MATCH, 'manufacturer': ['厂家甲', '厂家乙']},
    {**MATCH, 'approvalNumber': ['批准文号甲', '批准文号乙']}, WebDriverException('cannot read')])
def test_missing_ambiguous_or_unreadable_page_stops(monkeypatch, fields):
    flow = subject(monkeypatch, [fields])
    assert flow.verify_product_identity({'product': SOURCE}) is False
    assert '页面身份字段读取失败' in flow.error_message


def test_timeout_log_identifies_missing_approval(monkeypatch):
    flow = subject(monkeypatch, [{**MATCH, 'approvalNumber': []}])
    assert flow.verify_product_identity({'product': SOURCE}) is False
    assert '药品通用名=乳核内消胶囊' in flow.error_message
    assert '批准文号=<未读取或存在歧义>' in flow.error_message
    assert '生产企业=' + SOURCE['manufacturer'] in flow.error_message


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


@pytest.mark.parametrize('field,value', [('commonTitle', '其他药品'), ('approvalNumber', '国药准字H20030967')])
def test_manufacturer_containment_does_not_bypass_other_identity_checks(monkeypatch, field, value):
    source = {**SOURCE, 'manufacturer': '北京诺华制药有限公司委托'}
    page = {**MATCH, 'manufacturer': ['北京诺华制药有限公司'], field: [value]}
    flow = subject(monkeypatch, [page])
    assert flow.verify_product_identity({'product': source}) is False
    assert flow.identity_result_detail == ''


def test_batch_writes_raw_manufacturers_only_after_full_success_without_cross_row_leaks(monkeypatch):
    expected = ' 北京 诺华制药有限公司(中美天津史克制药有限公司委托) '
    actual = '北京诺华制药有限公司'
    manufacturers = {
        '1': (expected, actual),
        '2': ('厂家乙', '厂家丙'),
        '3': ('Beijing Novartis 委托', ' beijing novartis '),
        '5': ('下一厂委托', '下一厂'),
    }
    pages = [{**MATCH, 'manufacturer': [manufacturers[key][1]]} for key in ('1', '2', '3', '5')]
    flow = subject(monkeypatch, pages)
    flow.browser.get = lambda _url: None
    flow.excel = 'unused-test.xlsx'
    table = module.pd.DataFrame([
        {'商品编码': str(index), '商品名称': f'商品{index}', '类型': '处方药', '结果': None}
        for index in range(1, 7)
    ])
    prior_result = '上传成功（生产企业：预期=已处理厂，页面=已处理厂）'
    table.at[5, '结果'] = prior_result
    monkeypatch.setattr(module.base, 'readFiles', lambda _path: table)
    writes = []
    monkeypatch.setattr(module.pd.DataFrame, 'to_excel', lambda frame, *_args, **_kwargs: writes.append(frame.copy(deep=True)))
    monkeypatch.setattr(module, 'get_shared_client', lambda: None)
    monkeypatch.setattr(module, 'make_preflight', lambda *_args, **_kwargs: SimpleNamespace(
        shop_name='测试店铺', check=lambda _code: SimpleNamespace(allowed=True),
    ))
    monkeypatch.setattr(module, 'check_one_product', lambda *_args, **_kwargs: (True, ''))
    monkeypatch.setattr(module.time, 'sleep', lambda _seconds: None)
    class FlowWait(PollingWait):
        def until(self, condition):
            return super().until(condition) if condition.__name__ == 'read_identity' else object()
    monkeypatch.setattr(module, 'WebDriverWait', FlowWait)
    active = []
    def search(row):
        assert flow.identity_result_detail == ''
        if row['商品编码'] == '4':
            flow.error_message = '搜索失败测试'
            return False
        return True
    flow.search = search
    def get_product(code):
        active.append(code)
        return {'product': {**SOURCE, 'manufacturer': manufacturers[code][0]}}
    monkeypatch.setattr(module, 'getProduct', get_product)
    for name in ('basic_info', 'sale_info', 'transfer_info', 'image_info'):
        setattr(flow, name, lambda *_args: True)
    submitted = []
    def submit():
        submitted.append(active[-1])
        if active[-1] == '3':
            flow.error_message = '提交失败测试'
            return False
        return True
    flow.submit = submit

    flow.start()

    assert table.at[0, '结果'] == f'上传成功（生产企业：预期={expected}，页面={actual}）'
    assert '上传失败,商品身份核验失败：生产企业不一致' in table.at[1, '结果']
    assert table.at[2, '结果'] == '上传失败,提交失败测试'
    assert table.at[3, '结果'] == '上传失败,搜索失败测试'
    assert table.at[4, '结果'] == '上传成功（生产企业：预期=下一厂委托，页面=下一厂）'
    assert table.at[5, '结果'] == prior_result
    assert submitted == ['1', '3', '5']
    assert len(writes) == 5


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
def test_otc_text_card_reads_manufacturer_and_ignores_both_specs(split):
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
    assert read_dom(html) == {key: [] for key, _label in identity.IDENTITY_FIELDS}


def test_otc_identity_requires_manufacturer_and_does_not_read_permit_holder():
    html = '''<section><h3>产品信息</h3><div>药品通用名: 解毒痤疮丸</div><div>批准文号: 国药准字Z20040038</div>
       <div>上市许可持有人: 江西汇仁药业股份有限公司</div></section>'''
    assert read_dom(html) == {'commonTitle': ['解毒痤疮丸'], 'manufacturer': [], 'approvalNumber': ['国药准字Z20040038']}

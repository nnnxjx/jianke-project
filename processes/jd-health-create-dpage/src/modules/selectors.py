# -*- coding: utf-8 -*-
"""健康极致发品（rpa_sdk + DrissionPage 版）：URL 与浏览器端 JS 片段。

流程（与 src/jd_health_create 一致）：
  药品标品库按 品牌/通用名/批准文号/规格 查询 → 行内「建品」→ 建品页填价与库存 →
  提交建品 → 回商品列表切「已下架」→ 第一行「修改商品」→ 编辑页填
  搜索关键词/货号/销售属性规格/SKU 详情/发货时效/运费模板 → 保存。

定位思路沿用 processes/jd-non-drug-sale（已验证稳定）：
  1) 浏览器端 JS 只负责「找目标 + 打 data-rpa-* 标记」，结果直接 return，
     DrissionPage 的 run_js 能拿到返回值，不再绕 body[data-rpa] 回传；
  2) Python 侧用 page.ele('css:[data-rpa-...]') 取句柄后做真实点击/输入——
     JD 自研组件不认 JS 合成事件，必须走 CDP 真实事件；
  3) 输入后回读 value，受控组件吞输入时用原生 setter 兜底。

JS 参数一律用 __PLACEHOLDER__ 字符串替换注入，不用 arguments——
IIFE 里的 arguments 是它自己的空对象，传进去全变 undefined。
"""
from __future__ import annotations

HOME_URL = "https://shop.jd.com/jdm/home/"
STD_LIB_URL = "https://medicine.jd.com/hfcs/efficientProduct/index?activeTab=medicineStocks"
PRODUCT_LIST_URL = "https://wares-jdm.jd.com/ware/wareList?activeTab=OnsaleWare&businessModel=0"
# 商品详情接口：取 productTag（空格分隔的搜索关键词），与禁售校验同源
PRODUCT_TAG_API_URL = "http://service-gateway.internal.jianke.com/products/"
# 商品主数据接口：取处方属性、图片、批准文号；响应可能包一层 mainData
PRODUCT_DATA_API_URL = "http://app-gateway-v3.internal.jianke.com/details/api/app/mainData/"
# 店铺名（登录态确认）：京麦后台右上角
SHOP_NAME_LOC = "css:.shop-menu-accountV1__right-account-top-name"

# 统一标记名：JS 打标记、Python 取句柄
MARKS = ("field", "btn", "row", "spec", "opt", "cb", "dd", "tab", "query",
         "build", "edit", "expand", "cell")
# 每次定位前清掉的是「一次性标记」；
# dd（下拉触发器）和 dialog（弹框）是上下文标记，必须跨次保留——
# 否则 DROPDOWN_OPEN_JS 找不到触发器、findDialog 每轮都要重新猜弹框。
CLEAR_MARKS = ("field", "btn", "row", "spec", "opt", "cb", "tab", "query",
               "build", "edit", "expand", "cell", "doc")

# ---------------------------------------------------------------- 公共前奏
_PRELUDE = r"""
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\s+/g, '');
const text = n => (n.textContent || '').replace(/\s+/g, ' ').trim();
const cls = n => (n.className || '').toString();
// 未被遮挡：中心点命中自身/子孙（弹框背后同文案的框也会被 is_displayed 判为可见）
const topmost = n => {
  const r = n.getBoundingClientRect();
  const x = Math.max(0, Math.min(r.x + r.width / 2, (window.innerWidth || 1) - 1));
  const y = Math.max(0, Math.min(r.y + r.height / 2, (window.innerHeight || 1) - 1));
  const t = document.elementFromPoint(x, y);
  if (!t) return true;
  return !!(n.contains(t) || t.contains(n));
};
"""


def _iife(body: str) -> str:
    """拼成可直接交给 page.run_js 的脚本：公共函数 + 定位体（体里自己 return）。

    绝不能把定位体包成 IIFE：DrissionPage 的 run_js 会把整段脚本塞进
    `()=>{...}` 再执行，IIFE 调用只是这个函数体里的一条表达式语句，
    外层箭头函数没有 return，Python 侧拿到的就只有 None
    （实测全部定位都返回 {"state": "raw", "raw": "None"}）。
    所以定位体的 return 必须留在最外层，由 DP 包的那层箭头函数返回。
    """
    return _PRELUDE + body.strip()


# 快照当前可见元素：findDialog 用它识别「点击后新出现的弹框」。
# 末尾要 return 1：否则 evaluate 会去序列化那个 Set 并失败。
SNAPSHOT_JS = _iife("window.__rpaBefore=new Set([...document.querySelectorAll('body *')].filter(vis));return 1;")

# 每次定位前清掉上一轮的标记，避免取到过期句柄
CLEAR_MARKS_JS = """
const attrs = __MARKS__;
document.querySelectorAll(attrs.map(a => '[data-rpa-' + a + ']').join(',')).forEach(e => {
  attrs.forEach(a => e.removeAttribute('data-rpa-' + a));
});
return 1;
"""

# findDialog：找真正的浮层。
#
# 判据是「类名像模态」或「position:fixed」，不能只看「够大 + 含 input」——
# 实测在商品列表页/编辑页上，一个普通大容器就能满足后者，被误判成弹框
# （dump 里 dialog:true 但 inputs 为空），后续定位全被关进这个假弹框里。
# 没有真浮层时直接返回 null，让调用方退到全页范围。
_DIALOG_HELPER = r"""
// 真正的浮层：类名像模态，或 position 为 fixed
const isPopup = n => {
  if (/modal|dialog|drawer|popup|overlay|layer/.test(cls(n))) return true;
  try { return getComputedStyle(n).position === 'fixed'; } catch (e) { return false; }
};
function snapshotVisible(){ window.__rpaBefore=new Set([...document.querySelectorAll('body *')].filter(vis)); }
function findDialog(){
  let d = document.querySelector('[data-rpa-dialog="1"]');
  if (d && vis(d) && topmost(d)) return d;
  const before = window.__rpaBefore || new Set();
  const big = n => { const r = n.getBoundingClientRect(); return r.width > 300 && r.height > 150; };
  const visible = [...document.querySelectorAll('body *')].filter(vis).filter(big);
  // 1) 点击后新出现/新变可见的浮层（含 display:none→可见 的常驻节点）
  let pool = visible.filter(n => !before.has(n)).filter(isPopup);
  // 2) 没有新增 → 当前就是浮层的
  if (!pool.length) pool = visible.filter(isPopup).filter(topmost);
  // 3) 确实没有弹框：返回 null，别拿普通大容器凑数
  if (!pool.length) return null;
  const withContent = pool.filter(n => n.querySelectorAll('input,button,[role="button"],a').length > 0);
  const use = withContent.length ? withContent : pool;
  const outer = use.filter(n => !use.some(o => o !== n && n.contains(o)));
  const dlg = outer[0] || use[0];
  dlg.setAttribute('data-rpa-dialog', '1');
  return dlg;
}
"""

# 弹框类型：select-std(选择标品) / std-setting(标品设置) / other / none。
# 不能用「有没有批准文号文字」判断——标品设置的表格列头也叫批准文号（实测踩过）；
# 也不能只认「保存」——它要选中一行后才出现。
KIND_JS = _iife(_DIALOG_HELPER + r"""
  const dlg = findDialog();
  if (!dlg) return {kind: 'none'};
  const t = norm(dlg.textContent);
  const sel = 'button,[role="button"],a,span,div,li,i,em';
  // 底部按钮常被 portal 到弹框容器之外，容器里找不到就扩大到整个文档
  let btns = [...dlg.querySelectorAll(sel)].filter(vis).filter(topmost).map(n => norm(n.textContent)).filter(Boolean);
  if (btns.indexOf('确定') < 0 && btns.indexOf('保存') < 0 && btns.indexOf('查询') < 0) {
    btns = [...document.querySelectorAll(sel)].filter(vis).filter(topmost).map(n => norm(n.textContent)).filter(Boolean);
  }
  const has = x => btns.indexOf(x) >= 0;
  let kind = 'other';
  if (has('查询')) kind = 'select-std';
  else if (has('确定')) kind = 'std-setting';
  else if (t.indexOf('选择标品') >= 0) kind = 'select-std';
  else if (t.indexOf('标品设置') >= 0) kind = 'std-setting';
  return {kind: kind, cls: cls(dlg).slice(0, 60), text: t.slice(0, 100),
          btns: [...new Set(btns)].slice(0, 20)};
""")

_STD_SEARCH_HELPER = r"""
const stdIds = {品牌: 'brandName', 药品通用名: 'genericName',
  批准文号: 'authorizedNo', 规格: 'specification', 生产厂家: 'manufacturer'};
const stdForms = [...document.querySelectorAll(
  '.fit-pro-table-search-query-filter form.fit-pro-form-query-filter')];
const stdVisible = el => {
  const r = el.getBoundingClientRect();
  if (!r.width || !r.height) return false;
  for (let n = el; n; n = n.parentElement) {
    const s = getComputedStyle(n);
    if (n.hidden || s.display === 'none' || s.visibility === 'hidden'
        || s.visibility === 'collapse' || Number(s.opacity) === 0) return false;
  }
  return true;
};
const stdCandidates = (form, label) => {
  const id = stdIds[label];
  if (!id || ![...form.querySelectorAll('label[for="' + id + '"]')]
      .some(n => (n.textContent || '').replace(/\s+/g, '') === label)) return [];
  return [...form.querySelectorAll('input[id="' + id + '"]')]
    .filter(n => n.type !== 'hidden' && !n.matches(':disabled') && !n.readOnly && stdVisible(n));
};
"""

STD_SEARCH_FIELD_JS = _STD_SEARCH_HELPER + r"""
const label = __LABEL__;
const candidates = stdForms.flatMap(form => stdCandidates(form, label));
if (candidates.length !== 1) return {
  state: candidates.length ? 'ambiguous-input' : 'no-input',
  id: stdIds[label] || '', count: candidates.length};
const inp = candidates[0];
inp.setAttribute('data-rpa-field', label);
return {state: 'ok', id: inp.id, via: 'std-form-id'};
"""

STD_SEARCH_CHECK_JS = _STD_SEARCH_HELPER + r"""
const expected = __EXPECTED__;
const forms = stdForms.filter(form => Object.keys(expected)
  .every(label => stdCandidates(form, label).length === 1));
if (forms.length !== 1) return {state: 'ambiguous-form', count: forms.length};
const values = {}, mismatches = [];
for (const [label, wanted] of Object.entries(expected)) {
  const candidates = stdForms.flatMap(form => stdCandidates(form, label));
  if (candidates.length !== 1) return {state: 'ambiguous-input', field: label, count: candidates.length};
  const inp = stdCandidates(forms[0], label)[0];
  values[label] = inp.value;
  if (inp.value !== wanted) mismatches.push(label);
}
return {state: mismatches.length ? 'mismatch' : 'ok', values: values, mismatches: mismatches};
"""

# 按标签文字定位输入框：优先弹框内，弹框内找不到再退全页（并挑未被遮挡的）。
# 三种找法：label[for] → 文字精确相等的容器 → 包含匹配。
FIELD_JS = _iife(_DIALOG_HELPER + r"""
  const label = __LABEL__;
  const key = String(label).replace(/[:：*]/g, '');
  const dlg = findDialog();
  let inp = null, via = '';
  const inDialog = (fn) => { return dlg ? fn(dlg) : null; };
  // 标签文字带单位/括号（「京东价(元)」「市场价(元)」），
  // 精确相等匹配不上，故允许「以关键词开头 + 短后缀」的容错
  const labelMatch = t => {
    const s = norm(t).replace(/[:：*]/g, '');
    return s === key || (s.indexOf(key) === 0 && s.length <= key.length + 6);
  };
  // 页面里同 id 会有一整套隐藏副本（w=0）且**排在前面**：
  // getElementById 只拿第一个（隐藏的那个），必须在所有同名 id 里挑可见的
  const pickable = nodes => nodes.filter(vis).filter(topmost);
  const byNamedId = fid => pickable([...document.querySelectorAll('[id="' + fid.replace(/"/g, '') + '"]')])[0] || null;
  const inContainer = node => {
    const col = node.closest('[class*="fit-col"],[class*="form-item"]') || node.parentElement;
    if (!col) return null;
    const all = [...col.querySelectorAll('input,textarea')].filter(vis);
    // 优先未被遮挡的；只有被引导浮层之类挡住时才退而取可见的那个
    // （DrissionPage 点击时会自己处理滚动与遮挡）
    return all.filter(topmost)[0] || all[0] || null;
  };
  // 1) label[for] -> 同名 id 里挑可见的（label 与 input 分离时唯一可靠的办法）
  const byLabel = (scope) => {
    const labs = [...scope.querySelectorAll('label')].filter(vis)
      .filter(n => labelMatch(n.textContent));
    for (const lab of labs) {
      const fid = lab.getAttribute('for');
      const named = fid ? byNamedId(fid) : null;
      if (named) return named;
      const inCol = inContainer(lab);
      if (inCol) return inCol;
    }
    return null;
  };
  inp = inDialog(byLabel); if (inp) via = 'label';
  // 页面级兜底：标品库搜索表单没有弹框，label[for] 指向 id（brandName/authorizedNo…），
  // 这是唯一能避开「同 id 隐藏副本」的找法
  if (!inp) { inp = byLabel(document); if (inp) via = 'label-page'; }
  // 2) 没有 <label>：按文字精确相等的可见元素定位（表头如「件数」常是 th/div）
  if (!inp) {
    const byText = (scope) => {
      const hosts = [...scope.querySelectorAll('th,td,div,span,li,p')].filter(vis)
        .filter(n => labelMatch(n.textContent));
      for (const h of hosts) {
        const cell = h.closest('tr,td,th,[class*="cell"],[class*="col"]') || h.parentElement;
        const inCell = pickable([...cell.querySelectorAll('input,textarea')]);
        if (inCell.length) return inCell[0];
        let s = h.nextElementSibling;
        while (s) {
          const inSib = pickable([...(s.querySelectorAll ? s.querySelectorAll('input,textarea') : [])]);
          if (inSib.length) return inSib[0];
          s = s.nextElementSibling;
        }
      }
      return null;
    };
    inp = inDialog(byText); if (inp) via = 'text-host';
    if (!inp) { inp = byText(document); if (inp) via = 'text-host-page'; }
  }
  // 3) 包含匹配（最后手段）
  if (!inp) {
    const byContains = (scope) => {
      const labs = [...scope.querySelectorAll('label')].filter(vis)
        .filter(n => norm(n.textContent).indexOf(key) >= 0);
      for (const lab of labs) {
        const fid = lab.getAttribute('for');
        const named = fid ? byNamedId(fid) : null;
        if (named) return named;
        const inCol = inContainer(lab);
        if (inCol) return inCol;
      }
      return null;
    };
    inp = inDialog(byContains); if (inp) via = 'label-contains';
    if (!inp) { inp = byContains(document); if (inp) via = 'label-contains-page'; }
  }
  if (!inp || !vis(inp)) {
    const scope = dlg || document;
    return {state: 'no-input',
            allLabels: [...scope.querySelectorAll('label')].filter(vis)
              .map(n => norm(n.textContent)).slice(0, 12),
            inputCount: [...scope.querySelectorAll('input')].filter(vis).length};
  }
  inp.setAttribute('data-rpa-field', label);
  return {state: 'ok', via: via, cls: cls(inp).slice(0, 60),
          ph: (inp.getAttribute('placeholder') || '').slice(0, 24)};
""")

# 按「表格列头 → 同列数据行」定位输入框（件数这类没有 label 的字段）
COL_FIELD_JS = _iife(_DIALOG_HELPER + r"""
  const label = __LABEL__;
  const key = String(label).replace(/[:：*]/g, '');
  const dlg = findDialog();
  if (!dlg) return {state: 'no-dialog'};
  const heads = [...dlg.querySelectorAll('th,td,div,span,li')].filter(vis)
    .filter(n => norm(n.textContent).replace(/[:：*]/g, '') === key);
  if (!heads.length) return {state: 'no-header',
    cells: [...dlg.querySelectorAll('th,td,div,span')].filter(vis)
      .map(n => norm(n.textContent)).filter(Boolean).slice(0, 20)};
  const h = heads[0];
  const hrow = h.closest('tr,[class*="tr"],[class*="row"],[class*="head"]') || h.parentElement;
  const idx = [...hrow.children].indexOf(h);
  if (idx < 0) return {state: 'no-index'};
  const rows = [...dlg.querySelectorAll('tr,[class*="tr"],[class*="row"]')].filter(vis)
    .filter(r => r !== hrow && r.children.length > idx);
  if (!rows.length) return {state: 'no-row'};
  const top = rows.filter(r => [...r.children[idx].querySelectorAll('input,textarea')].filter(vis).filter(topmost).length > 0);
  const pool = top.length ? top : rows;
  const inp = pool[0].children[idx].querySelector('input,textarea');
  if (!inp) return {state: 'no-input',
    cellText: norm(pool[0].children[idx].textContent).slice(0, 30)};
  inp.setAttribute('data-rpa-field', label);
  return {state: 'ok', col: idx,
          cellText: norm(pool[0].children[idx].textContent).slice(0, 120),
          value: String(inp.value || ''),
          disabled: inp.disabled === true,
          readOnly: inp.readOnly === true};
""")

# 标品设置里的处方限量提示。input.max 只是控件通用上限，真正规则在橙色说明里：
# 「药品处方限量，最多创建1盒装商品」。
RX_LIMIT_JS = _iife(_DIALOG_HELPER + r"""
  const dlg = findDialog();
  const scope = dlg || document;
  const hints = [...scope.querySelectorAll('div,span,p')].filter(vis)
    .map(n => text(n))
    .filter(t => t.indexOf('药品处方限量') >= 0 && /最多创建\s*\d+/.test(t))
    .sort((a, b) => a.length - b.length);
  if (!hints.length) return {state: 'none'};

  const hint = hints[0];
  const m = hint.match(/最多创建\s*(\d+)\s*(?:盒|瓶|袋|板)?装?商品?/);
  if (!m) return {state: 'none', hint: hint.slice(0, 100)};
  return {state: 'ok', limit: parseInt(m[1], 10), hint: hint.slice(0, 100)};
""")

# 按文字定位按钮（先弹框内，再全页）
BUTTON_JS = _iife(_DIALOG_HELPER + r"""
  const txt = __TEXT__;
  const sel = 'button,[role="button"],a,span,div,li,i,em';
  const dlg = findDialog();
  // 按钮文字后面常带别的内容（计数/单位/图标文案），完全相等会漏；
  // 与 SCROLL_JS 用同一套规则兜底：以文字开头 + 30 字容错。
  const exact = n => norm(n.textContent) === txt;
  const prefixed = n => { const t = norm(n.textContent);
    return t.indexOf(txt) === 0 && t.length <= txt.length + 30; };
  const findIn = (scope, extra) => {
    let hit = [...scope.querySelectorAll(sel)].filter(vis).filter(exact);
    if (!hit.length) hit = [...scope.querySelectorAll(sel)].filter(vis).filter(prefixed);
    return extra ? hit.filter(extra) : hit;
  };
  let c = dlg ? findIn(dlg) : [];
  if (!c.length) c = findIn(document, topmost);
  if (!c.length) return {state: 'notfound',
    dlgBtns: dlg ? [...dlg.querySelectorAll('button,[role="button"]')].filter(vis)
      .map(n => norm(n.textContent)).filter(Boolean).slice(0, 15) : []};
  const t = c.reduce((a, b) => (a.contains(b) ? b : a));
  const clickable = t.closest('button,[role="button"],li,[class*="btn"],[class*="button"]') || t;
  clickable.setAttribute('data-rpa-btn', txt);
  return {state: 'ok', cls: cls(clickable).slice(0, 60), dis: (clickable.disabled === true)};
""")

# 标品设置的底部按钮 portal 到 .jd-drawer__footer，可能不在 findDialog() 容器内，
# 也不能用 topmost 过滤（实测被判为遮挡）。这里直接按 footer 定位「关闭」。
CLOSE_BUTTON_JS = _iife(r"""
  const txt = '关闭';
  const footer = document.querySelector('.jd-drawer__footer .dialog-footer')
    || document.querySelector('.jd-drawer__footer');
  const exact = n => norm(n.textContent) === txt;
  const pick = scope => [...scope.querySelectorAll('button,[role="button"]')]
    .filter(vis).filter(exact);
  let hit = footer ? pick(footer) : [];
  if (!hit.length) hit = pick(document);
  if (!hit.length) return {state: 'notfound'};
  const btn = hit.reduce((a, b) => (a.contains(b) ? b : a));
  btn.setAttribute('data-rpa-btn', txt);
  return {state: 'ok', cls: cls(btn).slice(0, 60)};
""")

# 选择标品弹窗：按表单条件和表格列值精确匹配，唯一命中才标记候选行。
STD_RESULT_ROW_JS = _iife(_DIALOG_HELPER + r"""
  const dlg = findDialog();
  if (!dlg) return {state: 'no-table', count: 0, rows: []};
  const expected = __EXPECTED__;
  const key = value => norm(String(value || '')).replace(/[\\s\\u00a0]/g, '');
  const wrappers = [...dlg.querySelectorAll('.jd-table')].filter(vis);
  const wrapper = wrappers.find(n => n.querySelector('.jd-table__body tbody tr'));
  if (!wrapper) return {state: 'no-table', count: 0, expected: expected, rows: []};
  const headers = [...wrapper.querySelectorAll('.jd-table__header thead th')].map(text);
  const col = names => {
    for (const name of names) {
      const i = headers.findIndex(h => norm(h) === name);
      if (i >= 0) return i;
    }
    for (const name of names) {
      const i = headers.findIndex(h => norm(h).includes(name));
      if (i >= 0) return i;
    }
    return -1;
  };
  const indexes = {commonName: col(['商品信息', '药品通用名', '通用名']),
    brand: col(['品牌']), approval: col(['批准文号']), spec: col(['产品规格', '规格']),
    manufacturer: col(['生产厂家'])};
  const trList = [...wrapper.querySelectorAll('.jd-table__body tbody tr')].filter(vis);
  const candidates = trList.map(row => {
    const cells = [...row.querySelectorAll(':scope > td')];
    const cell = name => indexes[name] >= 0 ? cells[indexes[name]] : null;
    const info = cell('commonName');
    const actual = {commonName: info ? text(info.querySelector('.line2') || info) : '',
      brand: cell('brand') ? text(cell('brand')) : '',
      approval: cell('approval') ? text(cell('approval')) : '',
      spec: cell('spec') ? text(cell('spec')) : '',
      manufacturer: cell('manufacturer') ? text(cell('manufacturer')) : ''};
    const checked = Object.keys(expected).filter(name => expected[name]);
    const missingColumns = checked.filter(name => indexes[name] < 0);
    const matched = !missingColumns.length && checked.length > 0
      && checked.every(name => key(actual[name]) === key(expected[name]));
    return {row: row, actual: actual, matched: matched, missingColumns: missingColumns};
  });
  const details = candidates.map(item => ({...item.actual, matched: item.matched,
    missingColumns: item.missingColumns}));
  if (!trList.length) return {state: 'no-exact-match', count: 0,
    matchedCount: 0, expected: expected, rows: details};
  let selected = null;
  if (trList.length === 1) {
    selected = candidates[0];
  } else {
    const hits = candidates.filter(item => item.matched);
    if (hits.length !== 1) return {state: hits.length ? 'ambiguous' : 'no-exact-match',
      count: trList.length, matchedCount: hits.length, expected: expected, rows: details};
    selected = hits[0];
  }
  selected.row.setAttribute('data-rpa-row', '1');
  return {state: 'ok', count: trList.length, matchedCount: 1,
    expected: expected, rows: details, text: text(selected.row).slice(0, 200)};
""")

# 通用结果行选择：文字同时含所有 keys 的最深最小行
ROW_JS = _iife(_DIALOG_HELPER + r"""
  const keys = __KEYS__;
  const dlg = findDialog();
  const scope = dlg || document;
  const all = [...scope.querySelectorAll('tr,div,li')].filter(vis)
    .filter(n => { const r = n.getBoundingClientRect(); return r.width > 200 && r.height > 20; })
    .filter(n => { const t = norm(n.textContent);
      return keys.every(k => t.indexOf(String(k)) >= 0); });
  if (!all.length) return {state: 'no-row', keys: keys};
  const rows = all.filter(n => !all.some(o => o !== n && n.contains(o)));
  const pool = rows.filter(topmost);
  const use = pool.length ? pool : rows;
  const row = use.reduce((a, b) => (a.contains(b) ? b : a));
  row.setAttribute('data-rpa-row', '1');
  return {state: 'ok', count: use.length, text: text(row).slice(0, 70)};
""")

# 点第 N 个「请设置」规格输入框。
# preferEmpty：优先点还没填值的（已填的再点会弹「标品设置」而不是「选择标品」）；
# 为 false 时按序号在所有框里点——用于「改值再改回」的第二趟（那时第一个框已有值）。
SPEC_INPUT_JS = _iife(r"""
  const want = parseInt(__ORD__, 10) || 1, preferEmpty = __PREFER__;
  const all = [], empty = [];
  [...document.querySelectorAll('input')].forEach(i => {
    if (norm(i.getAttribute('placeholder')).indexOf('请设置') < 0) return;
    if (!vis(i)) return;
    all.push(i);
    if (!(i.value || '').trim()) empty.push(i);
  });
  let pool = (preferEmpty && empty.length) ? empty : all;
  const topPool = pool.filter(topmost);
  if (topPool.length) pool = topPool;
  if (!pool.length) return {state: 'no-input', visTotal: all.length};
  const el = pool[Math.min(want - 1, pool.length - 1)];
  el.setAttribute('data-rpa-spec', '1');
  return {state: 'ok', ord: want, empty: empty.length, total: all.length,
          val: (el.value || '').slice(0, 24)};
""")

# 只读「请设置」输入框状态（不点击）
SPEC_STATE_JS = _iife(r"""
  const all = [], empty = [];
  [...document.querySelectorAll('input')].forEach(i => {
    if (norm(i.getAttribute('placeholder')).indexOf('请设置') < 0) return;
    if (!vis(i)) return;
    all.push(i);
    if (!(i.value || '').trim()) empty.push(i);
  });
  return {total: all.length, empty: empty.length,
          firstEmptyIdx: all.indexOf(empty[0]),
          values: all.map(i => (i.value || '').trim()).slice(0, 20)};
""")

# 删除「销售属性/规格」里 Excel 没有的多余规格：
# 找值不在 keep 清单里的「请设置」输入框 → 删除（垃圾桶）控件打 btn 标记。
# 匹配口径：按「N盒装」里的 **数字** 比较——标品库的产品规格（如 20ml*2瓶）常比
# Excel 的商品规格（如 20ml）多一截，整串比对会把本该保留的误判成多余。
# 删除控件定位（京东销售属性页 DevTools 实测结构）：
#   div.shop-dimensional-card > .content > form > .jd-form-item > …
#     > div.shop-dimensional-container-complex-component
#       > div.del > jd-icon.icon > svg(≈16×16)
#   删除按钮宿主是 div.del。此前从输入框逐层向上走 8 层找不到（diag 全空），是因为
#   输入框被 jd-input 逐层包裹嵌套极深，8 层没走到 .del 所在容器——
#   所以第 0 层改用 closest 精确定位（不再数层数），逐层搜索只做兜底。
SPEC_DELETE_JS = _iife(r"""
  // 单位无关：包装单位可能是 盒/瓶/板/袋…，按「数字 + 单位(任意非数字字符) + 装」提取件数
  const boxNum = s => { const m = norm(s).match(/(\d+)\s*[^\d\s]*装/); return m ? m[1] : ''; };
  const keep = (__KEEP__ || []);
  const keepPrefix = (__KEEP_PFX__ || '');
  // keep 本身是 Excel 的盒装数字（1/3/5），直接当 keepNums 用
  const keepNums = keep.map(x => norm(x)).filter(Boolean);
  const kept = v => {
    const t = norm(v), n = boxNum(t);
    if (n && keepNums.length)
      return keepNums.indexOf(n) >= 0 && (!keepPrefix || t.indexOf(keepPrefix) >= 0);
    return keep.some(k => { const kn = norm(k);
      return kn && (kn === t || (kn.length > 3 &&
        (t.indexOf(kn) >= 0 || kn.indexOf(t) >= 0))); });
  };
  const inputs = [...document.querySelectorAll('input')]
    .filter(i => norm(i.getAttribute('placeholder')).indexOf('请设置') >= 0)
    .filter(vis);
  const extra = inputs.filter(i => (i.value || '').trim() && !kept(i.value));
  if (!extra.length) return {state: 'none', total: inputs.length,
    values: inputs.map(i => (i.value || '').trim()).slice(0, 20)};
  const inp = extra[0], ri = inp.getBoundingClientRect();
  const sameRow = n => { const r = n.getBoundingClientRect();
    return Math.abs((r.top + r.height / 2) - (ri.top + ri.height / 2)) < ri.height; };
  const bg = n => { try { const c = getComputedStyle(n);
    return c.backgroundImage !== 'none' || c.maskImage !== 'none' || c.webkitMaskImage !== 'none';
  } catch (e) { return false; } };
  const iconish = n => {
    const tn = n.tagName.toLowerCase();
    if (tn === 'svg' || tn === 'img' || tn === 'use') return true;
    if (/del|remove|close|trash|icon|delete|clear/i.test(cls(n))) return true;
    if (n.querySelector('svg,img')) return true;
    return bg(n);
  };
  const small = n => { const r = n.getBoundingClientRect();
    return r.width >= 10 && r.width <= 60 && r.height >= 10 && r.height <= 60; };
  const pickFirst = pool => { pool.sort((a, b) =>
    (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) ? -1 : 1);
    return pool[0]; };
  // 0) 精确：closest 到京东真实容器，取其中的 .del / jd-icon.icon
  //    （排除上传主图区的删除角标：在其 upload/img 容器里的一律不要）
  let icon = null, via = '', fallback = false;
  const scopes = [];
  const comp = inp.closest('[class*="complex-component"]');
  if (comp) scopes.push([comp, 'complex-component']);
  const cardEl = inp.closest('[class*="dimensional-card"]');
  if (cardEl && cardEl !== comp) scopes.push([cardEl, 'card']);
  for (const [sc, name] of scopes) {
    const dels = [...sc.querySelectorAll('.del, jd-icon.icon')]
      .filter(vis).filter(small)
      .filter(n => !n.contains(inp) && !inp.contains(n))
      .filter(n => !n.closest('[class*="upload"],[class*="img"],[class*="pic"],[class*="image"]'));
    if (!dels.length) continue;
    const row = dels.filter(sameRow);
    icon = pickFirst(row.length ? row : dels);
    via = name;
    break;
  }
  // 1) 兜底：从输入框逐层向上找图标级元素（嵌套深，放宽到 12 层）
  if (!icon) {
    let scope = inp.parentElement;
    for (let hop = 0; hop < 12 && scope && !icon; hop++, scope = scope.parentElement) {
      const cands = [...scope.querySelectorAll('svg,i,span,button,div,a,em,img,use,jd-icon')]
        .filter(vis).filter(iconish).filter(sameRow).filter(small)
        .filter(n => n !== inp && !n.contains(inp) && !inp.contains(n))
        .filter(n => inp.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING);
      if (!cands.length) continue;
      icon = pickFirst(cands);
    }
  }
  if (!icon) {
    // 2) 再兜底：同位置小元素，放宽图标判据（emoji / 文本图标等）
    fallback = true;
    let scope = inp.parentElement;
    for (let hop = 0; hop < 12 && scope && !icon; hop++, scope = scope.parentElement) {
      const cands = [...scope.querySelectorAll('*')]
        .filter(vis).filter(sameRow).filter(small)
        .filter(n => n !== inp && !n.contains(inp) && !inp.contains(n))
        .filter(n => inp.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING);
      if (!cands.length) continue;
      icon = pickFirst(cands);
    }
  }
  if (!icon) {
    // 3) 诊断：把该规格卡片的 outerHTML + 所有小元素列出来，便于据真实 DOM 钉死删除控件
    let card = inp.closest('[class*="dimensional-card"]');
    let s3 = inp.parentElement;
    for (let h = 0; h < 12 && !card && s3; h++, s3 = s3.parentElement) {
      const c = cls(s3).toLowerCase();
      if (/card|item|spec|sku|row|col|cell/.test(c)) { card = s3; break; }
    }
    const html = card ? card.outerHTML.replace(/\s+/g, ' ').slice(0, 1800) : '(no card)';
    const diag = [];
    const root = card || inp.parentElement;
    if (root) [...root.querySelectorAll('*')].forEach(n => {
      if (diag.length >= 20) return;
      const r = n.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0 || r.width > 80 || r.height > 80) return;
      if (n === inp || n.contains(inp) || inp.contains(n)) return;
      const rel = (inp.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING) ? 'after' : 'before';
      let b = ''; try { b = bg(n) ? 'bg' : ''; } catch (e) {}
      diag.push({tag: n.tagName, cls: cls(n).slice(0, 40), w: Math.round(r.width),
                 h: Math.round(r.height), rel: rel, b: b});
    });
    return {state: 'no-icon', delValue: (inp.value || '').trim(), keepNums: keepNums,
            html: html, diag: diag};
  }
  icon.setAttribute('data-rpa-btn', '1');
  return {state: fallback ? 'ok-fallback' : 'ok', delValue: (inp.value || '').trim(),
          tag: icon.tagName, c: cls(icon).slice(0, 60), via: via};
""")

# 受控组件吞输入时的兜底：原生 setter 置值 + 派发 React 能感知的事件。
# 依赖已有的 field/cell 标记，所以调用它时**不能**先清标记。
SET_VALUE_JS = _iife(r"""
  const value = __VALUE__;
  const el = document.querySelector('[data-rpa-field],[data-rpa-cell]');
  if (!el) return {state: 'no-field'};
  const proto = Object.getPrototypeOf(el);
  const desc = Object.getOwnPropertyDescriptor(proto, 'value')
    || (window.HTMLInputElement ? Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value') : null);
  if (desc && desc.set) desc.set.call(el, value); else el.value = value;
  ['input', 'change', 'keyup', 'keydown', 'blur'].forEach(t =>
    el.dispatchEvent(new Event(t, {bubbles: true})));
  el.focus(); el.blur();
  return {state: 'ok', value: el.value};
""")

# 件数没有独立输入框时的兜底：直接改「销售属性/规格」里的 N 盒装
BOX_COUNT_JS = _iife(_DIALOG_HELPER + r"""
  const cnt = String(__COUNT__);
  const dlg = findDialog();
  const scope = dlg || document;
  const hit = [...scope.querySelectorAll('input,textarea')].filter(vis).filter(topmost)
    .filter(i => { const l = norm(i.getAttribute('placeholder'));
      const p = i.parentElement; const t = p ? norm(p.textContent) : '';
      return l.indexOf('销售属性') >= 0 || l.indexOf('规格') >= 0
        || t.indexOf('销售属性') >= 0 || t.indexOf('规格') >= 0; });
  if (!hit.length) return {state: 'no-input'};
  const inp = hit[0], old = (inp.value || '').trim();
  let nv = old.replace(/\d+\s*盒装/, cnt + '盒装');
  if (nv === old) nv = (old.replace(/\s*\d*\s*盒装\s*$/, '') + ' ' + cnt + '盒装').trim();
  const proto = Object.getPrototypeOf(inp);
  const desc = Object.getOwnPropertyDescriptor(proto, 'value')
    || (window.HTMLInputElement ? Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value') : null);
  if (desc && desc.set) desc.set.call(inp, nv); else inp.value = nv;
  ['input', 'change', 'keyup', 'blur'].forEach(t => inp.dispatchEvent(new Event(t, {bubbles: true})));
  return {state: 'ok', old: old, now: inp.value};
""")

# ---------- 商品列表页 ----------
# 页签（如「已下架」）：页签文字常带数量(「已下架 (999+)」)，
# 精确匹配点不中、contains 又命中容器，故取短文本里最内层的那个。
TAB_JS = _iife(r"""
  const want = __LABEL__;
  const cands = [...document.querySelectorAll('a,button,li,div,span')].filter(vis)
    .filter(n => { const t = text(n); return t.indexOf(want) >= 0 && t.length <= 12; });
  if (!cands.length) return {state: 'notfound'};
  const hit = cands.reduce((a, b) => (a.contains(b) ? b : a));
  hit.setAttribute('data-rpa-tab', '1');
  return {state: 'ok', text: text(hit).slice(0, 20)};
""")

# 表格里第一行的「修改商品」（刚建的商品按时间排最上面）
FIRST_EDIT_JS = _iife(r"""
  const rows = [...document.querySelectorAll('tbody tr,[class*="table-row"]')].filter(vis)
    .filter(r => [...r.querySelectorAll('a,span,button')]
      .some(n => norm(n.textContent) === '修改商品'));
  if (!rows.length) return {state: 'notfound'};
  const pool = rows.filter(topmost);
  const use = pool.length ? pool : rows;
  const row = use[0];
  const btns = [...row.querySelectorAll('a,span,button')].filter(vis)
    .filter(n => norm(n.textContent) === '修改商品');
  const c = btns.reduce((a, b) => (a.contains(b) ? b : a));
  const clickable = c.closest('a,button') || c;
  clickable.setAttribute('data-rpa-edit', '1');
  return {state: 'ok', text: text(row).slice(0, 50)};
""")

# ---------- 商品列表：定位「商品名称」搜索框 ----------
LIST_NAME_INPUT_JS = _iife(r"""
  let host = [...document.querySelectorAll('label,span,div,th,td,p,em')].filter(vis)
    .find(n => { const t = norm(n.textContent).replace(/[:：*]/g, '');
                 return t === '商品名称' || t.startsWith('商品名称'); });
  let inp = null;
  if (host) {
    const after = n => host.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING;
    inp = [...document.querySelectorAll('input')].filter(vis).filter(topmost).find(after)
       || [...document.querySelectorAll('input')].filter(vis).find(after);
  }
  if (!inp) {
    inp = [...document.querySelectorAll('input')].filter(vis)
      .find(n => (n.placeholder || '').includes('商品名称'));
  }
  if (!inp) return {state: 'no-input'};
  inp.setAttribute('data-rpa-field', '商品名称');
  return {state: 'ok', cls: cls(inp).slice(0, 50)};
""")

# 商品列表：按「货号」列挑货号为空的那行，点它的「修改商品」。
# 多结果时只改货号还没填的那条；并只挑「今天创建」的行（北京时间 UTC+8）。
LIST_PICK_EMPTY_HUOHAO_JS = _iife(r"""
  const rows = [...document.querySelectorAll('tbody tr,[class*="table-row"]')].filter(vis)
    .filter(r => [...r.querySelectorAll('a,span,button')]
      .some(n => norm(n.textContent) === '修改商品'));
  if (!rows.length) return {state: 'no-row'};
  // 今天（北京时间 = UTC+8），只挑「今天创建」的行
  const bj = new Date(Date.now() + 8 * 3600 * 1000);
  const p2 = n => String(n).padStart(2, '0');
  const todayStr = `${bj.getUTCFullYear()}-${p2(bj.getUTCMonth() + 1)}-${p2(bj.getUTCDate())}`;
  const isEmpty = t => { const s = (t || '').trim();
    return !s || /^[-—–_]+$/.test(s) || s === '暂无' || s === '无' || s === '空'; };
  const readHuo = r => {
    const leaf = [...r.querySelectorAll('span,div,p,td')].find(n =>
      norm(n.textContent).indexOf('货号') >= 0 && n.children.length === 0);
    if (leaf) return leaf.textContent.replace(/货号\s*[:：]?/, '').trim();
    const m = text(r).match(/货号\s*[:：]?\s*([^\s|]+)/);
    return m ? m[1].trim() : '';
  };
  const readCreated = r => {
    const el = r.querySelector('.base-time-content');
    const m = el ? (el.textContent || '').match(/\d{4}-\d{2}-\d{2}( \d{2}:\d{2}:\d{2})?/) : null;
    return m ? m[0] : '';
  };
  const info = rows.map((r, i) => {
    const h = readHuo(r);
    const created = readCreated(r);
    return {index: i, huohao: h, empty: isEmpty(h), created: created};
  });
  const hasDate = info.some(x => x.created);
  const todayEmpty = info.filter(x => x.empty && (x.created || '').slice(0, 10) === todayStr);
  let idx;
  if (todayEmpty.length) {
    // 多条今天创建、货号为空时，取创建时间最新的一条，避免点到旧行
    const sorted = todayEmpty.slice().sort((a, b) =>
      String(b.created).localeCompare(String(a.created)));
    idx = sorted[0].index;
  }
  else if (!hasDate) idx = info.findIndex(x => x.empty);
  else idx = -1;
  if (idx < 0) return {state: 'no-today-empty', count: rows.length, rows: info, today: todayStr};
  const row = rows[idx];
  const btns = [...row.querySelectorAll('a,span,button')].filter(vis)
    .filter(n => norm(n.textContent) === '修改商品');
  const c = btns.reduce((a, b) => (a.contains(b) ? b : a));
  const clickable = c.closest('a,button') || c;
  clickable.setAttribute('data-rpa-edit', '1');
  return {state: 'ok', count: rows.length, rowIndex: idx + 1, rows: info, today: todayStr};
""")

# ---------- 药品标品库 ----------
# 查询按钮：先展开筛选（紧凑态时按钮不渲染），展开动作单独打标记由 Python 点
QUERY_JS = _iife(r"""
  const sel = 'button,a,span,div';
  const needExpand = () => {
    const form = document.querySelector('form.fit-pro-form-query-filter');
    if (!form || /vertical/.test(form.className)) return null;
    const t = [...form.querySelectorAll('button,a,span,div')].filter(vis)
      .filter(n => ['展开', '更多', '筛选', '高级筛选', '展开筛选', '收起筛选',
                    '展开全部', '展开条件', '查询条件'].indexOf(norm(n.textContent)) >= 0);
    return t.length ? t[0] : null;
  };
  const cands = [...document.querySelectorAll(sel)].filter(vis)
    .filter(n => norm(n.textContent) === '查询');
  if (!cands.length) {
    const tg = needExpand();
    if (tg) { tg.setAttribute('data-rpa-expand', '1'); return {state: 'need-expand'}; }
    return {state: 'notfound'};
  }
  const hit = cands.reduce((a, b) => (a.contains(b) ? b : a));
  const clickable = hit.closest('button,a') || hit;
  clickable.setAttribute('data-rpa-query', '1');
  return {state: 'ok', cls: cls(clickable).slice(0, 50)};
""")

# 结果表里是否含该批准文号的行（0 条 = 标品库无此商品）。
# 京东会在部分批准文号后追加「(处方)/(非处方)」，采集阶段仍用纯批准文号查询，
# 所以这里必须接受带括号后缀的行，否则会误判为无结果。
RESULT_ROW_JS = _iife(r"""
  const a = __APPROVAL__;
  return {found: [...document.querySelectorAll('*')]
    .filter(n => n.children.length === 0)
    .some(n => {
      const t = norm(n.textContent);
      return t === a
        || (!!a && (t.indexOf(a + '(') === 0 || t.indexOf(a + '（') === 0));
    })};
""")

# 采集标品库查询后的**全部**结果行（纯只读，不点击、不打标记）。
# 京东 fit-table：thead.fit-table-head > th.fit-table-cell，
# 数据行只在 tbody > tr，分页是 div.fit-pagination > ul > li，都不会混入。
# 固定右列若被渲染成独立 table，也按整行文本去重。
# fields 按表头列下标取「品牌/通用名/规格」，供 Python 拼成与 Excel 基准
# 同格式的完整文本（hash 对象是完整文本，格式不一致会命中不了缓存）。
SEARCH_ROWS_JS = _iife(r"""
  const approval = String(__APPROVAL__ || '');
  const btnSel = 'a,button,span,div,li,i,em,[role="button"]';
  const isBuild = n => norm(n.textContent) === '建品';
  const hasBuild = n => [...n.querySelectorAll(btnSel)].some(isBuild);
  const sized = n => {
    if (!vis(n)) return false;
    const r = n.getBoundingClientRect();
    return r.width > 150 && r.height >= 18;
  };
  let rows = [], scope = 'none';
  for (const body of [...document.querySelectorAll('tbody')].filter(vis)) {
    rows.push(...[...body.querySelectorAll('tr')].filter(sized));
  }
  rows = rows.filter(n => text(n).length >= 8);
  const seen = new Set();
  rows = rows.filter(n => { const k = norm(text(n));
    if (seen.has(k)) return false; seen.add(k); return true; });
  if (rows.length) scope = 'tbody';
  if (!rows.length) {
    const anchors = [...document.querySelectorAll('[class*="table-row"],[class*="data-row"],li')]
      .filter(sized).filter(hasBuild);
    const inner = anchors.filter(n => !anchors.some(o => o !== n && n.contains(o)));
    if (inner.length) {
      const parent = inner[0].parentElement;
      const sibs = parent ? [...parent.children].filter(sized).filter(n => text(n).length > 2) : [];
      rows = sibs.length ? sibs : inner;
      scope = 'grid';
    }
  }
  const table = rows.length ? rows[0].closest('table') : null;
  const heads = table ? [...table.querySelectorAll('thead th')].filter(vis).map(h => text(h)) : [];
  // 表头实测：通用名列叫「药品通用名」（查询表单也是这个 label）。
  // 多候选 + 精确相等优先，避免误命中其它含同字样的列；再退回包含匹配。
  const colOf = keys => {
    for (const key of keys) {
      const exact = heads.findIndex(h => h === key);
      if (exact >= 0) return exact;
    }
    for (const key of keys) {
      const hit = heads.findIndex(h => h.indexOf(key) >= 0);
      if (hit >= 0) return hit;
    }
    return -1;
  };
  const iBrand = colOf(['品牌', '商品品牌', '商标']);
  const iName = colOf(['药品通用名', '通用名', '药品名称']);
  const iSpec = colOf(['规格', '商品规格', '包装规格']);
  const out = rows.map((n, i) => {
    const t = text(n);
    const tds = [...n.querySelectorAll('td,th')].filter(vis)
      .filter(c => !c.querySelector('td,th'));
    const cellText = c => text(c);
    const cells = tds.map(cellText).filter(s => s && s.length <= 100);
    const dataCells = tds.filter(c => !hasBuild(c)
      && !/fix-right|operation|action/i.test(cls(c)))
      .map(cellText).filter(s => s && s.length <= 100);
    const val = idx => idx >= 0 && tds[idx] ? cellText(tds[idx]) : '';
    return {
      index: i + 1,
      text: t.slice(0, 500),
      dataText: [...new Set(dataCells)].join(' ').slice(0, 500),
      cells: [...new Set(cells)].slice(0, 30),
      fields: {brand: val(iBrand), commonName: val(iName), spec: val(iSpec)},
      hasBuild: hasBuild(n),
      matchesApproval: !!approval && norm(t).indexOf(norm(approval)) >= 0
    };
  });
  return {state: out.length ? 'ok' : 'empty', scope: scope,
          headers: heads, count: out.length, rows: out};
""")

# 分页状态：返回当前页/是否有下一页/是否禁用，并给「下一页」打标记供真实点击。
# 每次执行先清掉自己的标记，避免点到上一轮失效的元素。
PAGINATION_JS = _iife(r"""
  document.querySelectorAll('[data-rpa-pg]').forEach(e => e.removeAttribute('data-rpa-pg'));
  const root = [...document.querySelectorAll('div[class*="pagination"],ul[class*="pagination"]')]
    .filter(vis).filter(n => n.querySelector('li'))[0] || document;
  const li = [...root.querySelectorAll('li')].filter(vis);
  const active = li.find(n => /item-active|active/i.test(cls(n)))
    || li.find(n => n.getAttribute('aria-current') === 'page');
  const page = active ? (norm(active.textContent) || active.getAttribute('title') || '') : '';
  const nextLi = li.find(n => /pagination-next|next/i.test(cls(n)))
    || li.find(n => (n.getAttribute('title') || '').indexOf('下一页') >= 0)
    || li.find(n => /下一页/.test(n.textContent));
  const ctrl = nextLi ? (nextLi.querySelector('button,a') || nextLi) : null;
  const disabled = !nextLi || !ctrl || ctrl.disabled === true
    || ctrl.getAttribute('aria-disabled') === 'true'
    || /disabled/i.test(cls(nextLi)) || /disabled/i.test(cls(ctrl));
  if (ctrl && !disabled) ctrl.setAttribute('data-rpa-pg', 'next');
  const nums = li.map(n => n.getAttribute('title') || norm(n.textContent))
    .filter(t => /^\d+$/.test(t)).map(Number);
  return {state: 'ok', page: page, hasNext: !!nextLi, disabled: disabled,
          total: nums.length ? Math.max(...nums) : 0};
""")

# 行内「建品」按钮。
# 从批准文号文字**向上找第一个含「建品」按钮的祖先容器**——不能只认 tr
# （有些列表是 div 网格），按钮标签也可能是 div/li，不能只查 a/button/span。
# 找不到时把附近短文案全部吐出来，一眼看清真实结构。
BUILD_JS = _iife(r"""
  const criteria = __CRITERIA__ || {};
  const a = String(criteria.approval || __APPROVAL__ || '');
  const sel = 'a,button,span,div,li,i,em,[role="button"]';
  const isBuild = n => norm(n.textContent) === '建品';
  const hits = [...document.querySelectorAll('*')].filter(vis)
    .filter(n => n.children.length === 0
      && (norm(n.textContent) === a
        || (a && norm(n.textContent).indexOf(a + '(') === 0)));
  if (!hits.length) return {state: 'notfound', hasRxMarker: false, rows: []};
  // 按「含批准文号的最内层行」统计结果条数：同一行里多个同名叶子节点只算一条。
  // 固定右列若是独立 table，一般不含批准文号文本，不会被计入。
  const rowOf = n => {
    const tr = n.closest('tr');
    if (tr) return tr;
    for (let p = n.parentElement; p && p !== document.body; p = p.parentElement) {
      const r = p.getBoundingClientRect();
      if (r.width > 300 && [...p.querySelectorAll(sel)].some(isBuild)) return p;
    }
    return n;
  };
  const rowSet = new Set();
  for (const h of hits) rowSet.add(rowOf(h));
  const rows = [...rowSet];
  const normValue = value => norm(String(value || '')).replace(/[\\s\\u00a0]/g, '');
  const expected = {
    brand: String(criteria.brand || ''),
    commonName: String(criteria.commonName || ''),
    approval: String(criteria.approval || ''),
    spec: String(criteria.spec || '')
  };
  const fields = ['brand', 'commonName', 'approval', 'spec'];
  const matchInfo = rows.map(row => {
    const table = row.closest('table');
    const headers = table ? [...table.querySelectorAll('thead th')].filter(vis).map(text) : [];
    const cells = [...row.querySelectorAll('td,th')].filter(vis)
      .filter(cell => !cell.querySelector('td,th'));
    const valueFor = keys => {
      let index = headers.findIndex(head => keys.includes(norm(head)));
      if (index < 0) index = headers.findIndex(head => keys.some(key => norm(head).includes(key)));
      return index >= 0 && cells[index] ? text(cells[index]) : '';
    };
    const actual = {
      brand: valueFor(['品牌', '商品品牌', '商标']),
      commonName: valueFor(['药品通用名', '通用名', '药品名称']),
      approval: valueFor(['批准文号', '国药准字']),
      spec: valueFor(['规格', '商品规格', '包装规格'])
    };
    const checked = fields.filter(key => expected[key]);
    const matched = checked.length > 0 && checked.every(key =>
      normValue(actual[key]) === normValue(expected[key]));
    const hasRxMarker = /[（(](处方|非处方)[）)]/.test(normValue(actual.approval));
    return {row: row, actual: actual, matched: matched, hasRxMarker: hasRxMarker,
      text: text(row).slice(0, 2000)};
  });
  const matched = matchInfo.filter(item => item.matched);
  const candidates = matchInfo.map(item => ({...item.actual, text: item.text,
    matched: item.matched, hasRxMarker: item.hasRxMarker}));
  const markerFound = matchInfo.some(item => item.hasRxMarker);
  const count = rows.length;
  if (!count) return {state: 'notfound', count: 0, matchedCount: 0,
    hasRxMarker: false, rows: candidates};
  let selected = null;
  if (count === 1) {
    selected = matchInfo[0];
  } else {
    if (matched.length !== 1) return {state: matched.length ? 'ambiguous' : 'no-exact-match',
      count: count, matchedCount: matched.length, hasRxMarker: markerFound, rows: candidates};
    selected = matched[0];
  }
  const row = selected.row;
  const btns = [...row.querySelectorAll(sel)].filter(vis).filter(isBuild);
  if (!btns.length) return {state: 'no-btn', count: count,
    hasRxMarker: markerFound, rows: candidates};
  const c = btns.reduce((x, y) => (x.contains(y) ? y : x));
  const clickable = c.closest('a,button,[role="button"]') || c;
  clickable.setAttribute('data-rpa-build', '1');
  return {state: 'ok', count: count, matchedCount: 1, rows: candidates,
          hasRxMarker: markerFound, tag: clickable.tagName, text: text(row).slice(0, 2000)};
""")

# SKU 详情表（老工程 fill_sku_detail 验证过的结构）：
#   tbody.render-content > tr[data-index] > div.shop-jd-price / div.shop-inventory /
#   div.shop-sku 里才是 input。
# 这个表的列头是 div 网格，没有标准 th，按列头算不出列序号（TABLE_CELL_JS 会
# 取不到），所以直接用「行索引 + 列容器类名」定位最稳。
SKU_CELL_JS = _iife(r"""
  const idx = __ROW__ - 1;          // data-index 是 0-based
  // 注意：公共前奏里已经有 cls（取类名的函数），这里必须换个名字
  const colName = __CLS__;          // shop-jd-price / shop-inventory / shop-sku
  const pick = n => [...n.querySelectorAll('input,textarea')].filter(vis).filter(topmost);
  const rows = [...document.querySelectorAll('tr[data-index]')].filter(vis)
    .filter(r => r.getAttribute('data-index') === String(idx));
  if (!rows.length) return {state: 'no-row',
    total: [...document.querySelectorAll('tr[data-index]')].filter(vis).length};
  const row = rows[0];
  const names = [...row.querySelectorAll('div,td,span')]
    .map(c => (c.className || '').toString().slice(0, 30)).filter(Boolean).slice(0, 14);
  // 必须用 [class~=] 精确匹配类名 token：
  // 表格里还有一列叫 shop-sku-id（系统 SKU 编码），[class*="shop-sku"] 会连它一起
  // 匹配上，而 querySelector 取第一个——等于把商家SKU 填进了系统 SKU 列。
  let cell = row.querySelector('div[class~="' + colName + '"],[class~="' + colName + '"]');
  if (!cell) {
    // 兜底：包含匹配，但要排除 shop-sku-id 这类同前缀的列
    cell = [...row.querySelectorAll('div[class*="' + colName + '"]')]
      .filter(n => !(n.className || '').toString().includes(colName + '-'))[0] || null;
  }
  if (!cell) return {state: 'no-cell', rowText: text(row).slice(0, 40), cells: names};
  const inp = pick(cell)[0] || cell.querySelector('input,textarea');
  // 容器在但没有输入框：京东的库存列就是这种（显示文本 + 「增减」按钮，
  // 值由页面自动带出）。把类名清单吐出来，便于确认真实类名。
  if (!inp) return {state: 'no-input', rowText: text(row).slice(0, 40), cells: names};
  inp.setAttribute('data-rpa-cell', colName);
  return {state: 'ok', rowText: text(row).slice(0, 40)};
""")

# OTC/普通发品编辑页的「商品标题」（必填，34 字上限）。处方药页没有这个字段。
# 标签文字是「商品标题」（可能带红星 *），照货号口径：文字以「商品标题」开头的
# 元素，文档顺序其后的第一个输入框；兜底 placeholder 含「商品标题」。
TITLE_JS = _iife(r"""
  let host = [...document.querySelectorAll('span,label,div,th,td,p,em')].filter(vis)
    .find(n => { const t = norm(n.textContent);
                 return t.startsWith('商品标题') && t.length <= 8; });
  let inp = null;
  if (host) {
    const after = n => host.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING;
    inp = [...document.querySelectorAll('input,textarea')].filter(vis).filter(topmost).find(after)
       || [...document.querySelectorAll('input,textarea')].filter(vis).find(after);
  }
  if (!inp) {
    inp = [...document.querySelectorAll('input,textarea')].filter(vis)
      .find(n => (n.placeholder || '').includes('商品标题'));
  }
  if (!inp) return {state: 'notfound'};
  inp.setAttribute('data-rpa-field', '商品标题');
  return {state: 'ok', cls: cls(inp).slice(0, 50)};
""")

# 货号：老工程口径的加固版（v4）
#   v3 教训：单纯按文字匹配会命中页面后方物流/SKU 区同名元素，把货号填进「包装长」，
#   于是加了「输入框侧反查容器含货号字样」的确认。
#   v4 教训：OTC/popPublish 页的表单项容器会嵌套——「货号」的容器套在「型号」的
#   大容器里，两层 class 都含 form-item；「型号」输入框的 form-item 祖先里同样有
#   「货号」字样，v3 的确认照样误过，把货号填进了型号框（实测）。v4 改从 label 侧
#   找「恰好 1 个可见输入框且容器含货号字样」的最近容器：型号大容器有 2 个输入框
#   会被跳过，货号小容器只有 1 个，正好命中。v3 的邻居+确认逻辑保留作处方药页
#   兜底（处方药页 jd-input 包裹极深，label 不在输入框的包裹链里，v4 找不到）。
HUOHAO_JS = _iife(r"""
  const want = n => { const t = norm(n.textContent);
                      return t.startsWith('货号') && t.length <= 6; };
  const hasLabel = node => [...node.querySelectorAll('span,label,div,p,em,th,td')]
    .some(n => { const t = norm(n.textContent);
                 return t.startsWith('货号') && t.length <= 6; });
  const hosts = [...document.querySelectorAll('span,label,div,th,td,p,em')].filter(vis).filter(want);
  if (!hosts.length) return {state: 'notfound'};
  // v4：从 label 侧向上找「恰好 1 个可见输入框」的最近容器
  for (const host of hosts) {
    let node = host.parentElement;
    for (let up = 0; node && node !== document.body && up < 8; up++, node = node.parentElement) {
      const ins = [...node.querySelectorAll('input,textarea')].filter(vis);
      if (!ins.length) continue;                // 还没到字段容器，继续向上
      if (ins.length > 1) break;                // 嵌套外层大容器（如型号容器），换下一个 host
      if (hasLabel(node)) {
        ins[0].setAttribute('data-rpa-field', '货号');
        return {state: 'ok', cls: cls(ins[0]).slice(0, 50), label: '货号'};
      }
      // 该层只有输入框没 label（处方药页 jd-input 深包裹），继续向上找带 label 的层
    }
  }
  // v3 兜底：label 前/后邻居输入框 + 容器含「货号」字样确认
  const neighbors = host => {
    const after  = n => host.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING;
    const before = n => host.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_PRECEDING;
    const all = [...document.querySelectorAll('input,textarea')].filter(vis);
    // 应对「label 在 input 之后」的布局：同时看后续与前驱输入框
    return [all.filter(after)[0], all.filter(before).slice(-1)[0]].filter(Boolean);
  };
  const confirm = inp => {
    if (!inp) return null;
    const box = inp.closest('[class*="form-item"],[class*="FormItem"]') || inp.parentElement;
    const labs = [...box.querySelectorAll('span,label,div,p,em')].map(n => norm(n.textContent));
    return labs.find(t => t.startsWith('货号') && t.length <= 6) || null;
  };
  for (const host of hosts) {
    for (const inp of neighbors(host)) {
      if (confirm(inp)) {
        inp.setAttribute('data-rpa-field', '货号');
        return {state: 'ok', cls: cls(inp).slice(0, 50), label: '货号', via: 'neighbor'};
      }
    }
  }
  return {state: 'no-input'};
""")

# SKU 行的「增减」按钮（库存列）。库存列默认只显示文本（如 31），要改它得先点
# 这个按钮把输入框召唤出来。
SKU_INVENTORY_BTN_JS = _iife(r"""
  const idx = __ROW__ - 1;
  const rows = [...document.querySelectorAll('tr[data-index]')].filter(vis)
    .filter(r => r.getAttribute('data-index') === String(idx));
  if (!rows.length) return {state: 'no-row'};
  const row = rows[0];
  const cands = [...row.querySelectorAll('button,span,div,a,[role="button"]')].filter(vis)
    .filter(n => norm(n.textContent) === '增减');
  if (!cands.length) return {state: 'notfound', rowText: text(row).slice(0, 60)};
  const c = cands.reduce((a, b) => (a.contains(b) ? b : a));
  const clickable = c.closest('button,a,[role="button"]') || c;
  clickable.setAttribute('data-rpa-btn', '增减');
  return {state: 'ok'};
""")

# 「改后库存」列输入框：列头是文字，列本身没有可靠类名（日志里 cells 也看不出），
# 用「表头中心 x 坐标对位数据行单元格」定位——比按列序号数可靠（非标准 th 网格）。
AFTER_STOCK_JS = _iife(r"""
  const idx = __ROW__ - 1;
  const heads = [...document.querySelectorAll('div,th,span')]
    .filter(vis).filter(n => norm(n.textContent) === '改后库存');
  if (!heads.length) return {state: 'no-header'};
  const head = heads[heads.length - 1];
  const hr = head.getBoundingClientRect();
  const cx = hr.left + hr.width / 2;
  const rows = [...document.querySelectorAll('tr[data-index]')].filter(vis)
    .filter(r => r.getAttribute('data-index') === String(idx));
  if (!rows.length) return {state: 'no-row'};
  const row = rows[0];
  const cells = [...row.querySelectorAll('div,td')].filter(vis)
    .filter(c => { const r = c.getBoundingClientRect();
                   return r.left <= cx && r.right >= cx && r.height > 0; })
    .sort((a, b) => a.getBoundingClientRect().width - b.getBoundingClientRect().width);
  if (!cells.length) return {state: 'no-cell', rowText: text(row).slice(0, 40)};
  const inp = [...cells[0].querySelectorAll('input,textarea')].filter(vis)[0];
  if (!inp) return {state: 'no-input', rowText: text(row).slice(0, 40)};
  inp.setAttribute('data-rpa-cell', '改后库存');
  return {state: 'ok', rowText: text(row).slice(0, 40)};
""")

# ---------- 编辑页：下拉、勾选、表格 ----------
# 按标签定位下拉触发器（取离标签最近的那个——同一行可能挨着多个下拉）
DROPDOWN_JS = _iife(_DIALOG_HELPER + r"""
  const label = __LABEL__, scope = (__SCOPE__ || '');
  const strip = s => String(s || '').replace(/[:：*]/g, '');
  const inView = n => { const r = n.getBoundingClientRect();
    return r.top >= -80 && r.bottom <= (window.innerHeight || 0) + 80 && r.width > 0; };
  // 版/板 同音错别字归一（京东 DOM 写「设置运费模版」，业务口径是「运费模板」）
  const nc = s => String(s || '').replace(/[板扳]/g, '版');
  const key = nc(String(label)).replace(/[:：*]/g, '');
  const base = s => String(s || '').replace(/^(设置|选择|填写|输入|添加|请选择|请)/, '');
  const labelOk = t => { const s = base(strip(norm(nc(t)))), k = base(key);
    return s === k || (s.indexOf(k) === 0 && s.length <= k.length + 8); };
  const containers = [...document.querySelectorAll(
    '.jd-form-item,.rcd-form-item,.shop-form-item,[class*="form-item"],.shop-dynamic-component')].filter(vis);
  let pool = containers;
  if (scope) {
    const scoped = containers.filter(c => {
      for (let p = c; p && p !== document.body; p = p.parentElement) {
        if (((p.getAttribute && p.getAttribute('title')) || '').indexOf(scope) >= 0) return true;
        if ((p.textContent || '').indexOf(scope) >= 0) return true;
      }
      return false;
    });
    if (scoped.length) pool = scoped;
  }
  const scopedCount = pool.length;
  const containerOk = c => {
    const el = c.querySelector('.jd-form-item__label,label,[class*="label"],.shop-dynamic-component-title');
    if (el && labelOk(el.textContent)) return true;
    const t = base(strip(norm(nc(c.textContent))));
    return t.indexOf(base(key)) === 0;
  };
  let hit = null;
  for (const c of pool) { if (containerOk(c)) { hit = c; break; } }
  if (!hit) {
    const hosts = [...document.querySelectorAll('label,span,div,th,td,p,em,b,font')]
      .filter(vis).filter(n => labelOk(n.textContent));
    if (hosts.length) {
      hosts.sort((a, b) => strip(norm(a.textContent)).length - strip(norm(b.textContent)).length);
      const h = hosts[0];
      if (!inView(h)) h.scrollIntoView({block: 'center', inline: 'nearest'});
      for (let p = h.parentElement; p && p !== document.body; p = p.parentElement) {
        if (/form-item|dynamic-component/i.test(cls(p))) { hit = p; break; }
      }
      if (!hit) hit = h;
    }
  }
  if (!hit) {
    const probe = ['运费', '物流', '模板', '设置', '发货'];
    const seen = new Set(), samples = [];
    for (const c of containers) {
      const el = c.querySelector('.jd-form-item__label,label,[class*="label"],.shop-dynamic-component-title');
      const t = el ? norm(el.textContent) : norm(c.textContent).slice(0, 16);
      if (t && probe.some(k => t.indexOf(k) >= 0) && !seen.has(t)) {
        seen.add(t); samples.push(t);
        if (samples.length >= 30) break;
      }
    }
    return {state: 'no-trigger', containers: containers.length, scoped: scopedCount,
            scopeUsed: !!scope, labelSamples: samples};
  }
  const SELECTOR = 'select,[class*="select"],[class*="dropdown"],[role="combobox"],[class*="picker"]';
  let ctrl = hit.querySelector(SELECTOR);
  if (!ctrl) {
    const ins = [...hit.querySelectorAll('input,textarea,select')].filter(vis);
    ctrl = ins[0] || null;
  }
  if (!ctrl) return {state: 'no-ctrl', trigText: norm(hit.textContent).slice(0, 40)};
  ctrl.setAttribute('data-rpa-dd', label);
  return {state: 'ok', cls: cls(ctrl).slice(0, 60), scopeUsed: !!scope,
          trigText: norm(ctrl.textContent).slice(0, 30)};
""")

# 确保浮层展开：rc-select 的开面板处理挂在内部 selector 上，
# 盲目再点外层容器常不触发开面板，还会把已开的浮层切回关闭。
DROPDOWN_OPEN_JS = _iife(r"""
  const label = __LABEL__;
  const t = document.querySelector('[data-rpa-dd="' + label + '"]');
  if (!t) return {state: 'no-trigger'};
  const sel = t.querySelector('[class*="selector"],[class*="selection"],[role="combobox"]') || t;
  const exp = (t.getAttribute('aria-expanded') || '') + (sel.getAttribute('aria-expanded') || '');
  if (exp.indexOf('true') >= 0) return {state: 'open', skip: true};
  ['mousedown', 'mouseup', 'click'].forEach(ty =>
    sel.dispatchEvent(new MouseEvent(ty, {bubbles: true, cancelable: true, view: window})));
  return {state: 'ok', expanded: exp || 'none', cls: cls(sel).slice(0, 60)};
""")

# 选下拉项：候选依次尝试（精确相等 → 以关键词开头），并优先取浮层里的
SELECT_OPTION_JS = _iife(r"""
  const wants = (__TEXTS__ || []).map(String).filter(Boolean).map(s => s.replace(/[板扳]/g, '版'));
  const nc = s => String(s || '').replace(/[板扳]/g, '版');
  const sel = 'li,[role="option"],div,span,a';
  const all = [...document.querySelectorAll(sel)].filter(vis).filter(topmost);
  const match = t => { const k = nc(t).replace(/\s+/g, '');
    return all.filter(n => { const s = nc(norm(n.textContent));
      return s === nc(t) || (s.indexOf(k) === 0 && s.length <= k.length + 12); }); };
  let hit = [], via = '';
  for (const w of wants) { hit = match(w); if (hit.length) { via = w; break; } }
  const inDd = hit.filter(n => !!n.closest('[class*="dropdown"],[class*="popper"],[class*="popup"],[class*="option"],[aria-hidden="false"]'));
  const use = inDd.length ? inDd : hit;
  if (!use.length) {
    const trig = document.querySelector('[data-rpa-dd]');
    let near = [];
    if (trig) {
      const b = trig.getBoundingClientRect();
      near = [...document.querySelectorAll('body *')].filter(vis)
        .filter(n => { const r = n.getBoundingClientRect();
          return r.top >= b.top - 10 && r.top <= b.bottom + 300 && r.left >= b.left - 400; })
        .map(n => norm(n.textContent)).filter(t => t && t.length <= 14);
      near = [...new Set(near)].slice(0, 40);
    }
    return {state: 'notfound', wants: wants, visibleOpts: all.length, nearby: near};
  }
  const el = use.reduce((a, b) => (a.contains(b) ? b : a));
  const clickable = el.closest('li,[role="option"],[class*="option"],[class*="item"]') || el;
  clickable.setAttribute('data-rpa-opt', via);
  return {state: 'ok', via: via, inDropdown: inDd.length > 0, cls: cls(clickable).slice(0, 60)};
""")

# 勾选项（如 SKU 列展示里的「商家SKU」）：定位并读出勾选状态。
# 真 input[type=checkbox] 看 .checked；自研 span 看 class/aria-checked。
CHECKBOX_JS = _iife(r"""
  const key = String(__LABEL__);
  const sel = 'label,div,span,li,p';
  let hosts = [...document.querySelectorAll(sel)].filter(vis)
    .filter(n => { const t = norm(n.textContent);
      return t === key || (t.indexOf(key) >= 0 && t.length <= key.length + 8); });
  const inPop = hosts.filter(n => !!n.closest('[class*="popover"],[class*="dropdown"],[class*="popper"],[aria-hidden="false"]'));
  if (inPop.length) hosts = inPop;
  if (!hosts.length) return {state: 'no-label'};
  hosts.sort((a, b) => norm(a.textContent).length - norm(b.textContent).length);
  const h = hosts[0];
  const box = h.closest('[class*="column-item"],[class*="item"],[class*="checkbox"],li,label,div') || h;
  let cb = box.querySelector('input[type="checkbox"]');
  if (!cb) cb = box.querySelector('[class*="checkbox"]') || box;
  const cn = (cb.className || '').toString();
  const pn = ((cb.parentElement && cb.parentElement.className) || '').toString();
  const checked = !!(cb.checked || cb.getAttribute('aria-checked') === 'true'
    || cn.indexOf('checked') >= 0 || cn.indexOf('is-checked') >= 0
    || pn.indexOf('checked') >= 0 || pn.indexOf('is-checked') >= 0);
  cb.setAttribute('data-rpa-cb', key);
  return {state: 'ok', checked: checked, tag: cb.tagName, cls: cn.slice(0, 60),
          text: norm(box.textContent).slice(0, 30)};
""")

# 表格单元格：按「列头文字 + 行号」取 input（兼容 th/tbody tr 与 div 网格）
# 规格表单元格。
# 表头行取「列头元素的直接父」，不用 closest 猜容器——猜错就取到外层 row 容器，
# 列头不是它的直接子元素，indexOf 直接返回 -1（实测报 no-index 就是这个原因）。
# 取单元格时也允许退化：行列结构对不上就退到该行内第 idx 个可见输入框。
TABLE_CELL_JS = _iife(r"""
  const col = __COL__, rowIdx = __ROW__;
  const visibleInputs = n => [...n.querySelectorAll('input,textarea')].filter(vis).filter(topmost);
  const probes = [];
  const findIndex = (selector) => {
    const list = [...document.querySelectorAll(selector)].filter(vis)
      .filter(n => norm(n.textContent).indexOf(col) >= 0);
    for (const h of list) {
      const p = h.parentElement;
      if (!p) continue;
      const i = [...p.children].indexOf(h);
      probes.push({t: norm(h.textContent).slice(0, 12), tag: h.tagName,
                   parent: p.tagName, idx: i,
                   sibs: [...p.children].map(c => c.tagName).join(',')});
      if (i >= 0) return {row: p, idx: i};
    }
    return null;
  };
  // 1) 标准 table 的 th；2) div 网格的 header-cell
  const hit = findIndex('th') || findIndex('[class*="header-cell"],[class*="table-th"]');
  if (!hit) return {state: 'no-index', probes: probes.slice(0, 8),
    allTh: [...document.querySelectorAll('th')].filter(vis)
      .map(n => norm(n.textContent).slice(0, 10)).slice(0, 20),
    inputTotal: [...document.querySelectorAll('input')].filter(vis).length};
  const hrow = hit.row, idx = hit.idx;
  const rows = [...document.querySelectorAll('tr,[class*="table-row"],[class*="row"]')]
    .filter(vis).filter(r => r !== hrow && visibleInputs(r).length > 0);
  if (!rows.length) return {state: 'no-row', rowTotal: 0};
  const top = rows.filter(r => (r.children[idx] && visibleInputs(r.children[idx]).length > 0));
  const pool = top.length ? top : rows;
  const r = pool[Math.min(rowIdx - 1, pool.length - 1)];
  let inp = null;
  if (r.children[idx]) inp = visibleInputs(r.children[idx])[0] || null;
  if (!inp) {
    // 行列结构对不上时，退到该行内第 idx 个可见输入框
    const ins = visibleInputs(r);
    inp = ins[idx] || ins[0] || null;
  }
  if (!inp) return {state: 'no-input', rowText: text(r).slice(0, 40)};
  inp.setAttribute('data-rpa-cell', col);
  return {state: 'ok', col: idx, rowText: text(r).slice(0, 40)};
""")

# 找不到就往下滚一屏（发品页/编辑页区块懒渲染，不滚出来 DOM 里根本没有）。
#
# 关键：京东后台的滚动条**不在 window 上**，而是在内部容器上（内容区自己
# overflow:auto）。只调 window.scrollBy 页面纹丝不动，等于没滚——实测 SKU 表
# 一直刷不出来就是这个原因。所以要先滚内部容器，再滚文档。
SCROLL_JS = _iife(r"""
  const key = String(__TEXT__).replace(/\s+/g, '');
  const inView = n => { const r = n.getBoundingClientRect();
    return r.top >= -80 && r.bottom <= (window.innerHeight || 0) + 80 && r.width > 0; };
  const found = [...document.querySelectorAll('body *')].filter(vis)
    .filter(n => { const t = norm(n.textContent);
      return t.indexOf(key) === 0 && t.length <= key.length + 30; });
  if (found.length) {
    found.sort((a, b) => norm(a.textContent).length - norm(b.textContent).length);
    const el = found[0];
    if (!inView(el)) el.scrollIntoView({block: 'center', inline: 'nearest'});
    // 顺手打标记：调用方可以直接点它，不必再靠精确文字匹配找一遍
    const clickable = el.closest('button,a,[role="button"]') || el;
    clickable.setAttribute('data-rpa-doc', '1');
    return {state: 'found', inView: inView(el), tag: clickable.tagName,
            text: norm(clickable.textContent).slice(0, 30)};
  }
  const scrollers = [...document.querySelectorAll('*')].filter(n => {
    try {
      const st = getComputedStyle(n);
      if (!/auto|scroll|overlay/.test((st.overflowY || '') + (st.overflow || ''))) return false;
      return n.scrollHeight > n.clientHeight + 20 && n.clientHeight > 150;
    } catch (e) { return false; }
  });
  let moved = false;
  for (const n of scrollers) {
    const before = n.scrollTop;
    n.scrollTop = before + Math.round(n.clientHeight * 0.8);
    if (n.scrollTop !== before) moved = true;
  }
  const y0 = window.scrollY;
  window.scrollBy(0, Math.round((window.innerHeight || 800) * 0.8));
  if (window.scrollY !== y0) moved = true;
  // 固定高度布局下文档本身就"没得滚"，只看 scrollY 会永远判成到底，
  // 必须内部容器也到底才算真到底
  const innerBottom = scrollers.length
    ? scrollers.every(n => n.scrollTop + n.clientHeight >= n.scrollHeight - 4)
    : true;
  const docBottom = (window.innerHeight || 0) + window.scrollY >= document.body.scrollHeight - 4;
  return {state: 'scrolled', moved: moved, bottom: innerBottom && docBottom,
          scrollers: scrollers.length, y: window.scrollY,
          tops: scrollers.slice(0, 3).map(n => n.scrollTop)};
""")

# 编辑页「…搜索关键词」输入框。
# 文字是「处方药搜索关键词」「商品搜索关键词」这类，页面很长且**懒渲染**，
# 不滚到那一屏 DOM 里根本没有，所以定位不到时要靠调用方滚动重试。
KEYWORD_JS = _iife(r"""
  const key = '搜索关键词';
  const hosts = [...document.querySelectorAll('label,span,div,th,td,p')].filter(vis)
    .filter(n => norm(n.textContent).indexOf(key) >= 0);
  // 文字最短的先试：外层大容器也含这个词，它会盖住真正的标签
  hosts.sort((a, b) => norm(a.textContent).length - norm(b.textContent).length);
  for (const h of hosts) {
    const item = h.closest('[class*="form-item"],[class*="dynamic-component"]') || h.parentElement;
    const ins = [...(item ? item.querySelectorAll('input,textarea') : [])].filter(vis).filter(topmost);
    if (ins.length) {
      ins[0].setAttribute('data-rpa-field', '搜索关键词');
      return {state: 'ok', cls: cls(ins[0]).slice(0, 50), tag: ins[0].tagName};
    }
  }
  return {state: 'notfound'};
""")

# ---------- 诊断 ----------
DUMP_JS = _iife(_DIALOG_HELPER + r"""
  const dlg = findDialog();
  const scope = dlg || document;
  const labelOf = n => { let p = n.parentElement;
    for (let i = 0; i < 4 && p; i++) { const e = p.querySelector('label');
      if (e && !e.contains(n)) { const t = norm(e.textContent); if (t) return t; }
      p = p.parentElement; }
    return norm(n.getAttribute('placeholder')); };
  const ins = [...scope.querySelectorAll('input,textarea')].filter(vis)
    .map(i => labelOf(i) + '[' + (i.getAttribute('placeholder') || '') + ']=' + (i.value || '').slice(0, 16)
      + (topmost(i) ? '' : '(被遮挡)'));
  const btns = [...scope.querySelectorAll('button,[role="button"],a,span,div')]
    .filter(vis).filter(topmost).filter(n => n.children.length === 0)
    .map(n => norm(n.textContent)).filter(t => t && t.length <= 10);
  const rows = [...scope.querySelectorAll('tr,div,li')].filter(vis)
    .filter(n => { const r = n.getBoundingClientRect(); return r.width > 200 && r.height > 20; })
    .filter(n => norm(n.textContent).length > 4)
    .map(n => text(n).slice(0, 80));
  return {dialog: !!dlg, inputs: ins.slice(0, 20),
          buttons: [...new Set(btns)].slice(0, 25), rows: [...new Set(rows)].slice(0, 12)};
""")

PUBLISH_ERRORS_JS = _iife(r"""
  const panels = [...document.querySelectorAll('.tips-list--error')]
    .filter(n => vis(n) && getComputedStyle(n).visibility !== 'hidden');
  const errors = panels.flatMap(panel =>
    [...panel.querySelectorAll('.warning-box .warning')].map(item => {
      const field = text(item.querySelector('.warning-title') || item).trim();
      const details = [...item.querySelectorAll('.platform-tips-content')]
        .map(n => (n.textContent || '').trim()).filter(Boolean);
      return {field, message: [...new Set(details)].join('\n')};
    })
  ).filter(item => item.message);
  return {panelFound: panels.length > 0, errors};
""")

ERRORS_JS = _iife(r"""
  const msgs = [...document.querySelectorAll('*')].filter(n => n.children.length === 0)
    .filter(vis).filter(topmost).map(n => norm(n.textContent))
    .filter(t => t && t.length <= 80
      && /请选择|请输入|必填|不能为空|错误|失败|不允许|有效期|违规|至少|需填写/.test(t));
  return {msgs: [...new Set(msgs)].slice(0, 10)};
""")

# 提交建品/标品库建品：京东错误可能以短 toast 或 DOM 弹窗出现，几秒后消失。
# 点击前安装 MutationObserver，把提示出现瞬间的 errorMsg/errorPath 缓存下来。
# 注意：脚本不能包外层 IIFE，DrissionPage 会把整段塞进箭头函数体，
# 必须由脚本自己 return，否则 Python 侧拿到 None。
ERROR_WATCH_START_JS = r"""
var step = __STEP__;
var old = window.__rpaErrorWatch;
if (old && old.observer && old.observer.disconnect) {
  try { old.observer.disconnect(); } catch (e) {}
}
var SEL = '.fit-message-error,.ant-message-error,.tips-list--error .warning-box,'
        + '.fit-modal-confirm-body,.fit-modal-confirm-content';

function watchText(el) {
  return ((el && (el.innerText || el.textContent)) || '').replace(/\s+/g, ' ').trim();
}

function pick(root, selector) {
  if (!root) return null;
  if (root.matches && root.matches(selector)) return root;
  return root.querySelector ? root.querySelector(selector) : null;
}

function parseFitModal(el) {
  var titleEl = pick(el, '.fit-modal-confirm-title');
  var contentEl = pick(el, '.fit-modal-confirm-content');
  if (!contentEl) return;
  var title = watchText(titleEl);
  var content = watchText(contentEl);
  var raw = (title && title !== '提示') ? (title + '：' + content) : content;
  if (!raw) return;
  // 只把明确报错的弹窗当平台拒绝，避免误抓普通确认框
  if (!/不能|无法|不全|失败|错误|不允许|违规|请.*纠错|请.*维护|请.*修改|请.*重试/.test(raw)) {
    return;
  }
  var key = watch.step + '|fit-modal|' + raw;
  if (watch.seen[key]) return;
  watch.seen[key] = 1;
  watch.errors.push({
    step: watch.step,
    at: Date.now(),
    errorMsg: raw.slice(0, 500),
    errorPath: '',
    errorInfo: 'fit-modal',
    raw: raw.slice(0, 800)
  });
}

// 安装前已经显示的报错不算本次操作结果
var oldNodes = document.querySelectorAll(SEL);
for (var i = 0; i < oldNodes.length; i++) {
  try { oldNodes[i].setAttribute('data-rpa-error-old', '1'); } catch (e) {}
}

var watch = {
  step: step,
  startedAt: Date.now(),
  errors: [],
  seen: {},
  observer: null,
  parse: null
};
window.__rpaErrorWatch = watch;

function parse(el) {
  if (!el || !el.getAttribute) return;
  if (el.getAttribute('data-rpa-error-old') === '1') return;

  // fit-modal 弹窗：标题/正文单独取，不要把“知道了”按钮拼进去
  if (el.matches && (
      el.matches('.fit-modal-confirm-body') ||
      el.matches('.fit-modal-confirm-content'))) {
    parseFitModal(el);
    return;
  }

  var raw = watchText(el);
  if (!raw) return;

  var msg = raw;
  var path = '';
  var info = '';
  try {
    var data = JSON.parse(raw);
    if (data && typeof data === 'object') {
      msg = data.errorMsg || raw;
      path = data.errorPath || '';
      info = data.errorInfo || '';
      if (!data.errorMsg && data.errorMsgParams) {
        msg = JSON.stringify(data.errorMsgParams);
      }
    }
  } catch (e) {}

  msg = String(msg).slice(0, 500);
  var key = watch.step + '|' + path + '|' + msg;
  if (watch.seen[key]) return;
  watch.seen[key] = 1;
  watch.errors.push({
    step: watch.step,
    at: Date.now(),
    errorMsg: msg,
    errorPath: path,
    errorInfo: info,
    raw: raw.slice(0, 800)
  });
}
watch.parse = parse;

function collect(node) {
  if (!node) return;
  var el = node.nodeType === 3 ? node.parentElement : node;
  if (!el || el.nodeType !== 1) return;
  if (el.matches && el.matches(SEL)) parse(el);
  if (el.querySelectorAll) {
    var list = el.querySelectorAll(SEL);
    for (var i = 0; i < list.length; i++) parse(list[i]);
  }
}

var observer = new MutationObserver(function (records) {
  for (var i = 0; i < records.length; i++) {
    var rec = records[i];
    for (var j = 0; j < rec.addedNodes.length; j++) collect(rec.addedNodes[j]);
    collect(rec.target);
  }
});
observer.observe(document.documentElement, {
  childList: true,
  subtree: true,
  characterData: true
});
watch.observer = observer;
return {state: 'ok', step: step};
"""

ERROR_WATCH_READ_JS = r"""
var w = window.__rpaErrorWatch;
if (!w) { return {state: 'ok', errors: []}; }
var SEL = '.fit-message-error,.ant-message-error,.tips-list--error .warning-box,'
        + '.fit-modal-confirm-body,.fit-modal-confirm-content';
if (w.parse) {
  var nodes = document.querySelectorAll(SEL);
  for (var i = 0; i < nodes.length; i++) w.parse(nodes[i]);
}
return {state: 'ok', step: w.step, errors: (w.errors || []).slice(0, 20)};
"""

# 提交/保存成功的提示：京东受理后会弹 toast（发布成功/上架成功/保存成功…），
# 或跳离编辑页。供提交后校验用，避免「数据不合格被拦截却误记成功」。
SAVE_SUCCESS_JS = _iife(r"""
  const kw = /发布成功|上架成功|提交成功|创建成功|操作成功|已上架|提交并上架成功|保存成功/;
  const msgs = [...document.querySelectorAll('*')].filter(n => n.children.length === 0)
    .filter(vis).filter(topmost).map(n => norm(n.textContent))
    .filter(t => t && t.length <= 40 && kw.test(t));
  return {msgs: [...new Set(msgs)].slice(0, 5)};
""")

# 建品页/标品库：各搜索框的可见性与中心命中元素（查「填错框/被遮挡」）
PAGE_STATE_JS = _iife(r"""
  const ids = ['brandName', 'genericName', 'authorizedNo', 'specification', 'manufacturer'];
  const inputs = [...document.querySelectorAll('input')]
    .filter(i => ids.indexOf(i.id) >= 0)
    .map(i => { const r = i.getBoundingClientRect();
      const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return {id: i.id, w: Math.round(r.width), h: Math.round(r.height),
              disabled: i.disabled, readonly: i.readOnly,
              centerHit: (top ? (top.id || top.className || top.tagName) : 'null').toString().slice(0, 30)}; });
  return {url: location.href, iframeCount: document.querySelectorAll('iframe').length, inputs: inputs};
""")

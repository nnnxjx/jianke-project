"""京东健康标品库与登录页面定位，复用自 jd-health-create-dpage。"""

PRODUCT_TAG_API_URL = "http://service-gateway.internal.jianke.com/products/"

HOME_URL = "https://shop.jd.com/jdm/home/"

STD_LIB_URL = "https://medicine.jd.com/hfcs/efficientProduct/index?activeTab=medicineStocks"

PRODUCT_DATA_API_URL = "http://app-gateway-v3.internal.jianke.com/details/api/app/mainData/"

SHOP_NAME_LOC = "css:.shop-menu-accountV1__right-account-top-name"

_PRELUDE = r"""
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\s+/g, '');
const text = n => (n.textContent || '').replace(/\s+/g, ' ').trim();
const cls = n => (n.className || '').toString();
const topmost = n => {
  const r = n.getBoundingClientRect();
  const x = Math.max(0, Math.min(r.x + r.width / 2, (window.innerWidth || 1) - 1));
  const y = Math.max(0, Math.min(r.y + r.height / 2, (window.innerHeight || 1) - 1));
  const t = document.elementFromPoint(x, y);
  return !t || n.contains(t) || t.contains(n);
};
"""


def _iife(body: str) -> str:
    return _PRELUDE + body.strip()

CLEAR_MARKS = ("field", "btn", "row", "spec", "opt", "cb", "tab", "query",
               "build", "edit", "expand", "cell", "doc")

CLEAR_MARKS_JS = """
const attrs = __MARKS__;
document.querySelectorAll(attrs.map(a => '[data-rpa-' + a + ']').join(',')).forEach(e => {
  attrs.forEach(a => e.removeAttribute('data-rpa-' + a));
});
return 1;
"""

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

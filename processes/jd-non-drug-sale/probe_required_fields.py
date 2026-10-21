# -*- coding: utf-8 -*-
"""采集京东指定路径下所有子分类的商品发布页字段清单。

对「医疗保健 > 保健器械」这类路径，自动枚举其下所有子分类，逐个进入
商品编辑页，抓取每个字段的：名称、控件类型、是否必填。

两种模式：
    marked  抓页面「标注」的必填（红星/required 属性）。快，但会漏掉
            那些页面没标星、提交时才校验的字段。
    submit  额外点一次「提交并上架」，用页面抛出的校验错误反推真正的
            必填项。更准，但会走到提交那一步（默认在确认弹窗点取消，
            不会真正发布）。

用法：
    python probe_required_fields.py                       # 默认 marked 模式
    python probe_required_fields.py --mode submit         # 含提交校验（准）
    python probe_required_fields.py --root 医疗保健,保健器械
    python probe_required_fields.py --only 血压计         # 只采一个分类
    python probe_required_fields.py --limit 3             # 只采前 3 个（调试）

产物（probe/ 目录）：
    required-fields.json   完整结构化结果
    required-fields.xlsx   扁平表格，方便筛「必填=是」
"""
import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "src"))

from rpa_sdk import browser  # noqa: E402

CATEGORY_URL = "https://wares-jdm.jd.com/ware/categorySelectNew?source=1"
OUT_DIR = HERE / "probe"

BROWSER_CONFIG = {
    "type": "sincerely",
    "executablePath": r"C:\Users\hwj\AppData\Local\Chromium\Application\chrome.exe",
    "profileDir": r"D:\rpa-work\browser-profiles\jd-shop-01",
    "headless": False,
    "keepOpen": True,
}

# 读第 N 列的所有类目名
# 注意：run_js 期望「函数体 + return」，参数通过 arguments[0] 取
COLUMN_JS = """
const index = arguments[0];
const column = document.querySelectorAll(
  '.vc-category-select__content > .vc-category-column')[index - 1];
if (!column) return [];
return [...column.querySelectorAll('.vc-category-column__name')]
  .map(n => n.textContent.trim()).filter(Boolean);
"""

# 点击第 N 列的指定类目。用与 COLUMN_JS 完全相同的选择器，
# 避免 XPath 索引与 querySelectorAll 不一致导致点错/点不到。
CLICK_ITEM_JS = """
const index = arguments[0];
const name = arguments[1];
const column = document.querySelectorAll(
  '.vc-category-select__content > .vc-category-column')[index - 1];
if (!column) return 'no-column';
const items = [...column.querySelectorAll('.vc-category-column__name')];
const target = items.find(n => n.textContent.trim() === name);
if (!target) return 'not-found: ' + items.slice(0, 8).map(n => n.textContent.trim()).join(' | ');
target.click();
return 'ok';
"""

# 抓编辑页表单项：名称 / 是否必填 / 控件类型 / 所属分组
# 依据 probe_dom.py 的侦查结果，京东新版表单有三套结构：
#   ① .jd-form-item.is-required   —— 主表单（商品标题、品牌、京东价…）
#   ② .is-required-star            —— 动态属性组件标题（如「电源方式」）
#   ③ .rcd-form-item / <label>     —— 旧版兼容
# 注意：run_js 期望「函数体 + return」，不是箭头函数表达式
#
# 共用工具：可见性判断 + 浮层定位 + 选项收集。必须独立成 KIT_JS 并在
# SNAPSHOT_JS / DIFF_JS / probeDropdown 之前先执行注入到 window 上：
# run_js 每次都是新的执行上下文，函数定义不会跨调用保留，
# 且诊断模式（--probe-enum）根本不执行 FIELD_JS，kit 会取不到。
KIT_JS = """
window.__probeKit = {
  // 可见性判断。光看 getBoundingClientRect 不够：京东页面到处是
  // jd-tooltip 的常驻容器，它们有尺寸但 opacity:0 / visibility:hidden，
  // 会被误判成可见而进快照，导致点击后 diff 不到真正展开的浮层
  // （实测：no-added，同时页面上有 224 个「可见」浮层）。
  visible: (n) => {
    const r = n.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return false;
    const s = getComputedStyle(n);
    if (s.visibility === 'hidden' || s.display === 'none') return false;
    // opacity 可能处于淡入动画中间态，>0.01 即认为可见
    if (parseFloat(s.opacity || '1') <= 0.01) return false;
    return true;
  },
  // 全量快照 body 下所有可见元素：不预设标签/类名，靠 diff 区分固有与新增
  all: () => [...document.querySelectorAll('body *')].filter(window.__probeKit.visible),
  // 把一组节点规整成选项文本：取最深节点，再按父级分组合并。
  // 按父级分组是为了应对「品牌名[编号]」与「-公司名」拆成两个兄弟 span。
  toTexts: (nodes) => {
    const deep = nodes.filter(n => !nodes.some(m => m !== n && n.contains(m)));
    const groups = new Map();
    deep.forEach(n => {
      const p = n.parentElement;
      if (!p) return;
      if (!groups.has(p)) groups.set(p, []);
      groups.get(p).push(n);
    });
    const out = [];
    groups.forEach(list => {
      const t = list.map(n => (n.textContent || '').trim())
                   .join(' ').replace(/\\s+/g, ' ').trim();
      if (t && t.length <= 60 && !out.includes(t)) out.push(t);
    });
    return out;
  },
  // 相对 before 快照的增量节点 → 选项文本。
  // 刻意不做「容器定位」：点击后页面多处会重渲染（tooltip、属性填写率等），
  // 任何按祖先投票/公共祖先的做法都会退化到 body（实测两次都退化了），
  // 而 harvest(body) 会收到整页文本。只对增量节点分组天然规避这点。
  harvestDelta: (before) => window.__probeKit.toTexts(
    window.__probeKit.all().filter(n => !before.has(n))),
  // 从增量节点的祖先里找滚动容器（容器点击前已存在，不会是增量节点）。
  // 排除 body/html：页面自身也可滚动，选中它会滚整个页面而非浮层。
  findScroller: (nodes) => {
    for (const n of nodes) {
      let p = n.parentElement;
      while (p && p !== document.body && p !== document.documentElement) {
        if (p.scrollHeight > p.clientHeight + 20) return p;
        p = p.parentElement;
      }
    }
    return null;
  },
  // 动态属性的控件定位。三级策略依次尝试：
  //   ① 独占容器：从标题向上找第一个「只含一个控件」的容器（最精确）
  //   ② 同一行：与标题垂直距离最近、且在其右侧的控件（表单水平布局）
  //   ③ DOM 顺序：标题之后最近的控件（兜底）
  // 只用 ③ 会失败：实测「国产/进口」「功效」「闪光次数」全部定位到
  // 第一个字段的控件上，采到的是电加热/电源方式的选项。
  ctrlForTitle: (titleEl) => {
    if (!titleEl) return null;
    const SEL = 'input, textarea, select, [class*="select"], [class*="upload"]';

    // ① 独占容器
    let p = titleEl.parentElement;
    while (p && p !== document.body) {
      const ctrls = [...p.querySelectorAll(SEL)];
      if (ctrls.length === 1) return ctrls[0];
      if (ctrls.length > 1) break;      // 已跨到其他字段，停
      p = p.parentElement;
    }

    // ② 同一行（标题在左、控件在右）
    const tr = titleEl.getBoundingClientRect();
    let best = null, bestScore = Infinity;
    for (const c of document.querySelectorAll(SEL)) {
      const cr = c.getBoundingClientRect();
      if (cr.width <= 0 || cr.height <= 0) continue;
      if (cr.left < tr.left - 20) continue;        // 在标题左侧，排除
      const dy = Math.abs(cr.top - tr.top);
      if (dy > 60) continue;                       // 不是同一行
      const score = dy + Math.max(0, cr.left - tr.right) * 0.1;
      if (score < bestScore) { bestScore = score; best = c; }
    }
    if (best) return best;

    // ③ DOM 顺序兜底
    let after = null;
    for (const c of document.querySelectorAll(SEL)) {
      if (!(titleEl.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_FOLLOWING)) continue;
      if (!after || (after.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_PRECEDING)) after = c;
    }
    return after;
  },
};
return true;
"""

FIELD_JS = """
const root = document.querySelector('.content-box') || document.body;
const items = [];
const pending = [];     // 下拉类控件：{item, ctrl}，留到字段遍历完后统一点开
// label -> 是否必填。同一个字段可能被多个策略命中（如「京东价(元)」既在
// 主表单区无星号出现，又在 SKU 表头以「*京东价(元)」出现），后命中的带星号
// 版本必须能升级前面那个非必填记录，否则必填会被漏掉。
const seen = new Map();
const clean = (s) => (s || '').replace(/\\s+/g, ' ').trim()
  .replace(/^\\s*\\*\\s*/, '')      // 去开头星号（如「* 主图」）
  .replace(/\\s*\\*\\s*$/, '');     // 去末尾星号（如「商品标题 *」）

const describe = (ctrl) => {
  if (!ctrl) return '';
  const tag = ctrl.tagName.toLowerCase();
  const cls = (ctrl.className || '').toString();
  if (tag === 'input') {
    if (/file/i.test(ctrl.type || '')) return 'file';
    // 京东自研下拉（adv-select / jd-select-v2）内部是 combobox 搜索框，
    // 带 listbox 语义或只读；商品标题这类普通输入框没有这些特征。
    // 不能看 class——「商品标题」的 input class 里也含 select/combobox 字样，
    // 会被误判（实测采到「类目攻略」tooltip）。
    if (ctrl.getAttribute('aria-haspopup') === 'listbox'
        || ctrl.getAttribute('aria-autocomplete') === 'list'
        || ctrl.readOnly === true) return 'dropdown';
    return 'input';
  }
  if (tag === 'select') return 'select';
  if (tag === 'textarea') return 'textarea';
  // 容器类名只认京东自研下拉的专有类（adv-select / jd-select / vc-select）。
  // 不能用泛泛的 /select/——「商品标题」的容器 class 里也含 select，
  // 会被误判成下拉并点出 tooltip（实测采到「类目攻略」）。
  if (/adv-select|jd-select|vc-select|dropdown|picker/i.test(cls)) return 'dropdown';
  if (/upload/i.test(cls)) return 'upload';
  if (/switch|checkbox|radio/i.test(cls)) return 'choice';
  return tag;
};

// 选控件：优先原生 input/textarea/select，找不到再退到自定义容器。
// 不能一上来就用 [class*="select"]——「商品标题」这类输入框的容器 class
// 里也含 select，会被误判成下拉并采到假选项（实测「商品标题: 2 项」）。
const pickCtrl = (scope) => {
  if (!scope) return null;
  return scope.querySelector('input, textarea, select')
      || scope.querySelector('[class*="select"], [class*="upload"]');
};

// 点击控件的多种尝试（仅诊断用）。生产路径不走这里——JS 合成点击会被
// 京东自研组件忽略，改用 Python 侧 page.ele().click() 真实鼠标事件。
const openDropdown = (ctrl) => {
  const opts = {bubbles: true, cancelable: true, view: window};
  try { ctrl.click(); } catch (e) {}
  try {
    ctrl.dispatchEvent(new MouseEvent('mousedown', opts));
    ctrl.dispatchEvent(new MouseEvent('mouseup', opts));
    ctrl.dispatchEvent(new MouseEvent('click', opts));
  } catch (e) {}
  // 有些组件要点容器内的箭头/suffix 图标才展开
  try {
    const host = ctrl.closest('[class*="select"],[class*="form-item"]') || ctrl.parentElement;
    if (host) {
      const arrow = host.querySelector('[class*="suffix"],[class*="arrow"],[class*="icon"],.iconfont');
      if (arrow && arrow !== ctrl) {
        arrow.dispatchEvent(new MouseEvent('mousedown', opts));
        arrow.dispatchEvent(new MouseEvent('mouseup', opts));
        arrow.dispatchEvent(new MouseEvent('click', opts));
      }
    }
  } catch (e) {}
};

// 排查用：点开控件后返回新增浮层的结构信息（标签/类名/前几个选项文本），
// 以及点击前后的可见元素数量、控件自身 HTML。
// 当 options 为空或可疑时调用它，即可判断是：
//   addedCount=0 且 beforeCount≈afterCount → 点击没生效（控件选错/被遮罩挡）
//   addedCount=0 但可见数暴增             → 浮层在 Shadow DOM 里，querySelectorAll 抓不到
//   texts 是页面固有文本                   → diff 之外的噪音源
const probeDropdown = (ctrl) => {
  if (!ctrl) return null;
  try {
    const kit = window.__probeKit;
    const before = new Set(kit.all());
    const beforeCount = before.size;
    const bodyChildrenBefore = document.body.children.length;
    openDropdown(ctrl);
    let added = [];
    const start = Date.now();
    while (Date.now() - start < 1500) {
      added = kit.all().filter(n => !before.has(n));
      if (added.length) break;
    }
    const afterCount = kit.all().length;
    added = added.filter(n => !added.some(m => m !== n && n.contains(m)));
    ctrl.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
    document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
    return {
      ctrlTag: ctrl.tagName.toLowerCase(),
      ctrlClass: (ctrl.className || '').toString().slice(0, 100),
      ctrlHtml: ctrl.outerHTML.slice(0, 300),
      beforeCount: beforeCount,
      afterCount: afterCount,
      bodyChildrenBefore: bodyChildrenBefore,
      bodyChildrenAfter: document.body.children.length,
      addedCount: added.length,
      tags: [...new Set(added.map(n => n.tagName.toLowerCase()))].slice(0, 8),
      classes: [...new Set(added.map(n => (n.className || '').toString().split(/\\s+/)[0]))]
                .filter(Boolean).slice(0, 8),
      // 不截断到 12 了：这里就是要看浮层一屏到底渲染了多少选项，
      // 用来判断是否虚拟滚动（数量远小于预期即是）。
      // 用 harvestDelta 而不是 harvest(容器)——容器定位必然退化。
      texts: kit.harvestDelta(before).slice(0, 60),
    };
  } catch (e) {
    return {error: String(e)};
  }
};

const push = (text, required, ctrl, group) => {
  const raw = (text || '').trim();
  const label = clean(raw);
  if (!label || label.length > 40) return;
  // 文本里的星号同样是必填标记：SKU 表头「*京东价(元)」、上传区「* 主图」都靠它
  const starRequired = /^\\*/.test(raw) || /\\*\\s*$/.test(raw) || /(^|\\s)\\*(\\s|$)/.test(raw);
  const isRequired = !!required || starRequired;

  if (seen.has(label)) {
    // 已收录：仅当本次命中是必填、而之前记为非必填时才升级
    if (isRequired && !seen.get(label)) {
      const target = items.find(it => it.label === label);
      if (target) {
        target.required = true;
        if (group && group !== 'form') target.group = group;
      }
      seen.set(label, true);
    }
    return;
  }
  seen.set(label, isRequired);
  const item = {
    label: label,
    required: isRequired,
    control: describe(ctrl),
    group: group,
  };
  items.push(item);
  // 下拉类控件留到第二轮统一点开取枚举：在第一轮遍历中点击会污染 DOM，
  // 导致后续 querySelectorAll 拿到失效节点
  if (ctrl && ['select', 'dropdown', 'choice'].includes(item.control)) {
    pending.push({item, ctrl});
  }
};

// ① 新版主表单：.jd-form-item（必填看容器 class is-required）
root.querySelectorAll('.jd-form-item').forEach(item => {
  const labelEl = item.querySelector('.jd-form-item__label');
  if (!labelEl) return;
  const ctrl = pickCtrl(item);
  push(labelEl.textContent,
       item.classList.contains('is-required') || !!item.querySelector('[required="true"]'),
       ctrl, 'form');
});

// ② 动态属性组件：标题带 is-required-star（侦查命中 8 处）
//    类别、国产/进口、适用人群这些必填属性都在这里，必须给它们找到控件，
//    否则 ctrl 为 null 进不了 pending，枚举值采集会整个漏掉这批字段。
//    控件定位用 kit.ctrlForTitle 的三级策略（见 KIT_JS）——
//    只用 DOM 顺序会把三个属性全定位到第一个字段的控件上。
root.querySelectorAll('.is-required-star').forEach(el => {
  push(el.textContent, true, window.__probeKit.ctrlForTitle(el), 'dynamic');
});

// ③ 旧版兼容：.rcd-form-item / .shop-form-item
root.querySelectorAll('.rcd-form-item, .shop-form-item').forEach(item => {
  const labelEl = item.querySelector('label, [class*="label"]');
  if (!labelEl) return;
  const ctrl = pickCtrl(item);
  push(labelEl.textContent,
       item.classList.contains('is-required') || !!item.querySelector('[required="true"]'),
       ctrl, 'form');
});

// ④ 兜底：裸 <label>（前三种都没覆盖到时）
root.querySelectorAll('label').forEach(label => {
  const container = label.closest('[class*="form-item"],[class*="item"]') || label.parentElement;
  const ctrl = container
    ? pickCtrl(container)
    : null;
  push(label.textContent,
       container && (container.classList.contains('is-required')
                     || !!container.querySelector('[required="true"]')),
       ctrl, 'form');
});

// ⑤ SKU 表格表头：.custom-header（字段名在 .custom-header__title-text），
//    必填看 sku-table__header-require。侦查发现它有两种位置：
//      A. 在祖先 <th> 上（京东价、库存、SKU属性、健康标品）→ 用 closest
//      B. 在后代 <span class="sku-table__header-require">*</span> 里（启用状态）→ 用 querySelector
//    所以两种都要查。
//    注意：这里用 document 而不是 root —— SKU 表格不在 .content-box 内，
//    用 root 会整个表格都抓不到。
document.querySelectorAll('.custom-header').forEach(el => {
  const titleEl = el.querySelector('.custom-header__title-text');
  if (!titleEl) return;                       // 无标题元素则跳过，避免抓到容器噪音
  const required = !!el.closest('.sku-table__header-require')
    || !!el.querySelector('.sku-table__header-require');
  push(titleEl.textContent, required, null, 'sku');
});

// ⑥ 兜底 A：带星号的叶子短文本（星号与字段名在同一个元素里）
root.querySelectorAll('.content-box *').forEach(el => {
  if (el.children.length > 0) return;                    // 只取叶子元素
  const t = (el.textContent || '').trim();
  if (!t || t.length > 20) return;                       // 短文本才算字段名
  if (!/^\\*/.test(t) && !/\\*\\s*$/.test(t)) return;     // 必须带星号
  push(t, true, null, 'upload');
});

// ⑥ 兜底 B：星号与字段名分离（如上传区「⊕ * 主图」，星号是独立元素）
root.querySelectorAll('.content-box *').forEach(el => {
  if (el.children.length > 0) return;
  if ((el.textContent || '').trim() !== '*') return;     // 只处理纯星号叶子
  const parent = el.parentElement;
  if (!parent) return;
  // 取星号所在容器的文本，去掉星号与图标符号，剩下的短文本即字段名
  const scope = parent.parentElement || parent;
  const name = (scope.textContent || '')
    .replace(/\\*/g, '')
    .replace(/[⊕+＋⊙]/g, '')
    .replace(/\\s+/g, ' ')
    .trim();
  if (!name || name.length > 20) return;
  push('* ' + name, true, null, 'upload');
});

// 下拉控件只打标记、不在这里点击。
// 原因：JS dispatchEvent 的合成点击会被京东自研组件（adv-select / vc-select）
// 完全忽略，实测 addedCount 恒为 0。改用 DrissionPage 的 page.ele().click()
// 走 CDP 真实鼠标事件，由 Python 侧逐个点开后再调 READ_JS 读取。
// 这样「点击前快照 → 真实点击 → diff」三步才能配合上。
pending.forEach(({item, ctrl}, i) => {
  ctrl.setAttribute('data-enum-idx', String(i));
  item.enumIdx = i;
});

return items;
"""

# 标签里混入的 UI 噪音（按钮/编辑器切换/表头等），不是表单字段
UI_NOISE = (
    "预览", "快速定位表头", "图文编辑推荐", "代码编辑", "高级编辑",
    "设置运费模版预览", "展开", "收起", "重置", "我知道了", "请选择", "搜索",
)

# 提交后页面可能抛校验错误的位置
ERROR_SELECTORS = (
    ".rcd-form-item-message",
    "[class*='form-item'][class*='error']",
    "[class*='error-message']",
    "[class*='validate']",
    ".el-form-item__error",
)


def log(msg):
    print(f"[probe] {msg}", flush=True)


def switch_to_normal_publish(page):
    """新版发品页默认落在「智能发品」，需切「普通发品」才渲染类目选择组件。"""
    tab = page.ele('xpath://*[normalize-space(text())="普通发品"]', timeout=3)
    if tab:
        try:
            tab.click()
            time.sleep(1)
        except Exception as exc:  # noqa: BLE001
            log(f"切换普通发品失败（继续尝试）: {exc}")


def read_column(page, index):
    try:
        return page.run_js(COLUMN_JS, index) or []
    except Exception as exc:  # noqa: BLE001
        log(f"读取第 {index} 列失败: {exc}")
        return []


def click_level(page, index, name, next_index=None):
    """点击第 N 列的类目。

    传入 next_index 时，点击后等下一列就绪：
      - 下一列之前为空 → 该分类很可能就是叶子，只短暂等待（不会出现下一列），
        避免白等满超时（否则每个叶子都要空等 8 秒）
      - 下一列之前有内容 → 页面在刷新，等到内容变化
    用轮询替代固定 sleep，类目页通常 0.3~0.5 秒就绪。
    """
    names = read_column(page, index)
    if name not in names:
        raise RuntimeError(f"第 {index} 列未找到类目「{name}」，实际前 10 个：{names[:10]}")
    # 用 JS 点击（与 read_column 同源选择器）；DrissionPage 的 ele() 找不到时
    # 返回 NoneElement 而非 None，`is None` 判断会失效，故不用它。
    before = read_column(page, next_index) if next_index else None
    result = page.run_js(CLICK_ITEM_JS, index, name)
    if result != "ok":
        raise RuntimeError(f"第 {index} 列类目「{name}」点击失败: {result}")
    if not next_index:
        time.sleep(0.3)                     # 末级点击后给页面一点反应时间
        return
    # 叶子分类不会出现下一列：之前为空时只短等，否则每个叶子都要白等满 8 秒
    limit = 5 if not before else 25
    for _ in range(limit):
        time.sleep(0.2)
        current = read_column(page, next_index)
        if current and current != before:
            return


def leave_edit_page(page, url):
    """离开编辑页导航到 url。

    关键：page.get() 成功就说明没有弹框，此时绝不调用 handle_alert ——
    DrissionPage 的 alert 探测在无弹框时会阻塞等待，每次白耗数秒。
    只有导航受阻（疑似弹框阻塞）时才处理，处理完再导航一次。
    """
    try:
        page.get(url)
        return
    except Exception as exc:  # noqa: BLE001
        log(f"导航异常，尝试处理弹框: {exc}")

    for _ in range(3):
        try:
            page.handle_alert(accept=True)
            time.sleep(0.5)
        except Exception:  # noqa: BLE001
            break

    try:
        page.get(url)
    except Exception as exc:  # noqa: BLE001
        log(f"二次导航仍失败: {exc}")


def ensure_category_page(page, prefix):
    """确保当前停留在类目页，且已点开到 prefix 对应路径。

    断点续跑跳过采集时，页面会停在上次的商品编辑页；而直接导航回类目页又会
    丢掉之前的点击状态（一级/二级展开全清空），导致下一列为空。所以重置之后
    必须按 prefix 重新点回去。
    """
    depth = len(prefix)
    # 已在类目页、且目标下一列已有内容 → 无需处理
    if page.ele(".vc-category-select__content", timeout=0.3) and read_column(page, depth + 1):
        return
    leave_edit_page(page, CATEGORY_URL)
    page.wait.load_start()
    time.sleep(1)
    switch_to_normal_publish(page)
    if not page.ele(".vc-category-select__content", timeout=8):
        raise RuntimeError("类目选择页未加载")
    # 重新点开到 prefix，恢复列状态
    for index, name in enumerate(prefix, 1):
        click_level(page, index, name, index + 1 if index < len(prefix) else None)


def iter_leaf_paths(page, prefix, max_depth=5, min_depth=3):
    """生成器：流式产出 prefix 下的「叶子」分类路径，找到一个 yield 一个。

    京东类目最多四五级，例如：
        医疗保健 > 保健器械 > 胰岛素注射用品 > 胰岛素针头
    必须选到叶子（没有下一级列）才能进入商品编辑页。用生成器是为了让调用方
    找到一个就采集一个，不必等整棵树枚举完（营养保健有 200+ 个叶子）。

    min_depth: 京东发品要求选到叶子，类目至少 3 级。读不到子列时重试几次，
               避免把一级/二级误判成叶子。

    注意：点击子节点会刷新右侧列，这是京东的正常行为，父列内容会保留，
    因此不需要回溯重点。
    """
    if len(prefix) >= max_depth:
        yield prefix
        return
    depth = len(prefix)
    children = read_column(page, depth + 1)
    # 读不到子列时重试：页面可能还没渲染完，避免把一级/二级误判为叶子
    retries = 0
    while not children and len(prefix) < min_depth and retries < 5:
        time.sleep(0.5)
        children = read_column(page, depth + 1)
        retries += 1
    if not children:
        if len(prefix) < min_depth:
            # 一级/二级读不到子列，说明页面没就绪，绝不能当叶子
            raise RuntimeError(
                f"类目列未加载: 第 {depth + 1} 列为空（当前路径 {' > '.join(prefix)}）")
        yield prefix                    # 没有下一列 → prefix 自己是叶子
        return
    for name in children:
        # 断点续跑跳过采集时页面可能停在编辑页，先确保回到类目页并恢复路径
        ensure_category_page(page, prefix)
        # 重置后列内容可能变化，重新确认该分类还在
        if name not in read_column(page, depth + 1):
            log(f"[跳过] 页面刷新后该类目已不存在: {' > '.join(prefix + [name])}")
            continue
        click_level(page, depth + 1, name, depth + 2)
        yield from iter_leaf_paths(page, prefix + [name], max_depth, min_depth)


def enter_edit_page(page, path):
    """打开类目页，逐级点到 path，再点下一步进入编辑页。"""
    # 必须先返回类目页：否则会停留在上一个分类的编辑页，后续点击全部错位
    leave_edit_page(page, CATEGORY_URL)
    page.wait.load_start()
    time.sleep(1.5)
    switch_to_normal_publish(page)
    if not page.ele(".vc-category-select__content", timeout=10):
        raise RuntimeError("类目选择页未加载")
    for index, name in enumerate(path, 1):
        click_level(page, index, name, index + 1 if index < len(path) else None)
    nxt = page.ele('xpath://button[contains(.,"下一步") or contains(.,"确定")'
                   ' or contains(.,"确认")]', timeout=10)
    if not nxt:                      # 注意：找不到时是 NoneElement，不是 None
        raise RuntimeError("未找到下一步按钮")
    nxt.click()
    if not page.ele(".content-box", timeout=30):
        raise RuntimeError("确认类目后未进入商品编辑页")
    # SKU 表格是异步懒加载：容器（.sku-table）先出现，表头（.custom-header）
    # 要晚几秒才渲染。诊断确认初始 customHeader=0，所以这里必须等到表头就绪，
    # 否则会整个漏掉 SKU 表格的必填字段（京东价、库存、SKU属性、健康标品、启用状态）。
    for _ in range(30):                       # 最多等 9 秒
        if page.ele(".custom-header", timeout=0.2):
            break
        time.sleep(0.3)
    time.sleep(1.0)          # 等动态表单渲染完


def collect_marked(page, click_enum=True):
    """抓页面标注的字段清单（已过滤 UI 噪音）。

    click_enum=True 时逐个点开自定义下拉读取可选项。两步走：
      1) FIELD_JS 只做字段收集 + 给下拉控件打 data-enum-idx 标记
         （不在 JS 里点击：合成事件会被京东自研组件忽略，实测全为 0）
      2) 这里用 page.ele().click() 走 CDP 真实鼠标事件点开，
         再调 DIFF_JS diff 出浮层并滚动收集全部选项
    原生 <select> 由 FIELD_JS 直接读 option，不参与点击。
    """
    # 运行时诊断：确认关键容器是否真的在页面里，便于定位抓不到字段的原因
    try:
        diag = page.run_js("""
return {
  contentBox: !!document.querySelector('.content-box'),
  customHeader: document.querySelectorAll('.custom-header').length,
  titleText: document.querySelectorAll('.custom-header__title-text').length,
  requireMark: document.querySelectorAll('.sku-table__header-require').length,
  jdFormItem: document.querySelectorAll('.jd-form-item').length,
  skuTable: document.querySelectorAll('#skuTable, .sku-table, .wares-publish-sku-table').length,
};
""")
        if diag:
            log(f"    [诊断] {diag}")
    except Exception as exc:  # noqa: BLE001
        log(f"    [诊断失败] {exc}")

    try:
        # FIELD_JS 的策略②要用 kit.ctrlForTitle 定位动态属性控件，必须先注入
        # （run_js 是独立执行上下文，不保留跨调用的定义）
        page.run_js(KIT_JS)
        raw = page.run_js(FIELD_JS) or []
    except Exception as exc:  # noqa: BLE001
        log(f"字段提取失败: {exc}")
        return []
    fields = [f for f in raw
              if f.get("label") and not any(n in f["label"] for n in UI_NOISE)]
    if click_enum:
        fields = fill_options(page, fields)
    return fields


def fill_options(page, fields):
    """用真实鼠标事件逐个点开下拉，diff + 滚动收集全部可选项。

    每个下拉的流程：快照 → page.ele().click()（CDP 真实事件）→ DIFF_JS。
    失败只影响该字段，不影响其他字段与后续流程。
    """
    targets = [f for f in fields if f.get("enumIdx") is not None]
    if not targets:
        return fields
    page.run_js(KIT_JS)          # 注入共用工具（run_js 不保留跨调用的定义）
    got = 0
    for f in targets:
        label = f["label"]
        try:
            # 每次重新定位：前一个下拉点开后页面会局部重渲染，
            # 预打的 data-enum-idx 随旧节点消失，必须按 label 现找
            state = page.run_js(LOCATE_JS.replace("__LABEL__", json.dumps(label)))
            if state == "invisible":
                # 不在视口就先滚进去再试一次；确实被隐藏（v-if false）才跳过
                scrolled = page.run_js(f"""
const c = document.querySelector('[data-enum-live="1"]');
if (!c) return false;
c.scrollIntoView({{block: 'center', inline: 'nearest'}});
return true;
""")
                # 滚一次可能不够（长页面 + 懒渲染），最多重试 3 次
                for _ in range(3):
                    if not scrolled:
                        break
                    time.sleep(0.5)
                    state = page.run_js(LOCATE_JS.replace("__LABEL__", json.dumps(label)))
                    if state == "ok":
                        break
                    scrolled = page.run_js("""
const c = document.querySelector('[data-enum-live="1"]');
if (!c) return false;
c.scrollIntoView({block: 'center', inline: 'nearest'});
return true;
""")
            if state != "ok":
                reason = {"invisible": "控件不可见（不在视口或被隐藏）",
                          "notfound": "控件未找到"}.get(state, state)
                log(f"    [枚举] {label}: {reason}，置空")
                f["options"] = []          # 明确写空：表示字段存在但采不到
                continue
            page.run_js(SNAPSHOT_JS)
            target = page.ele('css:[data-enum-live="1"]', timeout=2)
            if not target:
                log(f"    [枚举] {label}: 定位后仍取不到元素，置空")
                f["options"] = []
                continue
            target.click()
            time.sleep(0.5)
            diff = page.run_js(DIFF_JS) or {}
            opts = diff.get("options") or []
            if opts and looks_like_tooltip(opts):
                # 采到的是提示气泡而非选项：说明该字段被误判成下拉
                # （如「商品标题」点出「类目攻略 / 请先选择商品品牌」）
                log(f"    [枚举] {label}: 采到提示气泡而非选项，置空")
                f["options"] = []
            elif opts:
                f["options"] = opts
                got += 1
                # 直接把选项内容打进日志，便于当场核对；
                # 品牌这类上百项的只显示头部，完整列表在 JSON 的 options 里
                head = ", ".join(opts[:ENUM_PREVIEW])
                tail = f" ...（共 {len(opts)} 项）" if len(opts) > ENUM_PREVIEW else ""
                log(f"    [枚举] {label}: {diff.get('optionCount', len(opts))} 项"
                    f"（滚动 {diff.get('scrollRounds', 0)} 轮）→ {head}{tail}")
            else:
                log(f"    [枚举] {label}: 未取到（{diff.get('error', '无新增节点')}"
                    f"｜可见 {diff.get('visibleCount')} 个、浮层 {diff.get('openPopups')} 个），置空")
                f["options"] = []
        except Exception as exc:  # noqa: BLE001
            log(f"    [枚举] {label}: 异常 {exc}，置空")
            f["options"] = []
        finally:
            # 无论成败都关浮层，避免影响下一个字段的定位
            try:
                page.run_js(CLOSE_JS)
                time.sleep(0.2)
            except Exception:  # noqa: BLE001
                pass
    log(f"    枚举值: {got}/{len(targets)} 个下拉取到了可选项")
    return fields


# 选项文本长度上限（字符）。超过这个长度的基本是容器/段落文本被误收，
# 而不是真正的选项——品牌名带公司和编号也很少超过 60。
OPTION_TEXT_MAX = 60

# 日志里每个下拉最多打印多少个选项（品牌有上百项，全打会刷屏）。
# 完整列表始终写在 JSON 的 options 字段里。
ENUM_PREVIEW = 20

# 点开到提示气泡（而非选项浮层）时会采到这些文案，出现即判定为误采。
# 「商品标题」这类输入框被误判成下拉时，点出来的就是这类 tooltip。
TOOLTIP_TEXTS = ("类目攻略", "请先选择商品品牌", "暂无填写规则，正在补充中")


def looks_like_tooltip(options):
    """选项里混有提示气泡文案 → 说明点到的不是真下拉。"""
    return any(any(t in str(o) for t in TOOLTIP_TEXTS) for o in options or [])


def collect_by_submit(page, fields=None, click_enum=True):
    """点一次提交，用校验错误反推真正必填项；默认在确认弹窗取消，不发布。

    安全性：探测脚本不填任何字段值，必填项为空时页面校验必然失败，
    走不到「确认发布」那一步，因此不会真的发布商品。
    """
    fields = fields if fields is not None else collect_marked(page, click_enum)
    submit = page.ele('xpath://button[contains(.,"提交并上架")]', timeout=10)
    if not submit:                   # 注意：找不到时是 NoneElement，不是 None
        return fields, ["未找到「提交并上架」按钮"], False
    submit.click()
    time.sleep(2.5)

    errors = []
    for sel in ERROR_SELECTORS:
        try:
            for el in page.eles("css:" + sel):
                text = (el.text or "").strip()
                if text and len(text) < 120 and text not in errors:
                    errors.append(text)
        except Exception:  # noqa: BLE001
            continue

    published = False
    confirm = page.ele('xpath://button[contains(.,"直接发布") or contains(.,"发布商品")]',
                       timeout=3)
    if confirm:
        cancel = page.ele('xpath://button[contains(.,"取消")]', timeout=2)
        if cancel:
            cancel.click()
            log("已在确认弹窗点取消，未真正发布")
        else:
            log("警告：确认弹窗没有取消按钮，请手动处理！")
    return fields, errors, published


def load_existing(out_path):
    """读取已有结果，支持断点续跑：已成功采集过的分类直接跳过。

    优先读 JSON（结构化、无损）；JSON 缺失或损坏时回退读 Excel，
    这样即使只留下表格也能接着跑，不会重复采集。
    """
    if out_path.exists():
        try:
            data = json.loads(out_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:  # noqa: BLE001
            pass

    excel_path = out_path.with_suffix(".xlsx")
    if excel_path.exists():
        try:
            from openpyxl import load_workbook
            workbook = load_workbook(excel_path, read_only=True, data_only=True)
            sheet = workbook.active
            rows = iter(sheet.values)
            headers = [str(v) if v is not None else "" for v in next(rows)]
            column = {name: headers.index(name)
                      for name in ("类目", "字段", "必填", "控件", "分组", "备注")
                      if name in headers}

            def cell(values, name):
                index = column.get(name)
                if index is None or index >= len(values):
                    return None
                return values[index]

            restored = {}
            for values in rows:
                if not values or not any(v not in (None, "") for v in values):
                    continue
                cat = cell(values, "类目")
                if not cat:
                    continue
                cat = str(cat)
                note = cell(values, "备注")
                if note:
                    restored.setdefault(cat, {"error": str(note)})
                    continue
                label = cell(values, "字段")
                if not label:
                    continue
                entry = restored.setdefault(cat, {"fields": []})
                if "fields" not in entry:
                    continue
                if cell(values, "必填") == "提交校验":
                    entry.setdefault("submitErrors", []).append(str(label))
                    continue
                entry["fields"].append({
                    "label": str(label),
                    "required": cell(values, "必填") == "是",
                    "control": str(cell(values, "控件") or ""),
                    "group": str(cell(values, "分组") or ""),
                    "options": str(cell(values, "可选项") or ""),
                })
            workbook.close()
            restored = {k: v for k, v in restored.items()
                        if v.get("fields") or v.get("error")}
            if restored:
                log(f"JSON 缺失，已从 Excel 恢复 {len(restored)} 个分类的已有结果")
            return restored
        except Exception as exc:  # noqa: BLE001
            log(f"读取 Excel 失败: {exc}")
    return {}



def to_excel(results, out_path):
    """把结果写成矩阵式 Excel：一行一个分类，字段作列，必填标红。

    两个工作表：
      必填矩阵 —— 一行一个分类，字段作列；「必填」浅红填充+深红加粗，
                  「必填*」是仅提交校验才发现（页面没标星），用琥珀色区分。
      字段明细 —— 一行一个字段（扁平格式），便于筛选与程序处理。
    用 openpyxl，与项目其他模块一致，不引入 pandas。
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    red_fill = PatternFill(start_color="FFFFC7CE", end_color="FFFFC7CE", fill_type="solid")
    red_font = Font(color="FF9C0006", bold=True)
    amber_fill = PatternFill(start_color="FFFFE699", end_color="FFFFE699", fill_type="solid")
    amber_font = Font(color="FF9C6500", bold=True)

    # 字段并集，出现次数多的排前面
    counter = {}
    for entry in results.values():
        for f in entry.get("fields", []):
            label = f.get("label", "")
            if label:
                counter[label] = counter.get(label, 0) + 1
    columns = sorted(counter, key=lambda x: (-counter[x], x))

    workbook = Workbook()

    # Sheet1：必填矩阵
    sheet = workbook.active
    sheet.title = "必填矩阵"
    sheet.append(["类目"] + columns + ["提交校验提示"])
    for cat, entry in results.items():
        submit_errors = entry.get("submitErrors") or []
        if "error" in entry:
            sheet.append([cat, entry.get("error", "")] + [""] * len(columns)
                         + ["; ".join(submit_errors)])
            continue
        lookup = {f["label"]: f for f in entry["fields"] if f.get("label")}
        row = [cat]
        for col in columns:
            field = lookup.get(col)
            if field is None:
                row.append("")               # 该分类没有这个字段
            elif field.get("required"):
                row.append("必填")
            elif any(col in str(e) for e in submit_errors):
                row.append("必填*")           # 页面没标星，但提交校验卡它
            else:
                row.append("选填")
        row.append("; ".join(submit_errors))
        sheet.append(row)
    for r in range(2, sheet.max_row + 1):
        for c in range(2, len(columns) + 2):
            cell = sheet.cell(row=r, column=c)
            if cell.value == "必填":
                cell.fill, cell.font = red_fill, red_font
            elif cell.value == "必填*":
                cell.fill, cell.font = amber_fill, amber_font
    sheet.freeze_panes = "B2"                 # 锁定类目列与表头行
    sheet.column_dimensions["A"].width = 48
    for c in range(2, len(columns) + 3):
        sheet.column_dimensions[get_column_letter(c)].width = 11

    # Sheet2：字段明细（扁平，便于筛选）
    detail = workbook.create_sheet("字段明细")
    detail.append(["类目", "字段", "必填", "控件", "分组", "可选项", "备注"])
    for cat, entry in results.items():
        if "error" in entry:
            detail.append([cat, "", "", "", "", "", entry.get("error", "")])
            continue
        for f in entry.get("fields", []):
            detail.append([
                cat,
                f.get("label", ""),
                "是" if f.get("required") else "否",
                f.get("control", ""),
                f.get("group", ""),
                " | ".join(f.get("options") or []),
                "",
            ])
        for err in entry.get("submitErrors", []):
            detail.append([cat, err, "提交校验", "", "", "", ""])
    detail.freeze_panes = "A2"
    detail.column_dimensions["A"].width = 48
    detail.column_dimensions["B"].width = 22
    detail.column_dimensions["F"].width = 60

    workbook.save(out_path)
    log(f"已输出 Excel（{len(columns)} 个字段列）: {out_path}")



def flush_json(results, out_path):
    """只写 JSON（几毫秒）。

    每采完一个分类调用一次：中途中断不丢已采结果，
    同时也是断点续跑（load_existing）的数据源。
    Excel 不在这里写，统一在采集结束后输出，避免反复全量重写拖慢流程。
    """
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


# 诊断用 JS：给目标字段的控件打标记，并回传控件自身与容器结构。
# 之所以打标记再用 page.ele 定位：DrissionPage 的 click() 走 CDP 真实鼠标
# 事件，而 JS dispatchEvent 的合成事件会被 vc-select 之类的框架直接忽略。
MARK_JS = """
const label = __LABEL__;
const norm = s => (s || '').replace(/^\\s*\\*\\s*/, '').replace(/\\s*\\*\\s*$/, '').trim();

// ① 主表单：.jd-form-item
const items = [...document.querySelectorAll('.jd-form-item')];
const hit = items.find(it => {
  const el = it.querySelector('.jd-form-item__label');
  return el && norm(el.textContent) === label;
});
// ② 动态属性：.is-required-star（类别、国产/进口、适用人群在这里）
const dyn = hit ? null : [...document.querySelectorAll('.is-required-star')]
  .find(el => norm(el.textContent) === label);

if (!hit && !dyn) return {found: false, labels: items.map(it => {
  const el = it.querySelector('.jd-form-item__label');
  return el ? (el.textContent || '').trim() : '';
}).filter(Boolean).slice(0, 60)};

// 动态属性的控件不能按容器找：三个属性同在大容器内，容器 querySelector
// 会永远返回第一个（「类别」）。改用 kit.ctrlForTitle 的三级定位。
const ctrl = hit
  ? hit.querySelector('input, textarea, select, [class*="select"], [class*="upload"]')
  : window.__probeKit.ctrlForTitle(dyn);
if (!ctrl) return {found: false, reason: 'no-ctrl',
                   dynHtml: dyn ? dyn.outerHTML.slice(0, 600) : ''};
// 点击目标用最外层下拉容器，与 LOCATE_JS 保持一致
const clickTarget = ctrl.closest(
  '.adv-select, .jd-select-v2, [class*="dropdown"], [class*="picker"]') || ctrl;
clickTarget.classList.add('__probe_target__');
const host = clickTarget.closest('[class*="select"],[class*="picker"],[class*="form-item"]')
           || clickTarget.parentElement;
return {found: true,
        fromDynamic: !hit,
        ctrlTag: ctrl.tagName.toLowerCase(),
        ctrlClass: (ctrl.className || '').toString().slice(0, 120),
        ctrlHtml: ctrl.outerHTML.slice(0, 300),
        hostTag: host ? host.tagName.toLowerCase() : '',
        hostClass: host ? (host.className || '').toString().slice(0, 120) : '',
        hostHtml: host ? host.outerHTML.slice(0, 500) : ''};
"""

# 按 label 实时定位下拉控件并打标记。返回 'ok' / 'invisible' / 'notfound'。
#
# 为什么每次都要重新定位：点开前一个下拉后页面会局部重渲染（Vue 替换节点），
# FIELD_JS 里预先打好的 data-enum-idx 会随旧节点一起消失，
# 于是后续控件全部「已不在 DOM」连锁失败（实测：商品支付时效/质保期/销售单位）。
LOCATE_JS = """
const label = __LABEL__;
const norm = s => (s || '').replace(/^\\s*\\*\\s*/, '').replace(/\\s*\\*\\s*$/, '').trim();

// ① 主表单：.jd-form-item
const containers = [...document.querySelectorAll(
  '.jd-form-item, .rcd-form-item, .shop-form-item, [class*="form-item"]')];
let hit = containers.find(c => {
  const el = c.querySelector('.jd-form-item__label, label, [class*="label"]');
  return el && norm(el.textContent) === label;
});
// ② 动态属性：.is-required-star（类别、国产/进口、适用人群在这里）。
//    控件不能按容器找——三个属性同在大容器内，容器 querySelector 会永远
//    返回第一个（「类别」）。改用 kit.ctrlForTitle 的三级定位。
let dyn = null;
if (!hit) {
  dyn = [...document.querySelectorAll('.is-required-star')]
    .find(el => norm(el.textContent) === label);
}
let ctrl = null;
if (hit) {
  ctrl = hit.querySelector('input, textarea, select')
      || hit.querySelector('[class*="select"], [class*="upload"]');
} else if (dyn) {
  ctrl = window.__probeKit.ctrlForTitle(dyn);
}
if (!ctrl) return 'notfound';
// 标记打在「最外层下拉容器」上而不是 input 本身：京东的 adv-select 里
// input 是 combobox 搜索框，点它有时不展开，点外层容器更可靠。
const clickTarget = ctrl.closest(
  '.adv-select, .jd-select-v2, [class*="dropdown"], [class*="picker"]') || ctrl;
// 必须先清掉上一个字段的标记：page.ele('css:[data-enum-live="1"]') 取的是
// 第一个匹配，若旧标记残留，每个字段点的都是最靠上那个控件
// （实测：13 个下拉全点在「商品标题」上，只有它能 diff 到 tooltip）。
document.querySelectorAll('[data-enum-live]').forEach(
  n => n.removeAttribute('data-enum-live'));
clickTarget.setAttribute('data-enum-live', '1');
// 先打标记再判断可见性：Python 侧的 scrollIntoView 依赖这个标记，
// 若 invisible 时提前 return 就不打标记，滚动逻辑会因找不到元素而空转，
// 导致视口外的控件（质保期、销售单位）永远采不到。
const r = clickTarget.getBoundingClientRect();
if (r.width <= 0 || r.height <= 0) return 'invisible';
return 'ok';
"""

# 点击前的可见元素快照（存 window 上，供点击后 diff）
SNAPSHOT_JS = """
const kit = window.__probeKit;
window.__probeBefore = new Set(kit.all());
return {visibleCount: window.__probeBefore.size, bodyChildren: document.body.children.length};
"""

# 点击后读取浮层选项。关键在「虚拟滚动」：京东远程搜索下拉（adv-select）
# 只渲染视口附近选项，滚出视口即从 DOM 移除，所以必须边滚边收集，
# 滚到数量不再增长才停。单次 run_js 内忙等渲染，避免多次往返。
#
# 必须先等：远程搜索下拉（品牌）的选项是点击后异步请求回来的，
# 一次 diff 不到就放弃会导致品牌这类字段全部 no-added。
DIFF_JS = """
const kit = window.__probeKit;
const before = window.__probeBefore;
if (!before) return {error: 'no-snapshot', options: []};
const delta = () => kit.all().filter(n => !before.has(n));

// 等浮层渲染，最多 2 秒（远程搜索下拉走接口，比本地选项慢）
let added0 = [];
{
  const deadline = Date.now() + 2000;
  while (Date.now() < deadline) {
    added0 = delta();
    if (added0.length) break;
    const t0 = Date.now();
    while (Date.now() - t0 < 100) {}
  }
}
if (!added0.length) return {error: 'no-added', options: [], visibleCount: kit.all().length,
                            // 供排查：注意 openPopups 也按 kit.visible 过滤，
                            // 未过滤时页面固有的隐藏 tooltip 会有两百多个，数字无意义
                            bodyChildren: document.body.children.length,
                            openPopups: [...document.querySelectorAll(
                              '[class*="select-dropdown"],[class*="dropdown__list"],'
                              + '[class*="popper"],[role="listbox"]')]
                              .filter(kit.visible).length};

// 只对增量节点收集，不做容器定位（容器定位实测必然退化到 body）
const result = new Set(kit.harvestDelta(before));

// 虚拟滚动：滚出视口的选项会从 DOM 移除，所以每轮都重新 diff，
// 已收集的文本留在 Set 里，不会因节点被删而丢失。
const scroller = kit.findScroller(added0);
let rounds = 0;
let last = -1;
const deadline = Date.now() + 8000;      // 单个下拉最多滚 8 秒
while (scroller && Date.now() < deadline) {
  scroller.scrollTop = scroller.scrollHeight;
  rounds++;
  const t0 = Date.now();
  while (Date.now() - t0 < 120) {}       // 忙等虚拟滚动渲染下一屏
  kit.harvestDelta(before).forEach(t => result.add(t));
  if (result.size === last) break;       // 不再增长即滚完
  last = result.size;
}
return {options: [...result].slice(0, 1000),
        optionCount: result.size,
        scrollRounds: rounds,
        hasScroller: !!scroller,
        // 增量节点数：远大于选项数说明这批增量里混了非选项内容
        addedCount: added0.length};
"""

# 关闭浮层，恢复页面状态
CLOSE_JS = """
document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
const ae = document.activeElement;
if (ae && ae.blur) ae.blur();
return true;
"""


def run_probe_enum(field_label):
    """诊断模式：进入编辑页，用真实鼠标点击目标字段，diff 出浮层结构。

    用法：python probe_required_fields.py --probe-enum 品牌
    关键点：点击用 page.ele().click()（CDP 真实鼠标事件），
    之前用 JS dispatchEvent 全部无效，这就是 0/67 的根因。
    """
    log(f"[诊断] 目标字段: {field_label}")

    with browser.open(BROWSER_CONFIG) as session:
        page = session.page
        page.get(CATEGORY_URL)
        page.wait.load_start()
        time.sleep(1.5)
        switch_to_normal_publish(page)
        if not page.ele(".vc-category-select__content", timeout=10):
            raise SystemExit("类目选择页未加载，请检查登录状态")

        root = ["医疗保健", "保健器械"]
        for index, name in enumerate(root, 1):
            click_level(page, index, name, index + 1)
        log("[诊断] 正在寻找叶子类目并进入编辑页...")
        try:
            for path in iter_leaf_paths(page, root):
                log(f"[诊断] 使用类目: {' > '.join(path)}")
                enter_edit_page(page, path)
                break
        except Exception as exc:  # noqa: BLE001
            raise SystemExit(f"进入编辑页失败: {exc}")
        time.sleep(2.0)

        info = page.run_js(MARK_JS.replace("__LABEL__", json.dumps(field_label)))
        log(f"[诊断] 控件信息:\n{json.dumps(info, ensure_ascii=False, indent=2)}")
        if not info.get("found"):
            log("[诊断] 未找到控件；上面的 labels 列出了页面全部字段名，可据此换 --probe-enum 的值")
            return

        snap = page.run_js(KIT_JS) and page.run_js(SNAPSHOT_JS)
        log(f"[诊断] 点击前快照: {snap}")

        # DrissionPage 原生点击：真实鼠标事件，框架能收到
        target = page.ele('css:.__probe_target__', timeout=3)
        if not target:
            raise SystemExit("无法定位已打标记的控件")
        log(f"[诊断] 执行原生点击: tag={target.tag} text={target.text!r}")
        target.click()
        time.sleep(1.5)

        diff = page.run_js(DIFF_JS)
        # texts 可能很长，只展示前 60 项，完整数量看 optionCount
        if isinstance(diff, dict) and len(diff.get("options") or []) > 60:
            diff = dict(diff, options=diff["options"][:60] + ["...（截断展示）"])
        log(f"[诊断] 点击后 diff:\n{json.dumps(diff, ensure_ascii=False, indent=2)}")
        if diff.get("optionCount"):
            log(f"[诊断] 结论: 有效，滚了 {diff.get('scrollRounds')} 轮，"
                f"共 {diff.get('optionCount')} 个选项"
                f"（滚动容器={'有' if diff.get('hasScroller') else '无'}，"
                f"增量节点 {diff.get('addedCount')} 个）")
        elif diff.get("error"):
            log(f"[诊断] 结论: {diff['error']}")
        else:
            log("[诊断] 结论: 仍无新增节点——请把上面的 hostHtml 贴出来，"
                "需改点容器内的箭头/图标，或该组件在 Shadow DOM 内")


def run_probe_dynamic():
    """侦查模式：打印所有动态属性的标题 → 控件对应关系。

    用法：python probe_required_fields.py --probe-dynamic
    用于确定「类别/国产/进口/适用人群」这三个字段的控件到底怎么定位：
    DOM 顺序、容器内索引、还是靠 field-xxxx 这类 ID 关联。
    """
    log("[侦查] 目标：动态属性（.is-required-star）的标题与控件对应关系")

    with browser.open(BROWSER_CONFIG) as session:
        page = session.page
        page.get(CATEGORY_URL)
        page.wait.load_start()
        time.sleep(1.5)
        switch_to_normal_publish(page)
        if not page.ele(".vc-category-select__content", timeout=10):
            raise SystemExit("类目选择页未加载，请检查登录状态")

        root = ["医疗保健", "保健器械"]
        for index, name in enumerate(root, 1):
            click_level(page, index, name, index + 1)
        log("[侦查] 正在寻找叶子类目并进入编辑页...")
        try:
            for path in iter_leaf_paths(page, root):
                log(f"[侦查] 使用类目: {' > '.join(path)}")
                enter_edit_page(page, path)
                break
        except Exception as exc:  # noqa: BLE001
            raise SystemExit(f"进入编辑页失败: {exc}")
        time.sleep(2.0)
        page.run_js(KIT_JS)      # 侦查也要用 kit.ctrlForTitle 验证定位策略

        rows = page.run_js("""
const kit = window.__probeKit;
const norm = s => (s || '').replace(/^\\s*\\*\\s*/, '').replace(/\\s*\\*\\s*$/, '').trim();
const SEL = 'input, textarea, select, [class*="select"], [class*="upload"]';
const all = [...document.querySelectorAll(SEL)];
const idxOf = new Map(all.map((n, i) => [n, i]));
const cls = n => (n && n.className || '').toString().slice(0, 70);

return [...document.querySelectorAll('.is-required-star')].map((el, i) => {
  const ctrl = kit.ctrlForTitle(el);
  // 三种策略各自的结果，用来看是哪一级命中的
  const tr = el.getBoundingClientRect();
  let sameRow = null, bestScore = Infinity;
  for (const c of all) {
    const cr = c.getBoundingClientRect();
    if (cr.width <= 0 || cr.height <= 0) continue;
    if (cr.left < tr.left - 20) continue;
    const dy = Math.abs(cr.top - tr.top);
    if (dy > 60) continue;
    const score = dy + Math.max(0, cr.left - tr.right) * 0.1;
    if (score < bestScore) { bestScore = score; sameRow = c; }
  }
  let after = null;
  for (const c of all) {
    if (!(el.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_FOLLOWING)) continue;
    if (!after || (after.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_PRECEDING)) after = c;
  }
  // 独占容器：从标题向上第一个只含一个控件的容器
  let own = null;
  let p = el.parentElement;
  while (p && p !== document.body) {
    const cs = [...p.querySelectorAll(SEL)];
    if (cs.length === 1) { own = cs[0]; break; }
    if (cs.length > 1) break;
    p = p.parentElement;
  }
  return {
    i: i,
    title: norm(el.textContent),
    titleAttrs: [...el.attributes].map(a => `${a.name}="${a.value}"`).slice(0, 8),
    pickedClass: cls(ctrl),
    pickedIdx: ctrl ? idxOf.get(ctrl) : null,
    byOwnBox: own ? cls(own) : null,
    bySameRow: sameRow ? cls(sameRow) : null,
    byDomOrder: after ? cls(after) : null,
  };
});
""")
        log(f"[侦查] 共 {len(rows or [])} 个动态属性：")
        log(json.dumps(rows, ensure_ascii=False, indent=2))
        log("[侦查] 判读：")
        log("  - pickedClass 应逐行不同；若多行相同 → 定位仍错")
        log("  - byOwnBox 有值说明策略①命中（最可靠）")
        log("  - 三列全相同 → 必须靠 titleAttrs 里的 ID 精确关联")


def main():
    parser = argparse.ArgumentParser(description="采集京东商品发布页字段清单")
    # parser.add_argument("--root", default="医疗保健,保健器械",
    #                     help="要采集的路径，逗号分隔，如 医疗保健,保健器械")

    parser.add_argument("--root", default="营养保健",
                        help="要采集的路径，逗号分隔，如 营养保健")

    parser.add_argument("--mode", choices=("marked", "submit"), default="marked",
                        help="marked=只抓页面标注；submit=额外点提交拿校验错误（更准）")
    parser.add_argument("--no-enum", action="store_true",
                        help="不点开下拉取枚举值（默认取；关了更快但不含可选项）")
    parser.add_argument("--only", default=None, help="只采集指定子分类（调试用）")
    parser.add_argument("--limit", type=int, default=0, help="最多采集几个子分类（调试用）")
    parser.add_argument("--out", default=None,
                        help="输出 JSON 路径；不传则按 --root 自动生成，"
                             "如 required-fields-营养保健.json，避免不同类目结果混在一起")
    parser.add_argument("--probe-enum", default=None,
                        help="诊断模式：只点开指定字段（按 label 匹配，如 品牌）"
                             "并打印浮层真实结构，不采集、不写文件")
    parser.add_argument("--probe-dynamic", action="store_true",
                        help="侦查模式：打印所有动态属性（.is-required-star）的标题与"
                             "控件对应关系，用于确定如何精确定位")
    args = parser.parse_args()

    if args.probe_enum:
        run_probe_enum(args.probe_enum)
        return

    if args.probe_dynamic:
        run_probe_dynamic()
        return

    root = [x.strip() for x in args.root.split(",") if x.strip()]
    # 输出文件按类目路径自动区分（--root 营养保健 → required-fields-营养保健.json）
    if args.out:
        out_path = Path(args.out)
    else:
        suffix = "-".join(root) if root else "all"
        out_path = OUT_DIR / f"required-fields-{suffix}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if args.mode == "submit":
        log("=" * 70)
        log("submit 模式会点「提交并上架」。脚本会在确认弹窗上点取消，")
        log("不会真正发布商品。但若页面没有取消按钮，请立即手动中断！")
        log("=" * 70)

    with browser.open(BROWSER_CONFIG) as session:
        page = session.page
        page.get(CATEGORY_URL)
        page.wait.load_start()
        time.sleep(1.5)
        switch_to_normal_publish(page)
        if not page.ele(".vc-category-select__content", timeout=10):
            raise SystemExit("类目选择页未加载，请检查登录状态")

        for index, name in enumerate(root, 1):
            # 传 next_index：点开后等下一列渲染，否则 read_column 会读到空列，
            # 把一级/二级类目误判成叶子
            click_level(page, index, name, index + 1)

        log(f"开始流式遍历「{' > '.join(root)}」的叶子分类（找到一个采一个）...")
        results = load_existing(out_path)
        skipped = 0
        collected = 0
        try:
            for path in iter_leaf_paths(page, root):
                key = " > ".join(path)
                # --only：只采末级名称匹配的
                if args.only and args.only not in path[-1]:
                    continue
                # --limit：够数就停（只数实际采集的，不含跳过）
                if args.limit and collected >= args.limit:
                    break
                # 断点续跑：已有成功结果的分类跳过（失败的可重跑）
                if "fields" in results.get(key, {}):
                    skipped += 1
                    log(f"[跳过] 已有结果: {key}")
                    continue
                collected += 1
                log(f"[第 {collected} 个] 采集 {key}")
                try:
                    enter_edit_page(page, path)
                    entry = {}
                    fields = collect_marked(page, not args.no_enum)
                    entry["fields"] = fields
                    if args.mode == "submit":
                        _, errors, _ = collect_by_submit(page, fields, not args.no_enum)
                        entry["submitErrors"] = errors
                    # 第一道防线：尝试禁掉离开确认框（真正的兜底在 leave_edit_page）
                    # suppress_beforeunload(page)
                    results[key] = entry
                    req = [f["label"] for f in fields if f.get("required")]
                    log(f"    字段 {len(fields)} 项，标注必填 {len(req)} 项：{req}")
                    # 汇总打印本分类所有下拉的枚举值，便于一次看全、不用翻 JSON
                    for f in fields:
                        if f.get("options"):
                            log(f"    [选项] {f['label']}（{len(f['options'])} 项）: "
                                + ", ".join(f["options"]))
                    if entry.get("submitErrors"):
                        log(f"    提交校验错误 {len(entry['submitErrors'])} 条：{entry['submitErrors']}")
                except Exception as exc:  # noqa: BLE001
                    log(f"    失败: {exc}")
                    results[key] = {"error": str(exc)}
                # 每采完一个分类只写 JSON：毫秒级，且中断不丢数据
                flush_json(results, out_path)
                time.sleep(1)
        finally:
            # 无论正常结束、异常还是 Ctrl+C，最后都输出一份完整 Excel
            to_excel(results, out_path.with_suffix(".xlsx"))
            log(f"\n已输出 Excel: {out_path.with_suffix('.xlsx')}")
            log(f"JSON 数据源: {out_path}")

        ok = sum(1 for v in results.values() if "fields" in v)
        failed = [k for k, v in results.items() if "error" in v]
        log(f"完成：成功 {ok} / {len(results)} 个分类（本次跳过 {skipped} 个已有结果）")
        if failed:
            log(f"失败 {len(failed)} 个，直接重跑会只补这些：")
            for k in failed:
                log(f"  - {k}")


if __name__ == "__main__":
    main()

"""基础信息表单填写：配置驱动，按 label 自动生成 xpath。

设计（对应需求）：
    京东发品页的表单项 xpath 结构是固定的，按 label 套模板即可，因此新增
    字段只需在 FORM_FIELDS 加一行，不用碰任何代码：

        FORM_FIELDS = {
            "商品标题":  ("input",  "formFields.title"),
            "国产/进口": ("select", "attributes.国产/进口"),
        }

    每行三要素：页面上的名称 / 填写类型 / 取值来源。

页面结构（普通发品模式）：
    输入型   //div[@title="{label}"]//input
    下拉型   //div[@title="商品属性"]//div[...shop-dynamic-component]
             [div[...title]/span[text()="{label}"]]/div[...shop-form-item-tips]
             内含 .adv-select；点开后选项出现在 //div[@aria-hidden="false"]
             的 .rcd-select-dropdown / .jd-select-dropdown 里的 li

用法（在 JdPage.form() 里）：
    from modules.basic_form import fill_basic_form
    filled, skipped = fill_basic_form(self, product)

三类字段，三个来源：
    A 全局通用   每类目都有（标题/货号/京东价...）  -> FORM_FIELDS 静态配置
    B 类目特有   随类目变（国产/进口/类别/电加热...） -> 采集 JSON 提供结构，
                                                       CATEGORY_VALUE_MAPPING 提供值
    C 无值来源   采到了结构但不知道怎么填          -> 跳过并记入 skipped，人工补
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from modules.catalog import FlowError

HERE = Path(__file__).resolve().parent

# 采集结果：每个类目的字段清单（label -> control/required/options）。
# 由 probe_required_fields.py 生成，是「类目特有字段」的结构来源。
# 注意：采集数据在仓库根目录的 probe/ 下，而 HERE 是 src/modules，
# 所以要向上两级（src/modules -> src -> 仓库根）才能命中。
# 之前写成 HERE.parent / "probe"（即 src/probe）导致文件永远找不到，
# load_category_fields 始终返回 None，整套「类目特有字段」适配层形同虚设。
# 不同一级类目用不同的采集 JSON（类目特有字段结构来源）。
# 之前写死只认保健器械一份，导致营养保健的「剂型/是否保健食品」读不到，
# 被当成 C 类（无值来源）跳过。按一级类目名选文件即可自动适配。
CATEGORY_FIELDS_DIR = HERE.parent.parent / "probe"
CATEGORY_FIELDS_FILES = {
    "医疗保健": "required-fields-医疗保健-保健器械.json",
    "营养保健": "required-fields-营养保健.json",
}

# 控件类型归一：采集 JSON 里的 control -> 本模块的 input / select。
# 上传、开关、单选不在这里处理（各有专门流程）。
CONTROL_KIND = {
    "input": "input",
    "textarea": "input",
    "select": "select",
    "dropdown": "select",
}

# 类目特有字段的值来源。没有登记的字段 = 不知道该填什么，直接跳过
# （记入 skipped，由结果列提示人工补），绝不瞎填。
#
# 注意：国产/进口、适用人群、类别 这三项**不登记在这里**——
# 它们来自 product["attributes"]，由 jd.py 的 properties() 负责填
# （locate_field_auto 按 label 定位，实测能中）。
# 之前登记在这里会导致 fill_basic_form 和 properties() 各处理一次，
# 在 skipped 里重复报、且重复点开远程搜索下拉可能把已选值重置。
CATEGORY_VALUE_MAPPING = {
    "电加热": "attributes.电加热",
    "电源方式": "attributes.电源方式",
    "类型": "attributes.类型",
    "特色功能": "attributes.特色功能",
    "功效": "attributes.功效",
    "治疗原理": "attributes.治疗原理",
    "显示类型": "attributes.显示类型",
    "是否自动关闭": "attributes.是否自动关闭",
    "是否可水洗": "attributes.是否可水洗",
    "剂型": "attributes.剂型",
    "是否保健食品": "attributes.是否保健食品",
}

_category_cache = {}


def load_category_fields(category_path):
    """读采集 JSON，返回 {label: field_dict}；没有该类目数据返回 None。

    category_path: ["医疗保健", "保健器械", "养生器械"]
    """
    key = " > ".join(category_path or [])
    if key in _category_cache:
        return _category_cache[key]
    data = None
    try:
        first = (category_path or [None])[0]
        fname = CATEGORY_FIELDS_FILES.get(first)
        if fname:
            fpath = CATEGORY_FIELDS_DIR / fname
            if fpath.exists():
                all_data = json.loads(fpath.read_text(encoding="utf-8"))
                fields = (all_data.get(key) or {}).get("fields") or []
                if fields:
                    data = {f.get("label"): f for f in fields if f.get("label")}
    except Exception:  # noqa: BLE001
        data = None          # 采集文件缺失/损坏不影响主流程，退回纯静态配置
    _category_cache[key] = data
    return data


def build_field_plan(product):
    """合并出本次要填的字段清单：{label: (kind, source)}。

    A 类（FORM_FIELDS）始终在列；
    B 类从该类目的采集数据里补 —— 只补「有值来源」且「控件类型已知」的。
    """
    plan = dict(FORM_FIELDS)
    cat_fields = load_category_fields(product.get("categories"))
    if cat_fields:
        for label, meta in cat_fields.items():
            if label in plan:
                continue
            kind = CONTROL_KIND.get(meta.get("control") or "")
            source = CATEGORY_VALUE_MAPPING.get(label)
            if not kind or not source:
                continue          # C 类：控件不认识或不知道该填什么
            plan[label] = (kind, source)
    return plan, cat_fields


# ---------------------------------------------------------------------------
# 字段配置：名称 -> (类型, 取值来源)
#
#   kind    "input"  直接输入文本
#           "select" 点开下拉选选项
#
#   source  取值路径，从 product 字典按 "." 逐层取：
#           "productId"          -> product["productId"]
#           "formFields.model"   -> product["formFields"]["model"]
#           "attributes.品牌"     -> product["attributes"]["品牌"]
#
# 维护方式：
#   - 页面新增必填字段 -> 加一行
#   - 取值来源变了     -> 改第二项
#   - 输入框变下拉     -> 把 "input" 改成 "select"
# 都不需要改其他代码。
# ---------------------------------------------------------------------------
FORM_FIELDS = {
    # ---- 输入型：主表单基础信息 ----
    "商品标题": ("input", ("formFields.title", "title", "productName")),
    "型号": ("input", "formFields.model"),
    "资质": ("input", "formFields.qualification"),
    "货号": ("input", "productId"),
    "批准文号": ("input", "approvalNo"),
    # ---- 下拉型：商品属性区 ----
    # 注意：国产/进口、适用人群**不在这里**——它们在 product["attributes"] 里，
    # 由 jd.py 的 properties() 负责填（property_xpath 定位，实测能中）。
    # 之前放在这里重复了一遍，结果 fill_basic_form 先跑、商品属性区还没渲染出来，
    # 报了一堆假阴性的「页面无此字段」，而 properties() 随后又填上了。
    # 品牌：jd.py 的 form() 会把 brand 塞进 attributes["品牌"]。
    # 它是 adv-select 远程搜索下拉，选项可能没有该品牌，
    # 此时预校验会记「选项无『xxx』」而不会干等 40 秒。
    # 注意要选「商品属性」区那个（placeholder 请搜索或选择）——
    # 选它之后「商品基本信息」区的品牌会自动带出，不用单独填。
    "品牌": ("select", "attributes.品牌"),
}

# ---------------------------------------------------------------------------
# 商品物流区默认值：接口/Excel 没给物流数据时填什么。
#
# 规则（按用户要求）：接口有数据就填接口的，没有就用这里的默认值。
#
# 为什么物流区要默认值：商品毛重、无理由退货、发货地都是必填项，
# 空着提交会被京东直接拦下。包装尺寸和包装清单页面标「可不填」，
# 但给个常见值能让商品信息更完整。
#
# 页面自己已有合理默认的一律**不登记**，硬填反而覆盖掉页面默认：
#   发货时效=48小时发货、是否海外可售=否、退货运费模板=默认模板
#
# 注意：级联字段（发货地）的默认值必须是真实存在的省/市，
# 否则选项匹配不上，会报「第N级未找到选项」并把真实选项打出来。
#
# 可用 inputs["fieldDefaults"] 覆盖（见 apply_input_defaults），
# 不同商品类目的毛重/发货地不一样，写死在代码里不合适。
# ---------------------------------------------------------------------------
FIELD_DEFAULTS = {
    # ---- 必填 ----
    "商品毛重(公斤)": "1",                        # 1 公斤，保守值
    "无理由退货": "支持7天无理由退货",              # 最常见的一项
    "发货地": "广东,广州",                        # 必须是真实存在的省、市
    # ---- 选填，但有值更完整 ----
    "[包装]长(mm)": "200",
    "[包装]宽(mm)": "150",
    "[包装]高(mm)": "80",
    "包装清单": "产品×1",
}


def apply_input_defaults(defaults):
    """用入参给的默认值覆盖代码默认（inputs["fieldDefaults"]）。

    形如 {"商品毛重(公斤)": "2.5", "发货地": "湖南,长沙"}。
    值统一转成字符串——Excel/接口可能给数字。
    """
    if not defaults:
        return
    for key, value in dict(defaults).items():
        if value in (None, ""):
            FIELD_DEFAULTS.pop(key, None)     # 显式传空 = 该字段不填
        else:
            FIELD_DEFAULTS[key] = str(value)

# 同名多字段的区分：按 placeholder 收窄定位范围。
FIELD_HINTS = {
    "品牌": "请搜索或选择",
}

# 必须放在其他字段之后填写的字段。
#
# 商品标题的 input 初始是 readonly——京东要求先选品牌才放开标题输入
# （截图可见：选「商品属性」区的品牌后，基本信息区的品牌自动带出，
#  标题框随即解除只读）。若按字典序先填标题，会写入失败回读为空。
DEFER_FIELDS = ("商品标题",)

# —— 商品物流区（截图确认的字段）——
#
# 必填：商品毛重(公斤)、无理由退货
# 选填：发货地（省+市 级联）、[包装]长/宽/高、包装清单
#
# 发货时效(SPU/SKU + 48小时发货)、设置退货运费模板、是否海外可售
# 这三项页面已有默认值，不用填。
#
# 取值来源走 product["logistics"]，由 main.py 从接口/mock 映射进来。
# 无理由退货、发货地的选项值各店铺可能不同，对不上时会记
# 「未找到选项」并把浮层里的真实选项（poolTexts）打出来，照那个改映射即可。
LOGISTICS_FIELDS = {
    "商品毛重(公斤)": ("input", "logistics.weight"),
    "无理由退货": ("select", "logistics.noReasonReturn"),
    # 级联：省、市 两级，值用逗号分隔（"广东,广州"）
    "发货地": ("cascading", "logistics.provinceCity"),
    "[包装]长(mm)": ("input", "logistics.length"),
    "[包装]宽(mm)": ("input", "logistics.width"),
    "[包装]高(mm)": ("input", "logistics.height"),
    "包装清单": ("input", "logistics.packingList"),
}


def fill_logistics_form(page, product):
    """填写商品物流区。字段清单见 LOGISTICS_FIELDS，填写机制与基础信息区完全一致。

    返回 (filled, skipped)：调用方写进结果列，便于人工补填。
    """
    return fill_basic_form(page, product, fields=LOGISTICS_FIELDS)


def xpath_literal(value):
    """把字符串安全地嵌进 XPath：含单引号时用 concat() 拼接。"""
    if "'" not in value:
        return "'" + value + "'"
    return 'concat(' + ',"\'",'.join("'" + part + "'" for part in value.split("'")) + ')'


def input_xpath(label):
    """输入型字段的定位：//div[@title="label"]//input。"""
    return f'xpath://div[@title={xpath_literal(label)}]//input'


def select_xpath(label):
    """下拉型字段的定位：商品属性区里标题为 label 的那个表单项容器。

    兼容两套结构：
        旧版  rcd- 前缀，标题是 span[@title]
        新版  shop-dynamic-component，标题是 ...-title 下的 span
    """
    literal = xpath_literal(label)
    old = (f'//div[@title="商品属性"]//span[@title={literal}]/parent::*/parent::*/'
           'div[contains(concat(" ",normalize-space(@class)," ")," rcd-form-item__content ")]')
    new = ('//div[@title="商品属性"]//div[contains(concat(" ",normalize-space(@class)," "),'
           '" shop-dynamic-component ")'
           '[div[contains(concat(" ",normalize-space(@class)," "),'
           '" shop-dynamic-component-title ")]'
           f'/span[normalize-space()={literal}]]'
           '/div[contains(concat(" ",normalize-space(@class)," ")," shop-form-item-tips ")]')
    return f"xpath:({old} | {new})"


def option_xpath(value):
    """下拉浮层里文本等于 value 的选项。"""
    literal = xpath_literal(value)
    return ('xpath://div[@aria-hidden="false"]'
            '//*[contains(@class,"rcd-select-dropdown") or contains(@class,"jd-select-dropdown")]'
            f'//li[normalize-space()={literal}]')


def field_xpath(label, kind):
    """按类型返回字段定位。"""
    return input_xpath(label) if kind == "input" else select_xpath(label)


# ---------------------------------------------------------------------------
# 字段定位：按 label 文字找控件，不再猜 xpath
#
# 为什么换掉 xpath：诊断（form.structure）显示页面上
#   - label 元素根本没有 title 属性  -> //div[@title="货号"] 全部落空
#   - 标题/品牌输入框是 readOnly     -> input() 写进去回读仍是空
#   - #wareskuimg 已不存在           -> 主图定位同样失效
# 这些 xpath 都是按「商品标题」的模式推断的，与实际结构不符时只会静默 skip。
#
# 新方案与「列展示」浮层、下拉枚举值采集验证过的思路一致：
# 按业务文案（label 文字）定位，不依赖 class/title/aria 等易变属性。
# ---------------------------------------------------------------------------
FIELD_LOCATE_JS = """
const label = __LABEL__;
const kind = __KIND__;
const hint = __HINT__;
const scope = __SCOPE__;
const norm = s => (s || '').replace(/^\\s*\\*\\s*/, '').replace(/\\s*\\*\\s*$/, '').trim();
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
// 兼容两套结构：旧版 rcd-/jd-form-item，新版 shop-dynamic-component。
// 商品属性区（类别/国产·进口/适用人群…）在部分类目下用 shop-dynamic-component
// 渲染，其容器类名里没有 "form-item"，只匹配 [class*="form-item"] 会整片漏掉，
// 表现就是这些 required 字段被误报成「页面无此字段」。
const containers = [...document.querySelectorAll(
  '.jd-form-item, .rcd-form-item, .shop-form-item, [class*="form-item"], .shop-dynamic-component')].filter(vis);
// scope 限定搜索范围：页面上可能有多个同名字段（「品牌」在基本信息区和
// 商品属性区各一个），传 section 标题（如「商品属性」）就只在那个区里找。
// 找不到该区时退回全页面——区标题文案也可能变，不能因此定位失败。
let pool = containers;
if (scope) {
  const scoped = containers.filter(c => {
    for (let p = c; p && p !== document.body; p = p.parentElement) {
      const t = (p.getAttribute && p.getAttribute('title')) || '';
      if (t.includes(scope)) return true;
    }
    return false;
  });
  if (scoped.length) pool = scoped;
}
let hits = pool.filter(c => {
  const el = c.querySelector('.jd-form-item__label, label, [class*="label"], .shop-dynamic-component-title');
  return el && norm(el.textContent) === label;
});
if (!hits.length) return {state: 'notfound'};
// 同名多字段时按 placeholder 收窄：页面上有两个「品牌」——
// 商品基本信息区的（placeholder「请选择品牌」）和商品属性区的
// （placeholder「请搜索或选择」）。选后者，前者会自动带出。
if (hint) {
  const narrowed = hits.filter(c => {
    const i = c.querySelector('input, textarea, select');
    return i && (i.getAttribute('placeholder') || '').includes(hint);
  });
  if (narrowed.length) hits = narrowed;
}
const hit = hits[0];
// 控件类型自动识别：容器里有 select 类控件就是下拉，否则当输入框。
// 为什么需要 auto：不同类目下同一个字段名类型都可能不同（有的类目
// 「类别」是下拉，有的是输入框），调用方事先无法预设——让页面自己说。
const SELECTOR = 'select, [class*="select"], [class*="dropdown"], [role="combobox"]';
const realKind = kind === 'auto' ? (hit.querySelector(SELECTOR) ? 'select' : 'input') : kind;
// 原生控件优先，与采集端 pickCtrl 一致；
// 京东标题/品牌的 input 常带 readonly，需排除后另找可写的那个
const inputs = [...hit.querySelectorAll('input, textarea, select')].filter(vis);
const writable = inputs.filter(i => !i.readOnly && i.type !== 'radio' && i.type !== 'checkbox');
let ctrl;
if (realKind === 'input') {
  ctrl = writable[0] || inputs[0];
} else {
  // 标准京东下拉（品牌/无理由退货等）带原生 input，沿用 inputs[0]（已验证可用）；
  // 属性区 shop-dynamic-component 类字段（类别/国产·进口/适用人群）没有原生
  // input/select，必须用下拉触发器兜底，否则点不开浮层（原逻辑会 noctrl）。
  ctrl = inputs[0]
      || hit.querySelector('[class*="select"], [class*="dropdown"], [role="combobox"]');
}
if (!ctrl) return {state: 'noctrl'};
ctrl.setAttribute('data-form-field', label);
return {state: 'ok', kind: realKind,
        tag: ctrl.tagName.toLowerCase(),
        readOnly: !!ctrl.readOnly,
        cls: (ctrl.className || '').toString().slice(0, 60),
        ph: (ctrl.getAttribute('placeholder') || '').slice(0, 20)};
"""

# 点开下拉前的可见节点快照，用于把选项搜索范围限制在「点击后新增的浮层」内。
# 不限范围会把表格里的同文字节点（如多个「是」）也当成选项。
SNAPSHOT_JS = """
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
window.__formBefore = new Set([...document.querySelectorAll('body *')].filter(vis));
return true;
"""

# 在浮层里按文字选选项并打标记，由 Python 侧真实点击。
# 与「列展示」勾选同一套路：浮层靠 diff 识别，选项靠文字精确匹配，
# 都不猜类名（该类名在 rcd-popper/jd-popper/jd-dropdown 之间换过好几版）。
OPTION_PICK_JS = """
const value = __VALUE__;
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
// 先清掉上一次的标记：标记值固定是 "1"，不清的话 document.querySelector
// 会返回文档顺序里第一个匹配——那是上一个字段（品牌/无理由退货）的选项，
// 点它页面毫无反应，而 Python 侧却以为点中了（实测发货地就这么假成功过）。
document.querySelectorAll('[data-picked-option="1"]')
  .forEach(n => n.removeAttribute('data-picked-option'));
const before = window.__formBefore || new Set();
const added = [...document.querySelectorAll('body *')].filter(vis).filter(n => !before.has(n));
// 浮层没被 diff 出来时（常驻节点改可见性）退回全页面，但要求文字精确相等，
// 比原来的 li[normalize-space()=value] 宽松些，仍远窄于包含匹配
const pool = added.length ? added : [...document.querySelectorAll('body *')].filter(vis);

// 精确匹配优先。不中则用首段匹配：页面把「品牌名[编号]」和「-公司名」拆成
// 两个兄弟节点，而采集端按父级合并成了「复舒芬[1652476] -湖南及正医药科技有限公司」，
// 拿合并后的字符串做精确匹配必然失败（实测踩过）。首段即品牌名本身。
let cands = pool.filter(n => norm(n.textContent) === norm(value));
if (!cands.length) {
  const head = norm(value.split(/[-\\s]/)[0]);
  if (head && head !== norm(value)) {
    cands = pool.filter(n => norm(n.textContent) === head);
  }
}
if (!cands.length) return {ok: false, addedCount: added.length,
                           // 去重 + 只留短文本：浮层里混着大量长文案（如
                           // 「请选择省、市」这种提示），不去重时前 12 个就被
                           // 重复项占满，根本看不到真正的选项有哪些
                           poolTexts: [...new Set(pool.map(n => norm(n.textContent)))]
                             .filter(t => t && t.length <= 20).slice(0, 30)};
// 文字可能被拆成多个 span，取最深的匹配节点
const target = cands.reduce((a, b) => (a.contains(b) ? b : a));
const clickable = target.closest('li, label, [role="option"], [class*="item"]') || target;
clickable.setAttribute('data-picked-option', '1');
return {ok: true, addedCount: added.length,
        text: (clickable.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 40)};
"""


def locate_field(page, label, kind, hint=None, product_id=None, scope=None):
    """按 label 文字定位字段控件并打标记，返回 DrissionPage 元素或 None。

    hint 用于区分同名多字段（页面上有两个「品牌」），按 placeholder 收窄。
    scope 限定在某个区（如「商品属性」）里找，区文案找不到时退回全页面。
    返回 None 时 page.runtime 里已有 field_missing 告警，调用方记 skipped 即可。
    """
    element, _ = _locate_field(page, label, kind, hint, product_id, scope)
    return element


def locate_field_auto(page, label, hint=None, product_id=None, scope=None):
    """按 label 文字定位，控件类型由页面自己判定。

    返回 (element, kind)；element 为 None 时 kind 也是 None。

    用途：接口给了一堆字段值，但事先不知道每个字段在该类目下是输入框
    还是下拉（不同类目下同一字段名类型都可能不同）。让页面说，而不是靠
    预设——这是「不同类目字段不一样」的核心解法。
    """
    return _locate_field(page, label, "auto", hint, product_id, scope)


def _locate_field(page, label, kind, hint=None, product_id=None, scope=None):
    js = (FIELD_LOCATE_JS
          .replace("__LABEL__", json.dumps(label))
          .replace("__KIND__", json.dumps(kind))
          .replace("__HINT__", json.dumps(hint or ""))
          .replace("__SCOPE__", json.dumps(scope or "")))
    info = page.run_js(js)
    if not isinstance(info, dict) or info.get("state") != "ok":
        page.runtime.log("form.field_missing", f"页面无此字段: {label}", "form",
                         field=label, kind=kind,
                         state=(info or {}).get("state") if isinstance(info, dict) else info,
                         productId=product_id)
        return None, None
    element = page.ele(f'css:[data-form-field="{label}"]', timeout=2)
    if not element:
        page.runtime.log("form.field_missing", f"定位后取不到元素: {label}", "form",
                         field=label, productId=product_id)
        return None, None
    if info.get("readOnly"):
        page.runtime.log("form.field_readonly", f"{label} 控件只读，将尝试点击激活",
                         "form", field=label, cls=info.get("cls"),
                         productId=product_id)
    return element, info.get("kind")


def page_product_id(page):
    """从 page 上取当前商品 ID（JdPage 不存 product，返回 None 即可）。"""
    return getattr(page, "_current_product_id", None)


# 京东部分属性字段（国产/进口、类别…）选完类目/品牌后会由页面自动带出值，
# 再强填会把已选值清掉或触发失败。填之前先读当前值，已有值就跳过。
_FIELD_EMPTY_HINTS = {"", "请选择", "请搜索或选择", "请选择品牌", "请设置"}


def field_current_value(page, label):
    """读取已定位字段当前显示的值；读不到返回 ''。"""
    js = (
        "const e=document.querySelector('[data-form-field=' + JSON.stringify(%s) + ']');"
        "if(!e) return {state:'none'};"
        "if(e.tagName==='SELECT') return {state:'ok', value:e.value||''};"
        "if(typeof e.value==='string' && e.value!=='') return {state:'ok', value:e.value};"
        "return {state:'ok', value:(e.textContent||'').replace(/\\s+/g,'').trim()};"
    ) % json.dumps(label)
    try:
        info = page.run_js(js)
    except Exception:  # noqa: BLE001
        return ""
    if isinstance(info, dict) and info.get("state") == "ok":
        return (info.get("value") or "").strip()
    return ""


def field_has_value(page, label):
    """字段当前是否已有非占位的真实值。"""
    return field_current_value(page, label) not in _FIELD_EMPTY_HINTS


def fill_input(page, element, label, value):
    """填写输入框，处理京东标题框初始 readOnly 的情况。

    实测：商品标题/品牌的 input 带 readonly，直接 input() 写入无效，
    回读一直是空（form.fill_mismatch actual="" 即此因）。
    先点击激活，等 readonly 解除；仍不解除则强制去掉该属性兜底。
    """
    element.click()
    import time as _time
    for _ in range(15):
        ro = page.run_js(
            "const e=document.querySelector('[data-form-field=' + JSON.stringify(%s) + ']');"
            "return e ? !!e.readOnly : null;" % json.dumps(label))
        if ro is not True:
            break
        _time.sleep(0.2)
    still = page.run_js(
        "const e=document.querySelector('[data-form-field=' + JSON.stringify(%s) + ']');"
        "return e ? !!e.readOnly : null;" % json.dumps(label))
    if still:
        # 兜底：点不活就强制解除（readonly 只是属性，不影响值本身）
        page.run_js(
            "const e=document.querySelector('[data-form-field=' + JSON.stringify(%s) + ']');"
            "if (e) { e.readOnly = false; }" % json.dumps(label))
    element.input(str(value), clear=True)
    element.run_js("this.blur()")
    # 回读校验：去空白后比对（页面会在中西文/数字边界插空格，
    # 如「西域霸王」回读成「西 域霸王」，严格相等会误报）。
    # 校验不通过要抛错——否则标题静默没填上，到提交时才被发现。
    import re as _re
    import time as _time
    want = _re.sub(r"\s+", "", str(value))
    for _ in range(20):
        if _re.sub(r"\s+", "", element.value or "") == want:
            return
        _time.sleep(0.25)
    raise FlowError("FILL_MISMATCH", f"{label} 输入回读不一致")


def select_option(page, element, label, value):
    """点开自定义下拉并选中 value。

    两步：快照 -> 点击展开 -> 在新增浮层里按文字找选项 -> Python 真实点击。
    不用 JS dispatchEvent 点击选项（合成事件对京东自研组件无效，
    下拉枚举值那一轮 0/67 就是这么来的）。

    展开后没匹配到时会再走一次「输入关键词」——品牌是 adv-select 远程搜索
    下拉，展开时只渲染默认几个选项（实测浮层仅 4 个新增节点），
    目标值不一定在首批里。
    """
    page.run_js(SNAPSHOT_JS)
    if element.click() is False:
        raise FlowError("PAGE_LAYOUT_CHANGED", f"{label} 下拉点击失败")
    import time as _time
    _time.sleep(0.5)                       # 浮层可能异步渲染
    info = page.run_js(OPTION_PICK_JS.replace("__VALUE__", json.dumps(value)))
    if isinstance(info, dict) and info.get("ok"):
        picked = page.ele('css:[data-picked-option="1"]', timeout=2)
        if picked and picked.click() is not False:
            # 回读校验：点完必须确认触发框里真的显示出选中的值。
            # 只凭 click() 不报错就返回，会把「点错了元素/组件没响应」
            # 当成成功（发货地就这么假成功过：日志已填写、页面空）。
            verify_pick(page, label, [value])
            return
    if _type_and_pick(page, element, label, value):
        verify_pick(page, label, [value])
        return
    # 把浮层里实际可见的短文案打出来：选项文案常和想的不一样
    # （如「支持7天无理由退货」实际叫「支持7天无条件退货」），
    # 不打出来就只能靠猜，改一轮跑一轮。
    pool_texts = info.get("poolTexts") if isinstance(info, dict) else None
    raise FlowError("OPTION_NOT_FOUND",
                    f"{label} 未找到选项：{value}"
                    f"（浮层新增节点 {info.get('addedCount') if isinstance(info, dict) else '?'} 个，"
                    f"浮层文案 {pool_texts}）")


# 级联下拉失败时，dump 触发框附近可见的短文案。
# 为什么要按位置收窄：OPTION_PICK_JS 的 poolTexts 是全页面的短文案，
# 混着一堆表单标签，看不出下拉面板里到底有什么。触发框由 locate_field
# 打过 data-form-field 标记，按它的位置取下方 300px、右侧 400px 内的
# 可见文字，才是面板内容（省/市名、以及「暂无数据」之类的空状态）。
CASCADER_NEARBY_JS = """
const label = __LABEL__;
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const trig = document.querySelector('[data-form-field="' + label + '"]');
if (!trig) return {state: 'no-trigger'};
const b = trig.getBoundingClientRect();
const near = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => { const r = n.getBoundingClientRect();
                 return r.top >= b.top - 10 && r.top <= b.bottom + 300
                        && r.left >= b.left - 400; })
  .map(n => norm(n.textContent)).filter(t => t && t.length <= 12);
return [...new Set(near)].slice(0, 40);
"""


# 选完之后回读触发框，确认值真的显示出来了。
#
# 为什么必须有这一步：点击选项成功 ≠ 选中成功。标记串扰、点错元素、
# 组件没响应，都会让 click() 正常返回而页面毫无变化——之前发货地
# 就是这么假成功的（日志写「已填写」，页面上还是「请选择省、市」）。
# 触发框由 locate_field 打过 data-form-field 标记，读它的 value/text
# 对照目标值，对不上就报错并把实际显示的内容打出来。
PICK_VERIFY_JS = """
const label = __LABEL__;
const want = __VALUES__;
const trig = document.querySelector('[data-form-field="' + label + '"]');
if (!trig) return {state: 'no-trigger'};
const norm = s => (s || '').replace(/\\s+/g, '').trim();
// trig.value 仅在标准原生下拉里有值；自研下拉（shop-dynamic-component）选中值
// 常写在触发框/父级显示节点，input.value 保持空 → 直接读会误报「未填」。
// 先读 trig 自身，空了再向上取祖先文本兜底（覆盖字段容器即可）。
const pickText = n => (n.value !== undefined && n.value !== null ? n.value : n.textContent) || '';
let raw = pickText(trig);
if (!norm(raw)) {
  let p = trig.parentElement;
  for (let i = 0; i < 4 && p; i++) {
    const t = pickText(p);
    if (norm(t)) { raw = t; break; }
    p = p.parentElement;
  }
}
const shown = norm(raw);
// 页面常把值拆成多段显示：品牌名「复舒芬[1652476]」和「-公司名」是两个
// 兄弟节点，触发框里只显示前一段。所以除完整匹配，也接受首段命中
// （按 - 和空白切的第一段）——否则品牌明明选好了却被误判成未生效。
const head = v => norm(String(v).split(/[-\\s]/)[0]);
const hits = want.map(v => ({value: v,
                             hit: shown.includes(norm(v)) || shown.includes(head(v))}));
// 判定：全中最好；只显示叶子节点（如「广州」而不显示「广东」）的级联也认。
// 关键是「有值显示出来且不是占位符」——全是占位符说明压根没选中。
const ok = hits.length > 0 && (hits.every(h => h.hit) || hits[hits.length - 1].hit);
return {state: 'ok', shown: raw.replace(/\\s+/g, ' ').trim().slice(0, 40),
        ok: ok, allHit: hits.every(h => h.hit), hits: hits,
        placeholder: /请选择|请输入/.test(shown)};
"""


def verify_pick(page, label, values):
    """回读触发框，确认选中的值真的显示出来了。不通过抛 FlowError。"""
    info = page.run_js(PICK_VERIFY_JS
                       .replace("__LABEL__", json.dumps(label))
                       .replace("__VALUES__", json.dumps([str(v) for v in values])))
    if not isinstance(info, dict) or info.get("state") != "ok":
        raise FlowError("PAGE_LAYOUT_CHANGED", f"{label} 选完取不到触发框: {info}")
    if not info.get("ok"):
        raise FlowError("PICK_NOT_APPLIED",
                        f"{label} 点击后未生效（页面显示「{info.get('shown')}」，"
                        f"命中情况 {info.get('hits')}）")


def select_cascading(page, element, label, values):
    """级联下拉：发货地（省 → 市）。

    与单级 select_option 的区别：每选完一级，面板会展开下一级列。
    点一次触发框，然后逐级选——选中后重新快照，让新出现的那一列
    成为「新增节点」，才能被 OPTION_PICK_JS 的 diff 认出来。

    选完上级后本级没出现时，会再点一次触发框重试：实测选中省份后
    面板可能被收起（新增节点 0 个），重开后上级仍是选中态，
    本级列会随之展开。只重试一次——面板开着时点触发框会收起，
    再点又展开，反复切换反而更难命中。
    """
    page.run_js(SNAPSHOT_JS)              # 点触发框之前快照
    if element.click() is False:
        raise FlowError("PAGE_LAYOUT_CHANGED", f"{label} 下拉点击失败")
    time.sleep(0.6)                       # 第一级面板渲染
    for index, value in enumerate(values):
        info = page.run_js(OPTION_PICK_JS.replace("__VALUE__", json.dumps(value)))
        if not (isinstance(info, dict) and info.get("ok")) and index > 0:
            # 上级选中后本级没展开：面板可能被收起，再点一次触发框重开
            page.run_js(SNAPSHOT_JS)
            if element.click() is not False:
                time.sleep(0.6)
                info = page.run_js(OPTION_PICK_JS.replace("__VALUE__", json.dumps(value)))
        if not (isinstance(info, dict) and info.get("ok")):
            # 失败时把触发框附近可见的短文案打出来。poolTexts 是全页面的，
            # 混着一堆表单标签看不出下拉里有什么；按位置收窄到触发框下方
            # 300px 内，才是下拉面板的真实内容。
            nearby = page.run_js(CASCADER_NEARBY_JS.replace("__LABEL__", json.dumps(label)))
            raise FlowError("OPTION_NOT_FOUND",
                            f"{label} 第{index + 1}级未找到选项：{value}"
                            f"（新增节点 {info.get('addedCount') if isinstance(info, dict) else '?'} 个，"
                            f"面板附近文案 {nearby}）")
        picked = page.ele('css:[data-picked-option="1"]', timeout=2)
        if not picked or picked.click() is False:
            raise FlowError("PAGE_LAYOUT_CHANGED", f"{label} 选项点击失败")
        time.sleep(0.6)                   # 等下一级展开
        if index < len(values) - 1:
            page.run_js(SNAPSHOT_JS)      # 重新快照，让下一级成为新增节点
    time.sleep(0.3)
    # 回读校验：点完必须确认触发框里真的显示出选中的值。
    # 之前只凭 click() 没报错就记「已填写」，实际页面还是「请选择省、市」
    # （标记串扰导致点到了上一个字段的选项），日志和页面对不上。
    verify_pick(page, label, values)


def _type_and_pick(page, element, label, value):
    """远程搜索下拉：在控件输入框里输入关键词，等结果出来再选。

    关键词取值的首段——「复舒芬[1652476] -湖南及正医药科技有限公司」这类
    合并字符串，首段「复舒芬[1652476]」才是搜索词。
    """
    keyword = re.split(r"[-\s]", str(value))[0].strip() or str(value)
    box = page.ele(f'css:[data-form-field="{label}"] input', timeout=2) or element
    try:
        box.input(keyword)
    except Exception:  # noqa: BLE001
        return False
    import time as _time
    _time.sleep(1.2)                       # remote-method 有防抖 + 接口往返
    page.run_js(SNAPSHOT_JS)
    info = page.run_js(OPTION_PICK_JS.replace("__VALUE__", json.dumps(value)))
    if not (isinstance(info, dict) and info.get("ok")):
        return False
    picked = page.ele('css:[data-picked-option="1"]', timeout=2)
    return bool(picked and picked.click() is not False)


def resolve(product, source):
    """按 "a.b.c" 路径从 product 取值，任何一层缺失都返回 None。

    source 也可以是路径列表（"formFields.title" 的兜底链）：
    依次取，返回第一个非空值。全空返回 None。
    """
    if isinstance(source, (list, tuple)):
        for one in source:
            value = resolve(product, one)
            if value not in (None, ""):
                return value
        return None
    node = product
    for part in source.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
        if node is None:
            return None
    return node


def _select_option(page, xpath, value, label):
    """点开下拉并选中 value。

    该属性实际是输入框（没有 adv-select）时退化为直接输入，
    兼容京东同类目下控件类型不统一的情况。
    """
    trigger = page.find(xpath + '//*[contains(@class,"adv-select")]')
    if not trigger:
        page.fill(xpath + "//input", value)
        return
    if trigger.click() is False:
        raise FlowError("PAGE_LAYOUT_CHANGED", f"{label} 下拉点击失败")
    option = page.wait(lambda: page.find(option_xpath(value)),
                       f"{label} 未找到选项：{value}")
    if option.click() is False:
        raise FlowError("PAGE_LAYOUT_CHANGED", f"{label} 选项点击失败")


def _option_matches(value, opts):
    """下拉选项宽松匹配：忽略所有空白差异。

    采集到的选项常带空格（如 '复舒芬[1652476] -湖南及正医药科技有限公司'），
    而入参可能是 '复舒芬[1652476]-湖南及正医药科技有限公司'（仅差一个空格）。
    精确匹配会把本可模糊填的项误杀，这里归一空白后再比对。
    """
    nv = re.sub(r"\s+", "", str(value))
    normed = {re.sub(r"\s+", "", str(o)) for o in opts}
    return nv in normed


def fill_basic_form(page, product, fields=None):
    """填写表单区：全局字段 + 该类目特有的字段。

    page:    JdPage 实例（其 find/fill/visible/click/wait 都能直接吃 xpath）
    product: 商品数据，需含 categories（类目路径）
    fields:  指定字段清单 {label: (kind, source)}。给了就用它，不再走
             build_field_plan——供「商品物流」等独立区块复用同一套填写逻辑。

    return: (filled, skipped)
        filled  成功填写的字段名列表
        skipped 未填写的原因列表，如 "适用人群(页面无此字段)"
                 调用方应把它写进结果列，便于人工补填

    单个字段失败不影响其他字段：页面没有该字段、取值缺失、选项不存在，
    都只记入 skipped 并继续，不抛异常中断整个上架流程。
    """
    if fields is None:
        plan, cat_fields = build_field_plan(product)
    else:
        plan, cat_fields = fields, None
    filled, skipped = [], []

    # 填写顺序：DEFER_FIELDS（商品标题）放最后。
    # 它的输入框要等品牌选完才解除 readonly，先填必然失败。
    ordered = [kv for kv in plan.items() if kv[0] not in DEFER_FIELDS]
    ordered += [kv for kv in plan.items() if kv[0] in DEFER_FIELDS]

    for label, (kind, source) in ordered:
        # 取值以「接口」为准：接口（product 字典，来自 API/mock）有数据就填接口的；
        # 接口没给时才退而保留页面已有值（不覆盖），都无才走默认值/跳过。
        value = resolve(product, source)
        from_default = False
        if value in (None, ""):
            # 接口没给值：页面已自带值则保留页面值，不强行覆盖
            # （如国产/进口选完品牌后由页面自动带出，接口又没给则保持现状）。
            if field_has_value(page, label):
                page.runtime.log("form.field_skip",
                                 f"{label} 接口无数据且页面已有值，保留页面值",
                                 page.step, field=label,
                                 productId=product.get("productId"))
                continue
            # 接口与页面都无值：有登记默认值就用默认值兜底，否则不填
            # （页面保留自己的默认值，如发货时效 48小时发货）
            value = FIELD_DEFAULTS.get(label)
            from_default = value not in (None, "")
            if not from_default:
                # 即时打日志：静默 continue 事后只能从 skipped 汇总里猜，
                # 排查困难（品牌没填就这样查过）
                page.runtime.log("form.field_novalue", f"{label} 取不到值，且无默认值", "form",
                                 field=label, source=source,
                                 productId=product.get("productId"))
                continue
        value = str(value).strip()
        if not value:
            continue

        # 下拉字段先对照采集到的选项列表：值不在选项里就别点，
        # 否则会在 _select_option 里干等 40 秒超时（实测踩过）
        if kind == "select":
            opts = ((cat_fields or {}).get(label) or {}).get("options") or []
            if opts and not _option_matches(value, opts):
                skipped.append(f"{label}(选项无「{value}」)")
                page.runtime.log(
                    "form.field_skipped", f"{label} 的值不在该类目选项里", page.step,
                    productId=product.get("productId"),
                    field=label, value=value, optionCount=len(opts))
                continue

        element = locate_field(page, label, kind, hint=FIELD_HINTS.get(label),
                               product_id=product.get("productId"))
        if element is None:
            skipped.append(f"{label}(页面无此字段)")
            continue
        # 接口有数据就按接口值填写，不再因「页面已有值」而跳过——
        # 接口值应覆盖页面自动带出的值，保证以接口为准。

        try:
            if kind == "input":
                fill_input(page, element, label, value)
            elif kind == "cascading":
                # 级联值形如 "广东,广州"，按逗号拆成多级逐级选
                select_cascading(page, element, label,
                                 [v.strip() for v in str(value).split(",") if v.strip()])
            else:
                select_option(page, element, label, value)
            filled.append(label)
            page.runtime.log("form.field_filled", f"已填写 {label}", page.step,
                             productId=product.get("productId"), field=label, kind=kind)
        except Exception as exc:  # noqa: BLE001
            # 单个字段失败只记录，不中断整个上架
            skipped.append(f"{label}({exc})")
            page.runtime.log("form.field_skipped", f"{label} 填写失败: {exc}", page.step,
                             productId=product.get("productId"), field=label)
    return filled, skipped

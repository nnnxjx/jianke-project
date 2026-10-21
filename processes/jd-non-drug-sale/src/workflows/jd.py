"""京东商家后台非药商品页面对象；原生 DrissionPage 输入、选择、上传和点击。

选择器和步骤顺序来自 src/jd_drug_sale 的非药分支与 scripts/shelves/jd/jd-nondrug，
新旧后台（rcd-/jd- 前缀、vc-/shop- 组件）选择器并存，均可通过 inputs.selectors 覆盖。
"""
from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import os

from modules.catalog import FlowError

# ---- 用户日志过滤 ----
# 控制台只输出「用户能看懂的里程碑」日志（白名单 INFO）+ 所有 WARNING/ERROR；
# 其余（含 SYSTEM 的 excel/browser 日志、各类 started/completed 噪声）默认隐藏。
# 需要排查时设环境变量 JD_DEBUG=1 即可恢复 SDK 全量结构化输出。
_JD_DEBUG = os.environ.get("JD_DEBUG") == "1"

# 极简白名单：只保留用户真正需要看到的少量状态。
# WARNING/ERROR 不受白名单限制，始终打印（带「警告：/错误：」前缀）。
_USER_LOG_EVENTS = frozenset({
    "login.waiting", "login.detected", "login.opened",
    "product.started", "product.finished",
    "category.completed",
    "form.filled",
    "health.apply",
})

_CLEAN_INSTALLED = False


def install_clean_console():
    """接管 rpa_sdk 控制台输出：只打印白名单事件的「纯中文信息」，其余一律不打印。

    rpa_sdk 的日志有两条出口——runtime.log 与 runtime.logger（SDK 的 Logger，
    main.py 里 runtime.logger.step 就走这条）。二者最终都汇聚到
    rpa_sdk.log._Console.emit，因此在这里统一过滤，比分别包裹两个出口更可靠。
    JD_DEBUG=1 时跳过安装，保留 SDK 原始全量结构化输出，便于排查。
    幂等，重复调用安全。
    """
    global _CLEAN_INSTALLED
    if _CLEAN_INSTALLED:
        return
    _CLEAN_INSTALLED = True
    if _JD_DEBUG:
        return
    import sys
    from rpa_sdk import log as _rpa_log
    # 平台若以 JSON 格式采集日志，保持原始结构化输出，不破坏采集。
    if _rpa_log._config.get("format") == "json":
        return
    _Console = _rpa_log._Console
    _events = _USER_LOG_EVENTS

    def _emit(self, record):
        entry = record.entry
        level = entry.get("level")
        if level in ("WARNING", "ERROR", "CRITICAL"):
            prefix = "错误：" if level in ("ERROR", "CRITICAL") else "警告："
            line = f"{prefix}{entry.get('message', '')}"
        elif entry.get("event") in _events:
            line = entry.get("message", "")
        else:
            return
        stream = _rpa_log._config.get("stream") or sys.stdout
        try:
            stream.write(line + "\n")
            stream.flush()
        except (OSError, ValueError):
            pass

    _Console.emit = _emit

CATEGORY_URL = "https://wares-jdm.jd.com/ware/categorySelectNew?source=1"
HOME_URL = "https://shop.jd.com/jdm/home/"

SELECTORS = {
    "categoryContent": 'css:.vc-category-select__content',
    # 新版发品页默认落在「智能发品」，需先切「普通发品」标签才渲染类目选择组件
    "normalTab": 'xpath://*[normalize-space(text())="普通发品"]',
    "categorySearch": 'css:input[placeholder*="输入类目名称"]',
    "searchOptions": 'xpath://*[contains(@class,"dropdown")]//li | //*[@role="option"]',
    "next": 'xpath://button[contains(@class,"jd-button--primary") and (contains(.,"下一步") or contains(.,"确定") or contains(.,"确认"))]',
    "content": 'css:.content-box',
    "title": 'xpath://input[@name="title"]',
    "approval": 'xpath://label[contains(.,"批准文号")]/./following-sibling::div//input',
    "specSelect": 'xpath://label[contains(.,"规格信息")]/./following-sibling::div//div[contains(@class,"rcd-select")]',
    "specList": 'xpath://ul[contains(@class,"rcd-select-dropdown__list")]/li',
    "known": 'xpath://button[.="我知道了"]',
    "itemNum": 'xpath://div[@title="货号"]//input',
    # 商品基本信息区的型号与资质输入框；XPath 按货号的定位模式推断，
    # 如与实际页面不符，可由 inputs.selectors 覆盖校正
    "model": 'xpath://div[@title="型号"]//input',
    "qualification": 'xpath://div[@title="资质"]//input',
    "propertyPanel": 'xpath://div[@title="商品属性"]',
    "saleSpec": ('xpath://div[contains(@class,"sale-attr-wrap")]//div[contains(@class,"head") and contains(.,"规格")]'
                 '/parent::*//div[contains(@class,"components-list")]//div[contains(@class,"shop-form-item-tips")][1]//input'),
    "skuOtherInfo": 'xpath://div[@id="skuTable"]//button[contains(.,"其他信息")]',
    "merchantSkuItem": ('xpath://div[contains(@class,"rcd-popper") and @aria-hidden="false"]'
                        '//div[contains(@class,"column-item") and contains(normalize-space(.),"商家SKU")]'),
    "jdPrice": ('xpath://div[@id="skuTable"]//tbody[contains(@class,"render-content")]'
                '//tr[@data-index="0"]//div[contains(@class,"shop-jd-price")]//input'),
    "stock": ('xpath://div[@id="skuTable"]//tbody[contains(@class,"render-content")]'
              '//tr[@data-index="0"]//div[contains(@class,"shop-inventory")]//input'),
    "skuCode": ('xpath://div[@id="skuTable"]//tbody[contains(@class,"render-content")]'
                '//tr[@data-index="0"]//div[contains(@class,"shop-sku")]//input'),
    "imageSlot": 'xpath://div[@id="wareskuimg"]//ul/li[1]',
    "imageDialog": 'xpath://div[contains(@class,"shop-image-zone-dialog")]',
    "imageUpload": 'xpath://div[contains(@class,"shop-image-zone-dialog")]//input[@type="file"]',
    "imageThumbs": 'xpath://div[contains(@class,"shop-image-zone-dialog")]//li[contains(@class,"upload")]//img',
    "imageConfirm": 'xpath://div[contains(@class,"shop-image-zone-dialog")]//footer[contains(@class,"el-dialog__footer")]//button[contains(.,"确")]',
    "transport": 'xpath://div[@field="transportId"]//span[contains(@class,"rcd-input__suffix")]',
    "transportOption": ('xpath://div[@aria-hidden="false"]//li[contains(@class,"rcd-select-dropdown__item") '
                        'or contains(@class,"jd-select-dropdown__item")]'),
    "submit": 'xpath://div[@class="btn-box"]//button[.="提交并上架"]',
    # 「提交暂不上架」：与「提交并上架」同在底部按钮区，文案固定。
    # 先用 xpath，匹配不到时 publish() 会退回按按钮文字定位（见 SUBMIT_NOLIST_JS）。
    "submitNotList": 'xpath://div[@class="btn-box"]//button[normalize-space(.)="提交暂不上架"]',
    "confirmPublish": 'xpath://div[contains(@class,"stroneModel")]//div[@slot="footer"]//button[contains(.,"发布商品") or contains(.,"直接发布")]',
    "success": 'xpath://*[self::h1 or self::h2 or self::div][normalize-space(.)="商品发布成功" or normalize-space(.)="发布成功"]',
}

COLUMN_SNAPSHOT = """
const column = document.querySelectorAll('.vc-category-select__content > .vc-category-column')[arguments[0] - 1];
if (!column) { return null; }
const names = [...column.querySelectorAll('.vc-category-column__name')].map(n => n.textContent.trim()).filter(Boolean);
return {count: names.length, text: names.join('|')};
"""


def xpath_literal(value):
    if "'" not in value:
        return "'" + value + "'"
    return 'concat(' + ',"\'",'.join("'" + part + "'" for part in value.split("'")) + ')'


def column_xpath(index):
    return ('xpath:(//div[contains(@class,"vc-category-select__content")]'
            f'/div[contains(@class,"vc-category-column")])[{index}]')


def column_item_xpath(index, name):
    literal = xpath_literal(name)
    return (f"{column_xpath(index)}"
            f'//div[contains(@class,"vc-category-column__name") and normalize-space()={literal}]'
            '/ancestor::div[contains(@class,"vc-category-column__item")]')


def category_key(levels):
    """把类目路径归一化成可比较的字符串。

    页面候选行带装饰，必须全部剥掉才能精确匹配（实测截图）：
      医疗保健[9192] > 保健器械[9197] > 养生器械[1508] ?
      医疗保健[9192] > 保健器械[9197] > 养生器械[1508] ①
    其中 [9192] 是类目ID，行尾的 ① / ? 是 JD 的序号或帮助图标。

    为什么不逐个列举要剥的字符，而是按白名单收窄：
    实测目标串里出现过 \\s 剥不掉的不可见字符（日志里「养生 器械」
    中间那个空格就是），JD 会在长文案里插各种零宽/不可见字符做断行。
    列举法永远补不全，干脆只留中英数字，其余一律剥掉——
    类目名本身就是中文（或极少数字），不会误伤。
    """
    text = "".join(levels)
    text = re.sub(r"\[[^\]]*\]", "", text)                     # 类目ID [9192]（含数字）
    return re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]", "", text)      # 只留中英数字


# 搜索式选类目：在结果里按「归一化后完全相等的完整路径」找选项并打标记。
#
# 为什么不用原 searchOptions 选择器（//li | //*[@role="option"]）：
# 实测结果行既不是 li 也没有 role=option，page.eles 返回空列表，
# 于是 match_option 永远返回 None。改为按业务文案（完整类目路径）定位，
# 不猜类名——和「列展示」浮层、健康标品对话框验证过的思路一致。
CATEGORY_OPTION_JS = """
const want = __LEVELS__;
const norm = s => (s || '').replace(/\\s+/g, '');
// 与 Python 侧 category_key 同一套规则：先剥类目ID整块（含里面的数字），
// 再只留中英数字。白名单收窄而非列举要剥的字符——JD 会在长文案里插
// 各种不可见字符（实测 \\s 都剥不掉的零宽空格），列举法补不全。
const strip = s => (s || '')
  .replace(/\\[[^\\]]*\\]/g, '')
  .replace(/[^0-9a-zA-Z\\u4e00-\\u9fff]/g, '');
const target = want.map(strip).join('');
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const cands = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => strip(n.textContent) === target);
if (!cands.length) return {state: 'notfound', want: target,
                           // 归一化后仍残留的非中英数字字符：一眼看出是什么在作怪
                           // （之前「养生 器械」中间那个空格就是这么定位的）
                           oddChars: [...new Set([...target, ...want.join('')]
                             .filter(c => !/[0-9a-zA-Z\\u4e00-\\u9fff]/.test(c))
                             .map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase()))],
                           // 含末级类目名的可见元素：确认结果行的真实结构/文案
                           near: [...document.querySelectorAll('body *')].filter(vis)
                             .map(n => norm(n.textContent))
                             .filter(t => t.includes(norm(want[want.length - 1])) && t.length <= 80)
                             .slice(0, 10)};
// 文字可能被拆成多个节点，取最深的匹配；再向上找可点的行
// （结果行常是「类目路径 + 更多>」的组合，文字节点本身不一定可点）
const hit = cands.reduce((a, b) => (a.contains(b) ? b : a));
const row = hit.closest('li, [role="option"], [role="row"], [class*="item"], [class*="option"], div') || hit;
row.setAttribute('data-category-option', '1');
return {state: 'ok', text: norm(row.textContent).slice(0, 80)};
"""


def property_xpath(field):
    literal = xpath_literal(field)
    old = (f'//div[@title="商品属性"]//span[@title={literal}]/parent::*/parent::*/'
           'div[contains(concat(" ",normalize-space(@class)," ")," rcd-form-item__content ")]')
    new = ('//div[@title="商品属性"]//div[contains(concat(" ",normalize-space(@class)," ")," shop-dynamic-component ")]'
           '[div[contains(concat(" ",normalize-space(@class)," ")," shop-dynamic-component-title ")]'
           f'/span[normalize-space()={literal}]]'
           '/div[contains(concat(" ",normalize-space(@class)," ")," shop-form-item-tips ")]')
    return f"xpath:({old} | {new})"


def dropdown_option_xpath(value):
    literal = xpath_literal(value)
    return ('xpath://div[@aria-hidden="false"]'
            '//*[contains(@class,"rcd-select-dropdown") or contains(@class,"jd-select-dropdown")]'
            f'//li[normalize-space(.)={literal}]')


class JdPage:
    def __init__(self, page, runtime, timeout=40, selectors=None):
        self.page, self.runtime = page, runtime
        install_clean_console()
        self.timeout = timeout
        self.selectors = {**SELECTORS, **(selectors or {})}
        self.step = "category"

    def find(self, key, timeout=0.1):
        return self.page.ele(self.selectors.get(key, key), timeout=timeout)

    def run_js(self, script, *args):
        """转发到底层页面：basic_form 的诊断与定位都要用 JS。

        必须带 *args——run_js 的额外参数会通过 arguments 传进 JS
        （拖拽上传就是把图片 base64 这么带进去的）。
        """
        return self.page.run_js(script, *args)

    def ele(self, loc, timeout=None):
        """按 css/xpath 定位元素（不经过 SELECTORS）。"""
        return self.page.ele(loc, timeout=timeout)

    def wait(self, predicate, message, timeout=None):
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(.25)
        raise FlowError("PAGE_TIMEOUT", message)

    def visible(self, key):
        element = self.find(key)
        return element if element and element.states.is_displayed else None

    def ready(self, key):
        element = self.visible(key)
        return element if element and element.states.is_enabled and element.attr("aria-disabled") != "true" and "disabled" not in (element.attr("class") or "").lower() else None

    def click(self, key):
        element = self.wait(lambda: self.ready(key), f"等待可点击控件超时：{key}")
        if element.click() is False:
            raise FlowError("PAGE_LAYOUT_CHANGED", f"点击失败：{key}")

    def fill(self, key, value, exact=True):
        element = self.wait(lambda: self.ready(key), f"等待输入框超时：{key}")
        element.input(str(value), clear=True)
        element.run_js("this.blur()")
        if exact:
            # 去空白后比对：页面（或输入过程）会在中西文/数字边界插入空格，
            # 如「西域霸王」回读成「西 域霸王」，严格相等会误报回读不一致。
            # 仍能发现真正的截断（京东标题 60 字上限）与未生效。
            want = re.sub(r"\s+", "", str(value))
            try:
                self.wait(lambda: re.sub(r"\s+", "", element.value or "") == want,
                          f"输入回读不一致：{key}")
            except Exception:
                # 打出实际回读值，区分「被页面加工」与「根本没写进去」
                self.runtime.log("form.fill_mismatch", f"{key} 回读不一致", self.step,
                                 level="WARNING", field=key,
                                 expected=str(value), actual=element.value)
                raise
        else:
            # 京东价格/库存输入会被页面格式化，只确认值已写入。
            self.wait(lambda: (element.value or "").strip() != "", f"输入未生效：{key}")

    def press_escape(self):
        """真实 Escape 键，关闭浮层/弹窗。

        不能用 document.body.click()：那是 JS 合成点击，京东自研组件完全忽略
        （与下拉框枚举值踩的是同一个坑——合成事件一律无效）。
        key_down/key_up 走 CDP 输入管线，组件才收得到。
        """
        actions = self.page.actions
        actions.key_down('Escape')
        actions.key_up('Escape')

    def snapshot(self, index):
        return self.page.run_js(COLUMN_SNAPSHOT, index)

    def level(self, index, name, next_index=None):
        self.wait(lambda: self.find(column_xpath(index)), f"第 {index} 级类目列未出现")
        before = self.snapshot(next_index) if next_index else None
        element = self.wait(lambda: self.ready(column_item_xpath(index, name)), f"未找到第 {index} 级类目：{name}")
        if element.click() is False:
            raise FlowError("PAGE_LAYOUT_CHANGED", f"类目点击失败：{name}")
        if not next_index:
            return

        def loaded():
            current = self.snapshot(next_index)
            return bool(current and current.get("count", 0) > 0 and current != before)

        self.wait(loaded, f"第 {next_index} 级类目未加载")

    def logged_in(self):
        url = urlparse(self.page.url)
        return "passport.jd.com" not in (url.hostname or "") and "login" not in url.path.lower()

    def login(self, timeout=600):
        """打开商家后台；未登录时提示人工登录并等待，登录后自动继续。"""
        self.step = "login"
        self.page.get(HOME_URL)
        self.runtime.log("login.waiting", "请在浏览器完成店铺登录，登录后流程将自动继续", self.step)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.logged_in():
                self.runtime.log("login.detected", "已检测到店铺登录状态", self.step)
                return
            time.sleep(2)
        raise FlowError("LOGIN_TIMEOUT", "等待店铺登录超时，请重新运行")

    def category(self, product):
        self.step = "category"
        self.page.get(CATEGORY_URL)
        # 新版发品页默认落在「智能发品」，需先切「普通发品」才渲染类目选择组件；
        # 旧页面没有该标签，找不到就跳过（tab 异常不阻断，由后续等待给出明确错误）
        tab = self.find("normalTab", timeout=3)
        if tab:
            try:
                if tab.click() is False:
                    self.runtime.log("category.tab_failed", "普通发品标签点击失败",
                                     self.step, level="WARNING")
            except Exception as exc:
                self.runtime.log("category.tab_failed", f"普通发品标签点击异常: {exc}",
                                 self.step, level="WARNING")
        self.wait(lambda: self.visible("categoryContent"), "类目选择页未加载")
        levels = product["categories"]
        if not self.search_category(levels):
            for index, name in enumerate(levels, 1):
                self.level(index, name, index + 1 if index < len(levels) else None)
        self.click("next")
        self.wait(lambda: self.visible("content"), "确认类目后未进入商品编辑页")
        self.runtime.log("category.selected", "类目已选择并进入商品编辑页", self.step,
                         productId=product["productId"], category=" > ".join(levels))

    def search_category(self, levels):
        """搜索式选类目：输入末级类目名，按完整路径精确匹配候选行。失败回退逐级点选。"""
        search = self.visible("categorySearch")
        if not search:
            return False
        try:
            search.input(levels[-1], clear=True)
            time.sleep(0.8)                       # 搜索结果异步渲染
            info = self.page.run_js(
                CATEGORY_OPTION_JS.replace("__LEVELS__", json.dumps(list(levels))))
            if not (isinstance(info, dict) and info.get("state") == "ok"):
                raise FlowError("PAGE_TIMEOUT",
                                f"搜索结果没有完全匹配的类目（目标 {info.get('want')}，"
                                f"残留字符 {info.get('oddChars')}，"
                                f"页面含末级类目名的元素 {info.get('near')}）")
            option = self.ele('css:[data-category-option="1"]', timeout=2)
            if not option or option.click() is False:
                raise FlowError("PAGE_LAYOUT_CHANGED", "搜索类目点击失败")
            self.runtime.log("category.searched", "通过搜索选中类目", self.step,
                             category=" > ".join(levels), matched=info.get("text"))
            return True
        except Exception as exc:  # noqa: BLE001
            # 捕 Exception 而不只是 FlowError：run_js 抛的是 DrissionPage 的
            # JS 运行时错误（不是 FlowError），只捕 FlowError 会让 JS 一崩就
            # 中断整个上架流程，根本走不到逐级点选这个兜底。
            # 搜索只是加速手段，任何失败都该退回逐级点选。
            self.runtime.log("category.search_fallback", f"搜索式选类目失败，回退逐级点选：{exc}",
                             self.step, level="WARNING")
            self.page.get(CATEGORY_URL)          # 重载页面，清掉搜索框残留状态
            self.wait(lambda: self.visible("categoryContent"), "类目选择页未加载")
            return False

    def spec(self, product):
        if not self.visible("specSelect"):
            return
        self.step = "spec"
        self.click("specSelect")
        options = self.wait(lambda: self.page.eles(self.selectors["specList"]) or None, "规格信息下拉未出现")
        texts = [item.text.strip() for item in options]
        if not texts or texts[0] == "无可选规格信息":
            raise FlowError("SPEC_NOT_FOUND", "无可选规格信息")
        target = product.get("productSpec", "")
        chosen = None
        for item, value in zip(options, texts):
            if target and (value == target or target in value):
                chosen = item
                break
        if chosen is None:
            raise FlowError("SPEC_NOT_FOUND", f"规格信息中不存在：{target or '空规格'}")
        if chosen.click() is False:
            raise FlowError("PAGE_LAYOUT_CHANGED", "规格信息选择失败")
        self.runtime.log("spec.selected", "规格信息已选择", self.step, productId=product["productId"], spec=target)

    def properties(self, product):
        """商品属性区：按 attributes 逐字段填。

        定位用 locate_field_auto（按 label 文字 + 控件类型让页面自己判），
        不再用 property_xpath 那两套写死的 xpath 变体——JD 改版时两套
        同时失效，而 label 文字是业务文案，比 class 稳得多。

        这样不同类目的字段不一样也能定位：接口给什么字段，就按那个字段名
        去找，与该类目有哪些字段完全解耦。scope 限定在「商品属性」区，
        避免同名字段（如「品牌」在基本信息区也有一个）撞车。

        返回 (filled, skipped)。
        """
        from modules.basic_form import (fill_input, locate_field_auto,
                                        select_option, field_has_value)
        self.step = "properties"
        filled, skipped = [], []
        for field, value in (product.get("attributes") or {}).items():
            try:
                element, kind = locate_field_auto(self, field,
                                                  product_id=product.get("productId"),
                                                  scope="商品属性")
                if element is None:
                    skipped.append(f"{field}(页面无此字段)")
                    continue
                # 取值以「接口」为准：value 来自 attributes（接口）。
                # 接口给了值就按接口填写，覆盖页面自动带出的值；
                # 接口值为空才保留页面现状，都无则记为未填。
                value = "" if value is None else str(value)
                if not value.strip():
                    if field_has_value(self, field):
                        self.runtime.log("properties.field_skip",
                                         f"{field} 接口无数据且页面已有值，保留页面值",
                                         self.step, field=field)
                        continue
                    skipped.append(f"{field}(接口无值)")
                    continue
                if kind == "select":
                    select_option(self, element, field, value)
                else:
                    fill_input(self, element, field, value)
                filled.append(field)
            except Exception as exc:  # noqa: BLE001
                # 单字段失败不中断：属性字段随类目/店铺差异极大，
                # 缺一两项不该阻断上架（之前一失败就抛 FlowError 掀翻整个 form）
                skipped.append(f"{field}({exc})")
                self.runtime.log("properties.field_skipped", f"{field} 填写失败: {exc}",
                                 self.step, level="WARNING", field=field)
        self.runtime.log("properties.filled", "商品属性填写完成", self.step,
                         filled="、".join(filled) or "无",
                         skipped="、".join(skipped) or "无",
                         productId=product.get("productId"))
        return filled, skipped

    def sale_spec(self, product):
        if not product.get("spec") or not self.visible("saleSpec"):
            return
        self.step = "spec"
        self.fill("saleSpec", product["spec"])

    # 「列展示」浮层里定位「商家SKU」勾选项。
    #
    # 为什么不沿用以类名为主的 xpath（rcd-popper / column-item）：实测该浮层
    # 的真实结构是 category-strategy-box，类名和 aria-hidden 都猜错过两轮。
    # 改为按文字精确匹配，并限定在浮层内——表格里也有「商家SKU」表头文字，
    # 不限范围会点到表头去。浮层靠「列展示」「取消勾选」两个特征文字识别，
    # 这两个词是业务文案，比类名稳定得多。
    MERCHANT_SKU_LOCATE_JS = """
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const popups = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /列展示|取消勾选/.test(n.textContent || ''));
if (!popups.length) return {state: 'no-popup'};
// 取最外层那个：内层元素文本被外层包含，reduce 保留祖先
const popup = popups.reduce((a, b) => (a.contains(b) ? a : b));
const cands = [...popup.querySelectorAll('*')].filter(n => norm(n.textContent) === '商家SKU');
if (!cands.length) return {state: 'not-found',
                           popupClass: (popup.className || '').toString().slice(0, 80),
                           popupTexts: [...popup.querySelectorAll('*')]
                             .filter(n => n.children.length === 0)
                             .map(n => (n.textContent || '').trim()).filter(Boolean).slice(0, 30)};
// 文字可能被拆成多个 span，取最深的匹配节点
const target = cands.reduce((a, b) => (a.contains(b) ? b : a));
// 勾选要点整行/label，点文字节点本身常常无效
const clickable = target.closest('label') || target.parentElement || target;
const box = clickable.querySelector('input[type="checkbox"], input[type="radio"]');
clickable.setAttribute('data-merchant-sku', '1');
return {state: 'ok',
        checked: box ? !!box.checked : null,
        tag: clickable.tagName.toLowerCase(),
        cls: (clickable.className || '').toString().slice(0, 80),
        text: (clickable.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 40)};
"""

    def _toggle_merchant_sku(self):
        """勾选 SKU 表「列展示」里的「商家SKU」列，返回是否已勾选。

        定位不到只告警不抛错：价格和库存仍可填写，不该让整单卡在这一列上。
        """
        info = self.page.run_js(self.MERCHANT_SKU_LOCATE_JS)
        if not isinstance(info, dict) or info.get("state") != "ok":
            self.runtime.log("sku.merchant_sku_miss", f"未定位到商家SKU列: {info}",
                             self.step, level="WARNING")
            return False
        if info.get("checked"):
            return True                     # 已勾选，无需点击
        self.page.ele('css:[data-merchant-sku="1"]').click()
        self.runtime.log("sku.merchant_sku_checked", "已勾选商家SKU列", self.step,
                         target=info.get("cls"), text=info.get("text"))
        return True

    def sku(self, product):
        self.step = "sku"
        if self.visible("skuOtherInfo"):
            self.click("skuOtherInfo")
            self._toggle_merchant_sku()
            # 必须关掉「列展示」浮层：它会遮挡主图上传区，
            # 之前用 document.body.click()（JS 合成点击）关不掉，
            # 导致下一步 imageSlot 点击一直超时
            self.press_escape()
        for key, value in (("jdPrice", product["jdPrice"]), ("stock", product["stock"]), ("skuCode", product["skuCode"])):
            if self.visible(key):
                self.fill(key, value, exact=False)
        self.runtime.log("sku.filled", "SKU 价格、库存和商家编码填写完成", self.step,
                         productId=product["productId"], jdPrice=product["jdPrice"], stock=product["stock"])

    # 主图上传控件定位。新版页面没有 #wareskuimg，也没有图片空间弹窗和确认按钮，
    # 改为「拖拽区 + 隐藏 file input」结构（诊断见 form.image_area）：
    #   容器 shop-img-upload-dragdrop（文案「将文件或图片拖到此处上传」），
    #   内含 input[type=file]（vis=False 属正常）。
    #
    # 必须按容器定位，不能按 accept 过滤：页面上有 6 个 file input，
    # 主图区那个的 accept 反而是最宽的 image/*,audio/*,video/*,text/*，
    # 而 .jpeg/.jpg/.png 那几个是规格图/SKU 图用的（实测选错过，白等 120s）。
    IMAGE_INPUT_JS = """
const zone = document.querySelector('.shop-img-upload-dragdrop')
          || document.querySelector('[class*="shop-img-upload"]')
          || document.querySelector('[class*="dragdrop"]');
if (!zone) return {state: 'notfound', reason: 'no-zone'};
const input = zone.querySelector('input[type="file"]');
if (!input) return {state: 'notfound', reason: 'no-input-in-zone',
                    zoneCls: (zone.className || '').toString().slice(0, 60)};
input.setAttribute('data-main-image-input', '1');
return {state: 'ok',
        accept: (input.getAttribute('accept') || '').slice(0, 40),
        zoneCls: (zone.className || '').toString().slice(0, 60),
        zoneText: (zone.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 40)};
"""

    # 上传进度：主图区（.shop-img-upload）里出现几张 img。
    # 不能找 [class*="dragdrop"]——那是 display:none 的隐藏容器，
    # 永远不会有 img，用它会一直等到超时（实测卡过 120s）。
    # 上传成功后，li.shop-img-upload__main 占位会被替换成含 img 的图片卡片。
    IMAGE_PROGRESS_JS = """
const zone = document.querySelector('.shop-img-upload')
          || document.querySelector('[class*="shop-img-upload"]')
          || document.querySelector('[class*="dragdrop"]');
if (!zone) return {zoneFound: false, imgCount: 0};
return {zoneFound: true, imgCount: zone.querySelectorAll('img').length,
        cls: (zone.className || '').toString().slice(0, 50),
        // 主图占位是否已被替换（没有「* 主图」文字说明替换成功）
        stillPlaceholder: /主图/.test(zone.textContent || '')};
"""

    # 模拟拖拽上传。用于 CDP setFileInputFiles 对 Vue file input 无效的场景
    # （实测 fileCount 恒为 0，见 form.image_progress 诊断）。
    #
    # 京东主图区本身就是拖拽上传（jd-upload-dragger，文案「将文件或图片拖到此处上传」），
    # 所以这条路不是 hack，而是页面的主路径。JS 构造的 File 可以放进 DataTransfer，
    # 无需读取本地路径——浏览器安全限制下 JS 读不了磁盘，文件内容由 Python 转 base64 带入。
    IMAGE_DROP_JS = """
const payload = (arguments[0] || {}).items || [];
const zone = document.querySelector('.shop-img-upload-dragdrop')
          || document.querySelector('[class*="dragdrop"]');
if (!zone) return {ok: false, reason: 'no-zone'};
const dt = new DataTransfer();
let added = 0;
for (const item of payload) {
  const bin = atob(item.data);
  const buf = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
  dt.items.add(new File([buf], item.name, {type: item.type}));
  added++;
}
// 先 dragenter/dragover：不少组件要求这两步才认 drop
const opts = {bubbles: true, cancelable: true, dataTransfer: dt};
zone.dispatchEvent(new DragEvent('dragenter', opts));
zone.dispatchEvent(new DragEvent('dragover', opts));
zone.dispatchEvent(new DragEvent('drop', opts));
return {ok: true, added: added, dtFiles: dt.files.length};
"""

    # input() 后自查：files 是否真的写进去了。
    # 查全部 file input 而不是只查带标记的那个——事件方式写入的是
    # backendNodeId 对应的 input，与预先打标记的不一定是同一个，
    # 只查一个会误报 fileCount=0（实测踩过）。
    IMAGE_CHECK_JS = """
const inputs = [...document.querySelectorAll('input[type="file"]')];
return {total: inputs.length,
        counts: inputs.map(i => (i.files ? i.files.length : -1)),
        maxCount: inputs.reduce((m, i) => Math.max(m, i.files ? i.files.length : 0), 0)};
"""

    # 主图上传项。真实 DOM（images.dom_dump 确认）：
    #   <ul class="shop-img-upload__upload">
    #     <li class="shop-img-upload__upload-logo shop-img-upload__main is-main ...">
    #       <div class="shop-img-upload__text"><span>* 主图</span></div>
    #     </li>
    #   </ul>
    # 注意：.shop-img-upload-dragdrop 是 display:none 的隐藏容器，
    # 之前所有基于它的定位/hover/setFileInputFiles 全落在隐藏元素上，
    # 这就是 fileCount 恒 0 的根源。要点的就是上面那个 li。
    IMAGE_UPLOAD_ITEM_JS = """
const item = document.querySelector('li.shop-img-upload__main')
         || document.querySelector('li.shop-img-upload__upload-logo')
         || document.querySelector('.shop-img-upload__text');
if (!item) return {state: 'notfound'};
const link = item.closest('li') || item;
const r = link.getBoundingClientRect();
if (r.width <= 0 || r.height <= 0) return {state: 'invisible',
                                          itemCls: (link.className || '').toString().slice(0, 60)};
link.setAttribute('data-image-upload-item', '1');
return {state: 'ok', cls: (link.className || '').toString().slice(0, 70),
        rect: {w: Math.round(r.width), h: Math.round(r.height)}};
"""

    # 「图片空间」对话框：含该文字、且带 aria-modal 或 dialog/modal/drawer 类的可见容器。
    IMAGE_SPACE_DIALOG_JS = """
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const cls = n => (n.className || '').toString();
const cands = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test((n.textContent || '').trim()))
  .filter(n => n.getAttribute('aria-modal') === 'true'
              || /dialog|modal|drawer/.test(cls(n)));
if (!cands.length) return {found: false};
const dlg = cands.reduce((a, b) => (a.contains(b) ? a : b));   // 取最外层容器
return {found: true, cls: cls(dlg).slice(0, 70),
        text: (dlg.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 40)};
"""

    # 「本地上传」按钮：必须限定在图片空间对话框内找。
    # 它就在该对话框右上角（截图确认），主页面 hover 菜单里那个是同名不同物
    # ——之前在全页面找，点中的是别的东西，6s 等不到 fileChooserOpened。
    IMAGE_LOCAL_UPLOAD_JS = """
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cls = n => (n.className || '').toString();
// 先定位对话框，再在它内部找「本地上传」
const dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test((n.textContent || '').trim()))
  .filter(n => n.getAttribute('aria-modal') === 'true'
              || /dialog|modal|drawer/.test(cls(n)));
if (!dlgs.length) return {state: 'no-dialog'};
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
const cands = [...dlg.querySelectorAll('*')].filter(vis)
  .filter(n => norm(n.textContent) === '本地上传');
if (!cands.length) return {state: 'notfound',
                           dlgCls: cls(dlg).slice(0, 60),
                           // 对话框内全部短文本，便于确认按钮到底叫什么
                           texts: [...dlg.querySelectorAll('*')].filter(vis)
                             .map(n => norm(n.textContent))
                             .filter(t => t && t.length <= 6).slice(0, 20)};
const target = cands.reduce((a, b) => (a.contains(b) ? b : a));
const clickable = target.closest('button, li, [role="menuitem"], [class*="btn"], [class*="item"]')
                 || target.parentElement || target;
clickable.setAttribute('data-local-upload', '1');
return {state: 'ok', tag: clickable.tagName.toLowerCase(),
        cls: cls(clickable).slice(0, 60),
        text: (clickable.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 30)};
"""

    def _dump_image_dom(self):
        """主图区完整 DOM dump——选对选择器的唯一依据。

        前面多轮都在猜类名（dragdrop / upload-item / dragger / sortable-list...），
        没有一次拿到过完整结构，所以轮轮落空、白白消耗。这里一次性把主图区
        HTML 打全，据此写对选择器，不再试错。
        """
        try:
            info = self.run_js("""
const cls = n => (n.className || '').toString();
const scope = document.querySelector('[class*="shop-img-upload"]')
           || document.querySelector('[class*="image-upload"]')
           || document.querySelector('[class*="upload"]');
if (!scope) return {found: false, reason: 'no-scope'};
// 向上找到第一个有宽度的祖先，确保 dump 到的是可见的那一棵
let root = scope;
while (root && root.getBoundingClientRect().width <= 0) root = root.parentElement;
if (!root) root = scope;
return {found: true,
        rootTag: root.tagName.toLowerCase(),
        rootCls: cls(root).slice(0, 80),
        rootRect: (() => { const r = root.getBoundingClientRect();
                           return {w: Math.round(r.width), h: Math.round(r.height)}; })(),
        html: root.outerHTML.slice(0, 3500)};
""")
            self.runtime.log("images.dom_dump",
                             f"主图区 DOM: found={info.get('found')} cls={info.get('rootCls')} "
                             f"size={info.get('rootRect')}", self.step, level="INFO")
            return info
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("images.dom_dump", f"失败: {exc}", self.step, level="WARNING")
            return None

    def images(self, product, files):
        self.step = "images"
        if not files:
            raise FlowError("PRODUCT_DATA_INVALID", "商品没有可上传主图")
        # 先把主图区真实 DOM 打出来：前面多轮都在猜类名，轮轮落空，
        # 有了完整 HTML 才能一次写对选择器，不再试错
        self._dump_image_dom()
        # 新版主图区：直接把文件喂给隐藏的 file input，无需点击、无需确认弹窗
        info = self.run_js(self.IMAGE_INPUT_JS)
        if not isinstance(info, dict) or info.get("state") != "ok":
            self._dump_image_area()
            raise FlowError("PAGE_LAYOUT_CHANGED", "未找到主图上传控件")
        upload = self.ele('css:[data-main-image-input="1"]', timeout=2)
        if not upload:
            self._dump_image_area()
            raise FlowError("PAGE_LAYOUT_CHANGED", "主图上传控件定位后取不到")

        # 方式一：CDP 写入隐藏的 file input。
        # DrissionPage 的 input() 用「元素创建时缓存的 backendNodeId」，
        # 对京东这个 Vue 管理的 input 实测无效（fileCount 恒 0）。
        # 所以除了 input()，再试「现场 querySelector 拿 nodeId」这种方式，
        # 每一步都自查 fileCount，任一通过即止，绝不白等 120 秒。
        cdp_ok = False
        try:
            upload.input(files)
            check = self.run_js(self.IMAGE_CHECK_JS) or {}
            cdp_ok = check.get("maxCount", 0) >= len(files)
            self.runtime.log("images.cdp_try", "input()(backendNodeId)",
                             self.step, level="INFO", counts=check.get("counts"))
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("images.cdp_error", f"input() 异常: {exc}", self.step, level="WARNING")

        if not cdp_ok:
            cdp_ok = self._set_files_by_node_id(files)

        if not cdp_ok:
            # 方式三：点「本地上传」菜单项激活 input 后再写。
            # 页面主图区的上传入口是菜单，input 未经它激活不接受文件
            # （前两种方式 fileCount 恒 0 的原因）。
            local = self._upload_via_local_button(files)
            cdp_ok = bool(local.get("ok"))
            if not cdp_ok:
                self.runtime.log("images.local_upload_failed", f"「本地上传」方式失败: {local}",
                                 self.step, level="WARNING")

        if not cdp_ok:
            # 方式四：模拟拖拽。京东主图区本身就是拖拽上传
            # （jd-upload-dragger），这是页面的主路径而非 hack。
            self.runtime.log("images.cdp_failed", "CDP 写入无效，降级为模拟拖拽",
                             self.step, level="INFO")
            dropped = self._drop_main_images(files)
            if not isinstance(dropped, dict) or not dropped.get("ok"):
                self._dump_image_progress()
                raise FlowError("IMAGE_UPLOAD_FAILED", f"模拟拖拽失败: {dropped}")
            self.runtime.log("images.dropped", "已派发拖拽事件", self.step,
                             added=dropped.get("added"), dtFiles=dropped.get("dtFiles"))

        # 图片空间对话框可能还开着（走「本地上传」那条路时）：图片此刻只是
        # 在网格里，必须勾选本次上传的那几张后点「确定」才会真正设为主图
        # （截图确认底部显示「已选0个，可选10个」，且网格里混着店铺全部历史图）。
        # 对话框不在就直接跳过，不算失败。
        self._pick_and_confirm_images(files)

        def uploaded():
            progress = self.run_js(self.IMAGE_PROGRESS_JS)
            return isinstance(progress, dict) and progress.get("imgCount", 0) >= len(files)

        try:
            self.wait(uploaded, "主图上传未完成", timeout=max(self.timeout, 120))
        except Exception:
            # 超时先看清真实状态再抛：input 是否生效、img 渲染在哪、有无报错
            self._dump_image_progress()
            raise
        self.runtime.log("images.uploaded", "商品主图上传完成", self.step,
                         count=len(files), accept=info.get("accept"),
                         zone=info.get("zoneCls"), productId=product["productId"])

    def _find_upload_menu_trigger(self):
        """用真实鼠标逐个 hover，找到能唤出「本地上传」菜单的那个元素。

        为什么不猜：菜单是 hover 触发，但触发元素一直定位不准——
        .shop-img-upload-dragdrop 是零尺寸，其父级 shop-img-upload 是
        1552x92 的横条，hover 它们都不浮菜单，「＋ 主图」卡片也不在这棵子树里
        （实测 tree.kids 为空）。与其继续猜，不如把主图区附近所有中等尺寸的
        可见元素逐个 hover 一遍，用真实鼠标（走 CDP 输入管线，
        合成事件对京东组件无效已反复验证），谁能让菜单出现就记谁。

        return: (命中的候选 dict 或 None, 全部候选 list)
        """
        cands = self.run_js("""
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const scope = document.querySelector('[class*="shop-img-upload"]');
if (!scope) return [];
// 向上几级，把主图卡片（可能是兄弟节点）纳入候选范围
let root = scope;
for (let i = 0; i < 3 && root.parentElement; i++) root = root.parentElement;
return [...root.querySelectorAll('*')].filter(vis)
  .filter(n => { const r = n.getBoundingClientRect();
                 return r.width >= 60 && r.width <= 400 && r.height >= 60 && r.height <= 400; })
  .map((n, i) => {
    n.setAttribute('data-hover-cand', String(i));
    const r = n.getBoundingClientRect();
    return {idx: i, tag: n.tagName.toLowerCase(),
            cls: (n.className || '').toString().slice(0, 45),
            w: Math.round(r.width), h: Math.round(r.height),
            text: (n.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 16)};
  }).slice(0, 40);
""")
        if not isinstance(cands, list) or not cands:
            return None, []
        for cand in cands:
            el = self.ele(f'css:[data-hover-cand="{cand["idx"]}"]', timeout=1)
            if not el:
                continue
            try:
                self.page.actions.move_to(el, duration=0.15)
            except Exception:  # noqa: BLE001
                continue
            time.sleep(0.35)
            found = self.run_js(self.IMAGE_LOCAL_UPLOAD_JS)
            if isinstance(found, dict) and found.get("state") == "ok":
                self.runtime.log("images.menu_trigger",
                                 f"hover 命中: {cand.get('cls')}", self.step,
                                 rect={"w": cand.get("w"), "h": cand.get("h")},
                                 text=cand.get("text"), tried=cand.get("idx"))
                return cand, cands
        return None, cands

    def _click_upload_submenu(self):
        """「本地上传」是下拉触发器，展开后子项是「上传图片」「上传文件夹」
        （截图确认）。真正的文件选择器在「上传图片」上，点它并返回是否点到。

        必须限定在图片空间对话框内找：全页面搜「上传图片」会命中别处的
        同名元素（实测点中了主图上传项自己 cls=shop-img-upload__main，
        白等 8 秒没事件）。对话框用 aria-modal + 「图片空间」文字识别。
        """
        info = self.run_js("""
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cls = n => (n.className || '').toString();
const dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test((n.textContent || '').trim()))
  .filter(n => n.getAttribute('aria-modal') === 'true' || /dialog|modal|overlay/.test(cls(n)));
if (!dlgs.length) return {state: 'no-dialog'};
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
const cands = [...dlg.querySelectorAll('*')].filter(vis)
  .filter(n => /^上传(图片|文件夹|文件)$/.test(norm(n.textContent)));
if (!cands.length) return {state: 'notfound',
                           dlgTexts: [...dlg.querySelectorAll('*')].filter(vis)
                             .map(n => norm(n.textContent))
                             .filter(t => t && t.length <= 6).slice(0, 20)};
const target = cands.reduce((a, b) => (a.contains(b) ? b : a));
const clickable = target.closest('button, [role="menuitem"], li, [class*="item"]') || target;
clickable.setAttribute('data-upload-sub', '1');
return {state: 'ok', text: norm(target.textContent),
        cls: cls(clickable).slice(0, 60),
        // 自检：点的一定得在对话框里，跑出去就是又选错了
        inDialog: dlg.contains(clickable)};
""")
        if not isinstance(info, dict) or info.get("state") != "ok":
            self.runtime.log("images.local_upload", f"子菜单定位失败: {info}",
                             self.step, level="WARNING")
            return False
        if not info.get("inDialog"):
            self.runtime.log("images.local_upload",
                             f"子菜单定位到对话框外: {info}", self.step, level="WARNING")
            return False
        sub = self.ele('css:[data-upload-sub="1"]', timeout=2)
        if not sub:
            return False
        self.runtime.log("images.local_upload", f"点子菜单: {info.get('text')}",
                         self.step, cls=info.get("cls"))
        sub.click()
        return True

    def _pick_and_confirm_images(self, files):
        """勾选本次上传的那几张图，再点「确定」。

        两个关键点：
          - 图片空间网格里是店铺全部历史图片（截图可见几十张），
            绝不能按顺序勾前 N 张——那会选到旧图。必须按文件名匹配
            本次上传的那些。
          - 上传成功后图片只是进入网格，底部显示「已选0个，可选10个」，
            必须勾选后点确定才会真正设为主图。
        对话框没开着（走的是拖拽上传那条路）时直接返回，不算失败。
        """
        import json as _json
        names = [Path(f).name for f in files]        # 如 ['01.png', '02.png']
        picked = self.run_js("""
const names = __NAMES__;
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cls = n => (n.className || '').toString();
const dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test((n.textContent || '').trim()))
  .filter(n => n.getAttribute('aria-modal') === 'true' || /dialog|modal|overlay/.test(cls(n)));
if (!dlgs.length) return {state: 'no-dialog'};
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
// 按文件名逐个找：网格里每张图下方都标着文件名（截图可见 01.png / 02.png）
const chosen = [];
for (const name of names) {
  const hits = [...dlg.querySelectorAll('*')].filter(vis)
    .filter(n => (n.textContent || '').includes(name));
  if (hits.length) {
    // 取最深的匹配（文字节点），再向上找可点击的图片卡片
    const deepest = hits.reduce((a, b) => (a.contains(b) ? b : a));
    const card = deepest.closest('li, [class*="item"], [class*="card"]') || deepest;
    chosen.push({name: name, card: card});
  }
}
if (!chosen.length) return {state: 'no-match', names: names,
                            // 网格里现有文件名，便于确认上传是否真的成功
                            gridTexts: [...dlg.querySelectorAll('*')].filter(vis)
                              .map(n => norm(n.textContent))
                              .filter(t => /^\\d+\\.(png|jpg|jpeg)$/i.test(t)).slice(0, 12)};
chosen.forEach((c, i) => c.card.setAttribute('data-image-pick', String(i)));
return {state: 'ok', pickCount: chosen.length,
        pickedNames: chosen.map(c => c.name)};
""".replace("__NAMES__", _json.dumps(names)))
        if not isinstance(picked, dict) or picked.get("state") != "ok":
            self.runtime.log("images.pick", f"按文件名选图跳过: {picked}", self.step, level="WARNING")
            return False

        # 逐个真实点击选中
        for i in range(picked.get("pickCount", 0)):
            el = self.ele(f'css:[data-image-pick="{i}"]', timeout=2)
            if el:
                el.click()
                time.sleep(0.25)
        self.runtime.log("images.pick", f"已选中本次上传的 {picked.get('pickCount')} 张图",
                         self.step, picked=picked.get("pickedNames"))

        # 3. 点「确定」。对话框内可能有多个确定，取最后一个（底部那个）
        confirm = self.run_js("""
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cls = n => (n.className || '').toString();
const dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test((n.textContent || '').trim()))
  .filter(n => n.getAttribute('aria-modal') === 'true' || /dialog|modal|overlay/.test(cls(n)));
if (!dlgs.length) return {state: 'no-dialog'};
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
const btns = [...dlg.querySelectorAll('button')].filter(vis)
  .filter(b => norm(b.textContent) === '确定');
if (!btns.length) return {state: 'notfound',
                          btnTexts: [...dlg.querySelectorAll('button')].filter(vis)
                            .map(b => norm(b.textContent)).filter(Boolean).slice(0, 10)};
btns[btns.length - 1].setAttribute('data-image-confirm', '1');
return {state: 'ok', btnCount: btns.length};
""")
        if not isinstance(confirm, dict) or confirm.get("state") != "ok":
            self.runtime.log("images.pick", f"「确定」定位失败: {confirm}", self.step, level="WARNING")
            return False
        btn = self.ele('css:[data-image-confirm="1"]', timeout=2)
        if not btn:
            return False
        btn.click()
        self.runtime.log("images.pick", "已点「确定」", self.step)
        time.sleep(1.5)                       # 等对话框关闭、主图回填
        # 诊断：对话框是否真的关了、主图区有没有回填。
        # 上一轮点了确定但对话框还在（tips 里仍有「查询结果」等图片空间内容），
        # 导致主图区 imgs 恒 0、等到 120s 超时，后面的健康标品都没跑到。
        after = self.run_js("""
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cls = n => (n.className || '').toString();
const dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test((n.textContent || '').trim()))
  .filter(n => n.getAttribute('aria-modal') === 'true' || /dialog|modal|overlay/.test(cls(n)));
const zone = document.querySelector('.shop-img-upload');
return {dialogStillOpen: dlgs.length > 0,
        mainImgCount: zone ? zone.querySelectorAll('img').length : -1,
        stillPlaceholder: zone ? /主图/.test(zone.textContent || '') : null,
        zoneCls: zone ? cls(zone).slice(0, 50) : null};
""")
        self.runtime.log("images.pick", f"「确定」后状态: {after}", self.step, level="WARNING")
        return True

    def _upload_via_local_button(self, files):
        """走「图片空间」对话框的「本地上传」上传主图。

        正确流程（用户截图确认的 DOM 与界面）：
          1. 点主图上传项 li.shop-img-upload__upload-item > a（80x80）
          2. 弹出「图片空间」对话框
          3. 点对话框右上角「本地上传」→ 系统文件选择器
          4. Page.setInterceptFileChooserDialog 拦截，拿到 backendNodeId
          5. DOM.setFileInputFiles 写入

        之前几轮全错在找错地方：以为「本地上传」在主页面 hover 菜单里，
        实际它在图片空间弹窗右上角，所以点别的东西、6s 等不到 fileChooserOpened。
        """
        paths = [str(Path(p).absolute()) for p in files]
        try:
            self.page.run_cdp('Page.setInterceptFileChooserDialog', enabled=True)
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("images.local_upload", f"启用对话框拦截失败: {exc}",
                             self.step, level="WARNING")

        # 1. 点主图上传项，弹出图片空间
        item_info = self.run_js(self.IMAGE_UPLOAD_ITEM_JS)
        if not isinstance(item_info, dict) or item_info.get("state") != "ok":
            return {"ok": False, "step": "upload-item", "info": item_info}
        item = self.ele('css:[data-image-upload-item="1"]', timeout=2)
        if not item:
            return {"ok": False, "step": "upload-item-ele", "info": item_info}
        self.runtime.log("images.local_upload", f"点击主图上传项: {item_info.get('cls')}",
                         self.step, rect=item_info.get("rect"))
        item.click()
        time.sleep(1.5)                       # 等图片空间对话框展开

        # 2. 确认对话框已打开
        dlg = self.run_js(self.IMAGE_SPACE_DIALOG_JS)
        if not isinstance(dlg, dict) or not dlg.get("found"):
            return {"ok": False, "step": "dialog", "info": dlg}
        self.runtime.log("images.local_upload", "图片空间对话框已打开",
                         self.step, cls=dlg.get("cls"), text=dlg.get("text"))

        # 3. 点对话框右上角「本地上传」。监听必须先于点击启动——
        #    fileChooserOpened 是点击瞬间发出的，点完再 start 只会漏掉。
        ok = False
        try:
            self.page.listen.start('Page.fileChooserOpened')
            btn_info = self.run_js(self.IMAGE_LOCAL_UPLOAD_JS)
            if not isinstance(btn_info, dict) or btn_info.get("state") != "ok":
                self.runtime.log("images.local_upload", f"「本地上传」定位失败: {btn_info}",
                                 self.step, level="WARNING")
                return {"ok": False, "step": "local-upload-btn", "info": btn_info}
            btn = self.ele('css:[data-local-upload="1"]', timeout=2)
            if not btn:
                return {"ok": False, "step": "local-upload-ele"}
            self.runtime.log("images.local_upload", f"点击「本地上传」: {btn_info.get('text')}",
                             self.step, cls=btn_info.get("cls"))
            btn.click()
            # 「本地上传」带下拉箭头，点它只是展开子菜单（上传文件/上传文件夹），
            # 文件选择器在子项里。先短等，没事件就点子菜单再等。
            packet = self.page.listen.wait(1, 3)
            if not packet and self._click_upload_submenu():
                packet = self.page.listen.wait(1, 8)
            if packet and packet.get('backendNodeId'):
                backend_id = packet['backendNodeId']
                self.runtime.log("images.local_upload", "fileChooserOpened 已捕获",
                                 self.step, level="WARNING",
                                 backendNodeId=backend_id, mode=packet.get('mode'))
                self.page.run_cdp('DOM.setFileInputFiles', files=paths,
                                  backendNodeId=backend_id)
                time.sleep(0.6)
                check = self.run_js(self.IMAGE_CHECK_JS) or {}
                ok = check.get("maxCount", 0) >= len(files)
                self.runtime.log("images.local_upload", "setFileInputFiles(事件 backendNodeId)",
                                 self.step, level="WARNING",
                                 counts=check.get("counts"), ok=ok)
            else:
                self.runtime.log("images.local_upload",
                                 "未捕获 fileChooserOpened（8s 超时）",
                                 self.step, level="WARNING")
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("images.local_upload", f"异常: {exc}", self.step, level="WARNING")
        finally:
            try:
                self.page.listen.stop()
            except Exception:  # noqa: BLE001
                pass

        return {"ok": ok, "step": "local-upload"}

    def _set_files_by_node_id(self, files):
        """用「现场 querySelector 拿 nodeId」的方式写入 file input。

        DrissionPage 的 input() 用的是元素对象创建时缓存的 backendNodeId，
        页面经过 Vue 重渲染后该 id 可能已指向被替换掉的旧节点，
        setFileInputFiles 于是静默无效（fileCount 恒 0）。
        这里改为每次现场查一遍 DOM 拿最新 nodeId，成功返回 True。
        """
        paths = [str(Path(p).absolute()) for p in files]
        try:
            doc = self.page.run_cdp('DOM.getDocument')
            node = self.page.run_cdp('DOM.querySelector', nodeId=doc['root']['nodeId'],
                                     selector='[data-main-image-input="1"]')
            node_id = (node or {}).get('nodeId')
            if not node_id:
                self.runtime.log("images.cdp_try", "querySelector 未拿到 nodeId",
                                 self.step, level="WARNING", result=node)
                return False
            self.page.run_cdp('DOM.setFileInputFiles', files=paths, nodeId=node_id)
            check = self.run_js(self.IMAGE_CHECK_JS) or {}
            self.runtime.log("images.cdp_try", "setFileInputFiles(nodeId)",
                             self.step, level="INFO", nodeId=node_id,
                             counts=check.get("counts"))
            return check.get("maxCount", 0) >= len(files)
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("images.cdp_try", f"nodeId 方式异常: {exc}", self.step, level="WARNING")
            return False

    def _drop_main_images(self, files):
        """把本地图片转 base64 后，在页面里构造成 File 并派发拖拽事件。

        浏览器安全限制下 JS 读不了本地磁盘，所以文件内容由 Python 读出来
        转 base64 带进页面，JS 侧还原成 Uint8Array 再包成 File。
        注意：run_js 的参数只支持 int/float/str/bool/dict，list 必须包一层 dict，
        否则 convert_argument 抛 TypeError（实测踩过）。
        """
        import base64
        payload = []
        for path in files:
            raw = Path(path).read_bytes()
            mime = "image/png" if str(path).lower().endswith(".png") else "image/jpeg"
            payload.append({"name": Path(path).name, "type": mime,
                            "data": base64.b64encode(raw).decode("ascii")})
        return self.run_js(self.IMAGE_DROP_JS, {"items": payload})

    def _dump_image_progress(self):
        """诊断：上传后的真实状态。

        上一轮「主图上传未完成」超时 120s，需要区分三种情况：
          fileCount=0        -> input(files) 没生效（隐藏元素/事件没触发）
          fileCount>0 无 img -> 上传失败或缩略图渲染在别处
          有 img 但计数错    -> uploaded() 的选择器或比较基准不对
        """
        try:
            info = self.run_js("""
const inputs = [...document.querySelectorAll('input[type="file"]')].map(i => ({
  accept: (i.getAttribute('accept') || '').slice(0, 30),
  fileCount: i.files ? i.files.length : -1,
}));
const zone = document.querySelector('[class*="dragdrop"]')
          || document.querySelector('[class*="shop-img-upload"]');
const zoneInfo = zone ? {
  cls: (zone.className || '').toString().slice(0, 60),
  imgs: zone.querySelectorAll('img').length,
  imgSrcs: [...zone.querySelectorAll('img')]
    .map(n => (n.getAttribute('src') || '').slice(0, 50)).slice(0, 5),
  text: (zone.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 100),
  html: zone.innerHTML.slice(0, 300),
} : null;
const tips = [...document.querySelectorAll('body *')]
  .filter(n => n.children.length === 0 && /上传|失败|成功|超出|大小/.test(n.textContent || ''))
  .map(n => (n.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 40))
  .filter((v, i, a) => v && a.indexOf(v) === i).slice(0, 10);
return {inputs, zoneInfo, tips};
""")
            self.runtime.log("form.image_progress", f"上传后状态: {info}", self.step, level="WARNING")
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("form.image_progress", f"诊断失败: {exc}", self.step, level="WARNING")

    # ===================== 健康标品 =====================
    #
    # 流程（用户截图确认）：
    #   1. 点 SKU 表「健康标品」列下的「请设置」→ 弹出「选择健康标品」对话框
    #   2. 选「医疗器械」或「非医疗器械」选项卡
    #   3. 填 品牌 + 注册证号/备案凭证号 + 产品规格，点「查询」
    #   4. 有结果  → 勾选第一条 → 「下一步」
    #      无结果  → 「一键申请新标品」→ 填表单 → 「确认提交申请」
    #
    # 全程按文字匹配定位，不猜类名（前几步验证过这个策略最稳）。

    HEALTH_TRIGGER_JS = """
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cls = n => (n.className || '').toString();
// 是否真在视口里：横向滚出容器可视区的元素尺寸仍非零，vis() 会误判为可见，
// 点击落点却不在它身上（实测健康标品列就这么点不开的）。
const inView = n => { const r = n.getBoundingClientRect();
  return r.width > 0 && r.height > 0
         && r.right > 0 && r.left < innerWidth && r.bottom > 0 && r.top < innerHeight; };
const heads = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /^\\*?健康标品$/.test(norm(n.textContent)));
if (!heads.length) return {state: 'no-head'};
const head = heads.reduce((a, b) => (a.contains(b) ? b : a));
// 向上找 SKU 表，把搜索范围限制在表内（页面别处也有「请设置」）
let scope = head;
while (scope && scope !== document.body
       && !/skuTable/.test(scope.id || '') && !/sku-table/.test(cls(scope))) {
  scope = scope.parentElement;
}
if (!scope || scope === document.body) scope = head.parentElement.parentElement;

// 候选一：input 的 placeholder 含「请设置/请选择」
const byPh = [...scope.querySelectorAll('input')].filter(vis)
  .filter(i => /请(设置|选择)/.test(i.getAttribute('placeholder') || ''));
// 候选二：可见元素文字含「请设置」
const byText = [...scope.querySelectorAll('*')].filter(vis)
  .filter(n => (n.textContent || '').includes('请设置'));
// 优先取真在视口里的：SKU 表横向滚动，最右列（健康标品）常被滚出可视区，
// 取不到可见的才退回第一个（下面会 scrollIntoView 把它滚进来）
const inViewCands = [...byPh, ...byText].filter(inView);
const cands = inViewCands.length ? inViewCands : [...byPh, ...byText];
if (!cands.length) return {state: 'no-cell', scopeCls: cls(scope).slice(0, 60),
                           // 直接 dump 表内 HTML：前几轮猜了多种文案都没中，
                           // 看清「健康标品」列的真实结构才是唯一可靠的办法
                           html: scope.innerHTML.slice(0, 2500)};
const cell = cands[0];
// 关键：先滚进可视区再打标记。SKU 表横向滚动，健康标品列在最右侧，
// 不滚进去就算定位到了也点不中——click 落点在别的元素上，
// 对话框压根不出现（表现为 addedCls/addedTexts 全空）。
// inline:'center' 让它横向居中，block:'nearest' 尽量不产生纵向跳动。
if (!inView(cell)) cell.scrollIntoView({block: 'nearest', inline: 'center'});
cell.setAttribute('data-health-trigger', '1');
return {state: 'ok', cellCls: cls(cell).slice(0, 60),
        isInput: cell.tagName.toLowerCase() === 'input',
        // 回传定位时是否真在视口里、以及是否触发了滚动，便于排查点不开的问题
        wasInView: inView(cell),
        scrolled: !inView(cell) ? true : undefined,
        rect: (() => { const r = cell.getBoundingClientRect();
                       return {x: Math.round(r.x), y: Math.round(r.y),
                               w: Math.round(r.width), h: Math.round(r.height)}; })(),
        ph: (cell.getAttribute && cell.getAttribute('placeholder')) || ''};
"""

    # 点击前的可见元素快照，供点击后 diff 出「新增的弹窗」。
    # 为什么不按文字「选择健康标品」找：实测 totalWithText=0（页面上明明开着
    # 对话框却搜不到那六个字，标题可能带 ® 等特殊字符），而按 diff 找新增的
    # 大尺寸可见元素是唯一不依赖命名/文案的办法。
    HEALTH_SNAPSHOT_JS = """
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
window.__healthBefore = new Set([...document.querySelectorAll('body *')].filter(vis));
return window.__healthBefore.size;
"""

    HEALTH_DIALOG_JS = """
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const cls = n => (n.className || '').toString();
const before = window.__healthBefore || new Set();
// 点击后新增的可见元素里，面积够大的就是弹窗（遮罩+内容容器）
const added = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => !before.has(n))
  .filter(n => { const r = n.getBoundingClientRect(); return r.width > 300 && r.height > 200; });
// 内容容器常是「常驻节点，点击只把 display:none 改成可见」——快照时它不可见，
// 变可见后虽不在 before，但面积若不达标就进不了 added，于是只 diff 到遮罩。
// DevTools（用户截图）确认真实结构：
//   div.fit-pro-page-container
//     └ div.fit-pro-table
//         └ div.fit-pro-table-search.fit-pro-table-search-query-filter   ← 查询表单（含 label）
//             └ div.fit-col > div.fit-form-item > label[for] + input#id
// 注意：对话框里还有结果列表，class 也可能是 fit-pro- 开头但**不含 label**——
// 用宽泛的 fit-pro-table 匹配会选中它，导致 allLabels=[]（实测踩过）。
// 所以第一优先用最具体的 fit-pro-table-search-query-filter，并要求必须含 label。
const byCls = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /fit-pro-table-search-query-filter/.test(cls(n)))
  .filter(n => { const r = n.getBoundingClientRect(); return r.width > 300 && r.height > 60; })
  .filter(n => n.querySelectorAll('label').length > 0);
if (!byCls.length) {
  // 兜底：page-container 且含 label（防止 -query-filter 后缀哪天变了）
  byCls.push(...[...document.querySelectorAll('body *')].filter(vis)
    .filter(n => /fit-pro-page-container|fit-pro-table-search/.test(cls(n)))
    .filter(n => { const r = n.getBoundingClientRect(); return r.width > 300 && r.height > 200; })
    .filter(n => n.querySelectorAll('label').length > 0));
}
const byText = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /非医疗器械|一键申请新标品|选择健康标品/.test((n.textContent || '').trim()))
  .filter(n => { const r = n.getBoundingClientRect(); return r.width > 300 && r.height > 150; });
// 类名优先，文字匹配其次，diff 补尾
const cands = [...byCls, ...byText.filter(n => !byCls.some(b => b.contains(n))),
               ...added.filter(n => !byCls.some(b => b.contains(n))
                                    && !byText.some(b => b.contains(n)))];
if (!cands.length) {
  return {found: false, reason: 'no-cands',
          addedCls: added.slice(0, 6).map(n => cls(n).slice(0, 40)),
          addedTexts: added.slice(0, 6).map(n => (n.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 30))};
}
const dlg = cands.reduce((a, b) => (a.contains(b) ? a : b));
dlg.setAttribute('data-health-dialog', '1');     // 后续填表/点按钮都认这个标记
return {found: true, cls: cls(dlg).slice(0, 90),
        rect: (() => { const r = dlg.getBoundingClientRect();
                       return {w: Math.round(r.width), h: Math.round(r.height)}; })(),
        inputCount: dlg.querySelectorAll('input').length,
        labelCount: dlg.querySelectorAll('label').length,
        text: (dlg.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 120)};
"""

    # 在健康标品对话框内按 label 文字找输入框并打标记。
    # label 形如「品牌：」「注册证号/备案凭证号：」「产品规格：」，输入框就在同容器内。
    HEALTH_FIELD_JS = """
const label = __LABEL__;
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cls = n => (n.className || '').toString();
// 对话框已由 HEALTH_DIALOG_JS 打好标记，直接认标记
const dlg = document.querySelector('[data-health-dialog="1"]');
if (!dlg || !vis(dlg)) return {state: 'no-dialog'};
// DevTools（截图）确认的结构：label 与 input 是分离的，靠 for/id 关联——
//   <label for="tradeName" class="title">品牌</label>
//   <input placeholder="请输入" id="tradeName" class="fit-input" type="text">
// 所以必须走 for → getElementById，不能在 label 子树里找（里面没有 input），
// 也不能 closest 到外层再取第一个 input（那会所有字段都写进同一个框）。
const labels = [...dlg.querySelectorAll('label')].filter(vis)
  .filter(n => norm(n.textContent).startsWith(label));
if (!labels.length) return {state: 'no-label',
                            allLabels: [...dlg.querySelectorAll('label')].filter(vis)
                              .map(n => norm(n.textContent)).slice(0, 10)};
const lab = labels[0];
const forId = lab.getAttribute('for');
let input = forId ? document.getElementById(forId) : null;
if (!input) {
  // 兜底：同一 fit-col 列内的 input（for/id 缺失时）
  const col = lab.closest('[class*="fit-col"]') || lab.parentElement;
  input = col ? col.querySelector('input') : null;
}
if (!input) return {state: 'no-input', forId: forId,
                    labelCls: cls(lab).slice(0, 60)};
input.setAttribute('data-health-field', label);
return {state: 'ok', cls: cls(input).slice(0, 60), id: forId || '',
        ph: (input.getAttribute('placeholder') || '').slice(0, 20)};
"""

    # 日期选择器填充（如 资质有效期）。
    # antd/类 antd DatePicker 的输入框是受控 + 常 readonly：用 DrissionPage 的
    # input() 直接打字会被吞（value 仍为""，见「写入未生效」日志）。
    # 这里用原生 setter 绕过 readonly 改值，再派发 input/change 触发 React
    # 的 onChange，组件才会真正接收这个日期。
    HEALTH_DATE_SET_JS = """
const label = __LABEL__;
const value = __VALUE__;
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const dlg = document.querySelector('[data-health-dialog="1"]');
if (!dlg || !vis(dlg)) return {state: 'no-dialog'};
const labels = [...dlg.querySelectorAll('label')].filter(vis)
  .filter(n => norm(n.textContent).startsWith(label));
if (!labels.length) return {state: 'no-label',
  allLabels: [...dlg.querySelectorAll('label')].filter(vis).map(n => norm(n.textContent)).slice(0,10)};
const lab = labels[0];
const forId = lab.getAttribute('for');
let input = forId ? document.getElementById(forId) : null;
if (!input) {
  const col = lab.closest('[class*="fit-col"]') || lab.parentElement;
  input = col ? col.querySelector('input') : null;
}
if (!input) return {state: 'no-input'};
const proto = Object.getPrototypeOf(input);
const desc = Object.getOwnPropertyDescriptor(proto, 'value')
            || Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value');
const setter = desc && desc.set;
if (setter) setter.call(input, value); else input.value = value;
input.dispatchEvent(new Event('input', {bubbles: true}));
input.dispatchEvent(new Event('change', {bubbles: true}));
input.dispatchEvent(new KeyboardEvent('keyup', {bubbles: true}));
input.focus(); input.blur();
return {state: 'ok', value: input.value, readOnly: !!input.readOnly};
"""

    # 日历面板结构 dump：点开日期选择器后，把可见面板的关键信息返回，
    # 便于适配具体组件（antd / 京东 fit-datepicker 等）。
    HEALTH_DATEPANEL_JS = """
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const panels = [...document.querySelectorAll('.ant-picker-panel, .ant-picker-dropdown, [class*="picker-panel"], [class*="picker-dropdown"]')].filter(vis);
if (!panels.length) return {state: 'no-panel'};
const p = panels[0];
const hdr = p.querySelector('.ant-picker-header-view, [class*="header-view"], [class*="header"]');
const cells = [...p.querySelectorAll('*')].filter(n => n.children.length === 0 && /\\d/.test(n.textContent) && n.textContent.trim().length <= 6);
return {state: 'ok', cls: (p.className||'').toString().slice(0,80),
        header: (hdr ? hdr.textContent.replace(/\\s+/g,' ').trim().slice(0,40) : ''),
        cells: cells.map(n => n.textContent.trim()).slice(0, 60)};
"""

    # 点日历面板抬头里的第 idx 个可点元素（antd v4 里：0=月，1=年），
    # 用来在 年/月 选择面板间切换。
    HEALTH_DATE_HEADER_CLICK_JS = """
const pat = __PAT__;
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const panels = [...document.querySelectorAll('.ant-picker-panel, .ant-picker-dropdown, [class*="picker-panel"], [class*="picker-dropdown"]')].filter(vis);
const p = panels[0];
if (!p) return {ok:false, reason:'no-panel'};
const view = p.querySelector('.ant-picker-header-view, [class*="header-view"], [class*="header"]');
if (!view) return {ok:false, reason:'no-view'};
const re = new RegExp(pat);
const btns = [...view.querySelectorAll('button, span, a, div')].filter(n => n.textContent.trim() && vis(n) && re.test(n.textContent));
if (!btns.length) return {ok:false, reason:'no-btn', pat};
// 取文本最短的命中元素：整个抬头容器（「2026年10月」）也含「年」，点容器
// 不会触发内层按钮的切面板事件，必须点最里层的「2026年」/「10月」。
let best = btns[0];
for (const b of btns) { if (b.textContent.trim().length < best.textContent.trim().length) best = b; }
best.click();
return {ok:true, text: best.textContent.trim()};
"""

    # 在可见日历面板里点文字严格等于 text 的叶子节点（年/月/日格子）。
    HEALTH_DATE_CELL_CLICK_JS = """
const text = __TEXT__;
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const panels = [...document.querySelectorAll('.ant-picker-panel, .ant-picker-dropdown, [class*="picker-panel"], [class*="picker-dropdown"]')].filter(vis);
for (const p of panels) {
  const cells = [...p.querySelectorAll('*')].filter(n => n.children.length === 0 && n.textContent.trim() === text && vis(n));
  if (cells.length) { cells[0].click(); return {ok:true, text}; }
}
return {ok:false, text};
"""

    HEALTH_BUTTON_JS = """
const text = __TEXT__;
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cls = n => (n.className || '').toString();
// 对话框已由 HEALTH_DIALOG_JS 打好标记，直接认标记
const dlg = document.querySelector('[data-health-dialog="1"]');
if (!dlg || !vis(dlg)) return {state: 'no-dialog'};
// 对话框内可点击元素里文字等于目标按钮的（取最深的）
let cands = [...dlg.querySelectorAll('button, [role="button"], a, span, div')].filter(vis)
  .filter(n => norm(n.textContent) === text);
if (!cands.length) {
  // 兜底：按钮可能在 data-health-dialog 容器之外——
  //   「一键申请新标品」在结果区上方的工具条，
  //   「确认提交申请」在申请弹窗底部，都不一定被表单容器包住。
  // 此时扩大到整个文档（iframe 内），仍要求文字精确相等，不会误点。
  cands = [...document.querySelectorAll('button, [role="button"], a, span, div')].filter(vis)
    .filter(n => norm(n.textContent) === text);
}
if (!cands.length) return {state: 'notfound',
                           dlgBtns: [...dlg.querySelectorAll('button, [role="button"]')].filter(vis)
                             .map(n => norm(n.textContent)).filter(Boolean).slice(0, 12)};
const target = cands.reduce((a, b) => (a.contains(b) ? b : a));
const clickable = target.closest('button, [role="button"], li, [class*="btn"], [class*="item"]') || target;
clickable.setAttribute('data-health-btn', text);
return {state: 'ok', cls: cls(clickable).slice(0, 60)};
"""

    # 查询结果区检测。
    #
    # 为什么必须单独写：data-health-dialog 标记的容器里**没有**结果列表
    # （结果是兄弟节点），在它里面数 checkbox 行会把表单自己的复选框
    # 误当成 1 条结果，于是有结果分支永远命中、一键申请永远走不到。
    #
    # DevTools（用户截图）确认的真实结构——结果列表是 **div 实现**的，
    # 页面上一行 table/tbody 都没有（这就是 tbodyCount=0、按 tbody tr
    # 永远找不到的原因）：
    #   div.fit-pro-table-wrapper
    #    └ div.fit-pro-table-list-scroll
    #       ├ div.fit-pro-table-thead          ← 表头也用 fit-pro-table-tr！
    #       │   └ div.fit-pro-table-tr > div.fit-pro-table-td
    #       └ div.fit-pro-table-tr  (数据行，重复)
    #           └ div.fit-pro-table-td / span 编辑
    # 所以行选择器是 .fit-pro-table-tr，并**必须排除 thead 里的表头行**
    # （否则 1 条结果会被数成 2 条）。同时兼容标准 table，两套一起匹配。
    HEALTH_RESULT_JS = """
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const cls = n => (n.className || '').toString();
const txt = n => (n.textContent || '').replace(/\\s+/g, ' ').trim();
const chain = n => { const out = []; let p = n;
  for (let i = 0; i < 8 && p && p !== document.body; i++) {
    out.push(p.tagName.toLowerCase() + (p.id ? '#' + p.id : '')
             + (cls(p) ? '.' + cls(p).split(/\\s+/)[0] : ''));
    p = p.parentElement; }
  return out; };
const ROW = '.fit-pro-table-tr, tbody tr';
const HEAD = '.fit-pro-table-thead, .fit-pro-table-header, thead, [class*="thead"]';
const EMPTY = /^(暂无|没有|未找到|无匹配|查无)/;
// 含结果行的最外层可见容器即结果区（#root / fit-pro-page-container 都算）
const holders = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => n.querySelector(ROW));
if (!holders.length) {
  // 一条结果行都没有：要么真的没结果，要么结构又变了。
  // 不猜类名，直接把顶层可见容器打出来照事实改。
  const wide = [...document.querySelectorAll('body *')].filter(vis)
    .filter(n => n.getBoundingClientRect().width > 300);
  const tops = wide.filter(n => !wide.some(m => m !== n && m.contains(n)));
  return {state: 'no-result-area',
          frameUrl: (location.href || '').slice(0, 90),
          topContainers: tops.slice(0, 8).map(n => ({
            cls: cls(n).slice(0, 55), tag: n.tagName.toLowerCase(),
            kids: n.children.length, text: txt(n).slice(0, 60)}))};
}
const area = holders.reduce((a, b) => (a.contains(b) ? a : b));
const heads = [...area.querySelectorAll(HEAD)];
const inHead = n => heads.some(h => h === n || h.contains(n));
const allRows = [...area.querySelectorAll(ROW)].filter(vis).filter(n => !inHead(n));
// 「暂无数据」也常渲染成一行，按文案剔除，否则 rows.length=1 会误判成有结果
const rows = allRows.filter(n => txt(n) && !EMPTY.test(txt(n)));
const emptyText = /暂无|没有数据|未找到|无匹配|查无/.test(txt(area));
area.setAttribute('data-health-result', '1');
return {state: 'ok',
        areaCls: cls(area).slice(0, 60),
        areaChain: chain(area),
        allRowCount: allRows.length,
        rowCount: rows.length,
        emptyText: emptyText,
        // 行数为 0 即空：暂无数据不论是渲染成一行还是独立 div，都归到这里
        emptyish: rows.length === 0,
        firstTexts: rows.slice(0, 3).map(n => txt(n).slice(0, 70)),
        areaText: txt(area).slice(0, 140)};
"""

    # 「一键申请新标品」弹出的申请表单检测。
    # 查询表单的标签是 品牌/注册证号/产品规格/生产企业/持有人/产品名称，
    # 申请表单独有「医疗器械名称」（保健器械）——用它区分，避免填回已关闭的查询表单。
    # 营养保健食品申请表单没有「医疗器械名称」，改用其专属标签（资质有效期/
    # 保健食品注册证/备案凭证图/产品说明书）识别——这些在查询表单里不会出现。
    HEALTH_APPLY_DIALOG_JS = """
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const cls = n => (n.className || '').toString();
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const APPLY_SIGN = /医疗器械名称|资质有效期|保健食品注册证\/备案凭证图|产品说明书/;
const cands = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => n.querySelectorAll('label').length >= 2)
  .filter(n => [...n.querySelectorAll('label')]
    .some(l => APPLY_SIGN.test(norm(l.textContent))));
if (!cands.length) return {found: false,
                           allLabels: [...document.querySelectorAll('label')].filter(vis)
                             .map(n => norm(n.textContent)).filter(Boolean).slice(0, 15)};
const dlg = cands.reduce((a, b) => (a.contains(b) ? a : b));
// 清掉查询表单的旧标记：_health_fill/_health_click 都认 data-health-dialog，
// 不清会继续填/点到背后那个已关闭的查询表单
document.querySelectorAll('[data-health-dialog="1"]')
  .forEach(n => n.removeAttribute('data-health-dialog'));
dlg.setAttribute('data-health-dialog', '1');
return {found: true, cls: cls(dlg).slice(0, 90),
        labels: [...dlg.querySelectorAll('label')].filter(vis)
          .map(n => norm(n.textContent)).slice(0, 12)};
"""

    # 申请表单里按 label 找控件（下拉触发框 / 上传按钮）的公共 JS 片段。
    # label 实际文案带必填星号和冒号（如「*品牌:」「*器械注册证书:」），
    # 所以匹配前先去掉这些装饰，否则 startsWith('品牌') 永远不命中。
    #
    # 注意一：本片段**不能以 return 结尾**——它是被 HEALTH_SELECT_TRIGGER_JS /
    # HEALTH_UPLOAD_BTN_JS 拼接的前缀，提前 return 会让后面的逻辑不可达。
    # 只做两件事：定位表单项容器 item，并留下 itemCls 供后续使用。
    #
    # 注意二：向上找容器必须从 label **自己**开始逐级上移，不能在判断父级后
    # 就让 item 停在 label。实测 label 的 class 是「fit-col fit-form-item-label」
    # ——它只是个网格列，控件在上一级那一行里。停在 label 会导致后续在 label
    # 内部找不到任何控件（no-trigger / no-upload 两个错都是这么来的）。
    HEALTH_ITEM_JS = """
const label = __LABEL__;
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const cls = n => (n.className || '').toString();
const clean = s => (s || '').replace(/\\s+/g, '').replace(/^\\*+/, '').replace(/[:：]+$/, '');
const dlg = document.querySelector('[data-health-dialog="1"]');
if (!dlg || !vis(dlg)) return {state: 'no-dialog'};
const labels = [...dlg.querySelectorAll('label')].filter(vis)
  .filter(n => clean(n.textContent) === label || clean(n.textContent).startsWith(label));
if (!labels.length) return {state: 'no-label',
                           allLabels: [...dlg.querySelectorAll('label')].filter(vis)
                             .map(n => clean(n.textContent)).slice(0, 12)};
const lab = labels[0];
// 控件判定放宽：上传/下拉的容器类名猜不准（这套组件换过好几版），
// 但「行里有可点东西」这个事实是稳的，所以 input/button/a 都算。
const CTRL = 'input, button, a, [class*="select"], [class*="upload"], [class*="picker"], [class*="btn"]';
let item = lab;
while (item && item !== dlg && !item.querySelector(CTRL)) {
  item = item.parentElement;
}
// 兜底：一路走到 dlg 都没找到控件（不该发生），退回 label 上一级
if (!item || item === dlg) item = lab.parentElement || lab;
const itemCls = cls(item).slice(0, 70);
"""

    # 申请表单的品牌下拉：点开触发框，再在弹出层里按文字选选项。
    # 触发框是显示「请选择」的那个元素（自研 select，不是原生 <select>）。
    #
    # 文字必须短且以「请选择/请输入」开头：截图里描述文案是
    # 「请输入品牌」「请输入器械注册证书证书…」，也含这几个字，
    # 不限长度会把说明文字当成触发框点（点不动，也不会展开下拉）。
    HEALTH_SELECT_TRIGGER_JS = HEALTH_ITEM_JS + """
const trig = [...item.querySelectorAll('*')].filter(vis)
  .filter(n => { const t = (n.textContent || '').trim();
                 return /^请(选择|输入)/.test(t) && t.length <= 6; });
if (!trig.length) return {state: 'no-trigger', itemCls: itemCls,
                          itemTexts: [...item.querySelectorAll('*')].filter(vis)
                            .map(n => (n.textContent || '').trim()).filter(Boolean).slice(0, 10)};
const target = trig.reduce((a, b) => (a.contains(b) ? b : a));
const clickable = target.closest('[class*="select"], [role="combobox"], [class*="trigger"], div') || target;
clickable.setAttribute('data-health-select', '1');
return {state: 'ok', cls: cls(clickable).slice(0, 70),
        text: (clickable.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 20)};
"""

    HEALTH_SELECT_OPTION_JS = """
const value = __VALUE__;
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cls = n => (n.className || '').toString();
// 先清掉上一次的标记：标记值固定是 "1"，不清的话 querySelector 会返回
// 文档顺序里第一个匹配——那是上一次选择残留的选项，点它毫无反应
// （basic_form 的 data-picked-option 踩过同样的坑）。
document.querySelectorAll('[data-health-option="1"]')
  .forEach(n => n.removeAttribute('data-health-option'));
const before = window.__healthBefore || new Set();
// 选项弹层：点击后新增的可见节点。找不到新增节点时（常驻节点改可见性）
// 退回全文档。
const added = [...document.querySelectorAll('body *')].filter(vis).filter(n => !before.has(n));
const pool = added.length ? added : [...document.querySelectorAll('body *')].filter(vis);
// 品牌库里的名字常和接口给的不一致（接口「康护测试」，库里可能叫
// 「康护测试科技有限公司」），所以分三级兜底：精确 → 前缀 → 包含。
// 仍要求文字较短，避免匹配到整段文案。
const short = pool.filter(n => { const t = norm(n.textContent);
  return t && t.length <= 60 && n.children.length <= 4; });
// 注意是 norm(n.textContent) 不是 norm：map(norm) 会把 DOM 节点本身传给
// norm，节点为真值，于是对节点调 .replace 直接 TypeError（实测崩过）。
const texts = [...new Set(short.map(n => norm(n.textContent)))];
const pick = pred => short.find(n => pred(norm(n.textContent)));
let target = pick(t => t === norm(value))
         || pick(t => t.startsWith(norm(value)))
         || pick(t => t.includes(norm(value)));
if (!target) return {ok: false, addedCount: added.length,
                     // 把可选值打出来：品牌库里到底有哪些，照这个改 mock 的 brand
                     candidates: texts.slice(0, 40)};
const clickable = target.closest('li, [role="option"], [class*="option"], [class*="item"]') || target;
clickable.setAttribute('data-health-option', '1');
return {ok: true, addedCount: added.length, exact: norm(target.textContent) === norm(value),
        text: (clickable.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 30)};
"""

    # 申请表单的图片上传：按 label 找表单项里的 file input。
    #
    # 为什么不点「上传」按钮：实测点它会弹出 **Windows 原生文件选择框**
    # （截图可见），而 Page.setInterceptFileChooserDialog 拦不住它
    # （主图上传的 CDP 路径同样没捕获到 fileChooserOpened，最后靠拖拽模拟才成）。
    # 原生框是模态的，会直接把自动化卡住。
    # 改为直接往隐藏的 input[type=file] 里塞文件（DataTransfer + change 事件），
    # 全程不弹任何系统对话框。DevTools 确认该 input 就在上传项里：
    #   div.fit-form-upload-list-upload > input[type=file] + span「上传」
    HEALTH_UPLOAD_INPUT_JS = HEALTH_ITEM_JS + """
// 先清掉上一次的标记：标记值固定是 "1"，只 setAttribute 不清旧的，
// 那第二次定位（外包装图片）时文档里已有两个带标记的 input，而写入那步是
// querySelector 取「文档顺序里第一个」——拿到的是器械注册证书那个，
// 结果外包装的图全传进了证书框，证书框被覆盖、外包装一项始终为空。
// 选下拉选项时踩过一模一样的坑，这里照搬清标记的做法。
const stale = document.querySelectorAll('[data-health-upload-input="1"]');
stale.forEach(n => n.removeAttribute('data-health-upload-input'));
const input = item.querySelector('input[type="file"]');
if (!input) return {state: 'no-input', itemCls: itemCls, cleared: stale.length,
                    itemTexts: [...item.querySelectorAll('*')].filter(vis)
                      .map(n => (n.textContent || '').trim()).filter(Boolean).slice(0, 10)};
input.setAttribute('data-health-upload-input', '1');
return {state: 'ok', accept: (input.getAttribute('accept') || '').slice(0, 60),
        multiple: !!input.multiple, cleared: stale.length};
"""

    # 往已标记的 input 里塞文件：base64 -> File -> DataTransfer -> change 事件。
    # 每次只塞一批；非 multiple 的 input 由 Python 侧一张一张调（见 _health_upload）。
    # 顺带回读 input.files 的真实长度：DataTransfer 塞进去不等于组件收下了
    # （accept 不匹配或组件主动清空都会让长度变 0），只看「没抛异常」会误报成功。
    HEALTH_UPLOAD_FILES_JS = """
const items = __ITEMS__;
const input = document.querySelector('[data-health-upload-input="1"]');
if (!input) return {ok: false, reason: 'no-input'};
if (!input.isConnected) return {ok: false, reason: 'input-detached'};
function b64toBlob(b64, type) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], {type: type});
}
const dt = new DataTransfer();
for (const f of items) {
  dt.items.add(new File([b64toBlob(f.b64, f.type)], f.name, {type: f.type}));
}
input.files = dt.files;
input.dispatchEvent(new Event('change', {bubbles: true}));
// 回读不能马上做：组件 change 里常同步清空 input.value 好让人重选同一文件，
// 那样 files.length 恒为 0，会把成功误判成失败。所以以「塞进去时的长度」为准，
// 只顺带记一下回读值供排查。
return {ok: true, count: dt.files.length, recheck: input.files ? input.files.length : -1,
        names: [...dt.files].map(f => f.name),
        accept: (input.getAttribute('accept') || '').slice(0, 50)};
"""

    def _health_frame(self):
        """定位健康标品对话框所在的 iframe 并缓存。

        DevTools（用户截图）显示：京东发品页根节点是 #app，而健康标品对话框
        的根是 #root——它是独立 iframe。在主文档里 querySelectorAll 永远找不到
        fit-pro-* 元素（这就是 text=''、allLabels=[]、dlgBtns=[] 的原因）。
        """
        if getattr(self, "_health_frame_obj", "unset") != "unset":
            return self._health_frame_obj
        self._health_frame_obj = None
        try:
            frames = self.page.get_frames()
        except Exception:  # noqa: BLE001
            return None
        info = []
        for frame in frames:
            try:
                has = frame.run_js(
                    "return !!document.querySelector('.fit-pro-page-container, .fit-pro-table');")
                info.append({"url": (frame.url or "")[:70], "hasFitPro": bool(has)})
                if has:
                    self._health_frame_obj = frame
            except Exception as exc:  # noqa: BLE001
                info.append({"error": str(exc)[:50]})
        self.runtime.log("health.frame", f"iframe 列表: {info}", self.step, level="INFO")
        return self._health_frame_obj

    def _health_js(self, js):
        """在健康标品对话框的 iframe 里执行 JS；找不到 frame 时退回主文档。"""
        frame = self._health_frame()
        if frame is not None:
            try:
                return frame.run_js(js)
            except Exception as exc:  # noqa: BLE001
                self.runtime.log("health.js", f"frame 内执行失败，退回主文档: {exc}",
                                 self.step, level="WARNING")
        return self.run_js(js)

    def _health_dialog(self):
        """返回健康标品对话框元素（已打标记）或 None。"""
        info = self._health_js(self.HEALTH_DIALOG_JS)
        if not isinstance(info, dict) or not info.get("found"):
            return None
        frame = self._health_frame()
        ele = frame.ele('css:[data-health-dialog="1"]', timeout=2) if frame else None
        return ele or self.ele('css:[data-health-dialog="1"]', timeout=2)

    def _health_pick_type(self, kind):
        """选「医疗器械」或「非医疗器械」选项卡。"""
        info = self._health_js(self.HEALTH_BUTTON_JS.replace("__TEXT__", json.dumps(kind)))
        if not isinstance(info, dict) or info.get("state") != "ok":
            self.runtime.log("health.type", f"选项卡定位失败: {kind} {info}",
                             self.step, level="WARNING")
            return False
        frame = self._health_frame()
        el = (frame.ele(f'css:[data-health-btn="{kind}"]', timeout=2) if frame else None) \
            or self.ele(f'css:[data-health-btn="{kind}"]', timeout=2)
        if not el:
            return False
        el.click()
        self.runtime.log("health.type", f"已选择: {kind}", self.step)
        time.sleep(0.6)
        return True

    def _health_fill(self, label, value, silent=False):
        """填健康标品对话框里的一个输入框。silent=True 时定位失败不刷日志
        （用于「先试一个标签、失败再换」的兜底，避免刷一堆无谓 warning）。"""
        info = self._health_js(self.HEALTH_FIELD_JS.replace("__LABEL__", json.dumps(label)))
        if not isinstance(info, dict) or info.get("state") != "ok":
            if not silent:
                self.runtime.log("health.fill", f"{label} 定位失败: {info}", self.step, level="WARNING")
            return False
        frame = self._health_frame()
        el = (frame.ele(f'css:[data-health-field="{label}"]', timeout=2) if frame else None) \
            or self.ele(f'css:[data-health-field="{label}"]', timeout=2)
        if not el:
            return False
        el.input(str(value))
        time.sleep(0.2)
        # 回读校验：截图里见过三个搜索框全是空的——input() 没生效时
        # 接口会当没填条件，返回默认全量列表，看起来像「查到一堆不相关的标品」。
        # 所以必须确认值真的落进去了，只靠 input() 不报错是不够的。
        actual = el.property("value") or ""
        if str(value) not in str(actual):
            self.runtime.log("health.fill", f"{label} 写入未生效", self.step, level="WARNING",
                             field=label, value=str(value)[:40], actual=str(actual)[:40])
            return False
        # 成功也记日志：查询条件填没填上直接决定结果对不对，
        # 之前只有失败才打点，「查不到标品」时分不清是没填还是真没有
        self.runtime.log("health.fill", f"已填 {label}", self.step,
                         field=label, value=str(actual)[:40])
        return True

    @staticmethod
    def _clean_brand(brand):
        """从接口的脏品牌名（如『复舒芬[1652476]-湖南及正医药科技有限公司』）
        提取干净品牌词，用于匹配京东品牌库下拉（选项通常是干净的『复舒芬』）。
        取『[』前、再取『 - 』/『-』前的内容。"""
        if not brand:
            return ""
        s = str(brand).split("[")[0].strip()
        s = s.split(" - ")[0].strip()
        if "-" in s:
            s = s.split("-")[0].strip()
        return s

    def _health_date_ok(self, js_template, text):
        """在日历面板里点一个文字等于 text 的格子，返回是否点中。"""
        out = self._health_js(js_template.replace("__TEXT__", json.dumps(text)))
        return isinstance(out, dict) and bool(out.get("ok"))

    def _health_fill_date(self, label, value):
        """填健康标品申请表单里的日期选择器（如 资质有效期）。

        antd/类 antd DatePicker 的输入框既不接受 el.input() 打字、也不认原生
        setter（rc-picker 在 onInputChange 里把非法/非面板输入清空），必须点开
        日历面板，按 年→月→日 真实点击选择。结构不确定时先 dump 面板便于适配。
        """
        m = re.match(r"(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})", str(value))
        if not m:
            self.runtime.log("health.fill", f"{label} 日期格式无法解析: {value}", self.step, level="WARNING")
            return False
        y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
        info = self._health_js(self.HEALTH_FIELD_JS.replace("__LABEL__", json.dumps(label)))
        if not isinstance(info, dict) or info.get("state") != "ok":
            self.runtime.log("health.fill", f"{label} 定位失败: {info}", self.step, level="WARNING")
            return False
        frame = self._health_frame()
        el = (frame.ele(f'css:[data-health-field="{label}"]', timeout=2) if frame else None) \
            or self.ele(f'css:[data-health-field="{label}"]', timeout=2)
        if not el:
            return False
        try:
            el.click()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.6)
        panel = self._health_js(self.HEALTH_DATEPANEL_JS)
        ph = (panel or {}).get("header", "") if isinstance(panel, dict) else ""
        self.runtime.log("health.fill", f"{label} 日历已打开(抬头:{ph})，目标 {y}-{mo:02d}-{d:02d}", self.step)
        # 年面板：点抬头里含「年」的按钮（antd v4 里是「2026年」）切换
        self._health_js(self.HEALTH_DATE_HEADER_CLICK_JS.replace("__PAT__", json.dumps("年")))
        time.sleep(0.5)
        if not self._health_date_ok(self.HEALTH_DATE_CELL_CLICK_JS, y):
            self.runtime.log("health.fill", f"{label} 选年失败 {y}", self.step, level="WARNING")
        time.sleep(0.5)
        # 月面板：点抬头里含「月」的按钮切换
        self._health_js(self.HEALTH_DATE_HEADER_CLICK_JS.replace("__PAT__", json.dumps("月")))
        time.sleep(0.5)
        if not self._health_date_ok(self.HEALTH_DATE_CELL_CLICK_JS, f"{mo}月"):
            self.runtime.log("health.fill", f"{label} 选月失败 {mo}月", self.step, level="WARNING")
        time.sleep(0.5)
        # 点日前校验抬头已是目标年月：否则当前月里也有同号日（如 10 月的 31），
        # 会填成 2026-10-31 这种假成功（本次日志 actual 正是它）。
        hdr = self._health_js(self.HEALTH_DATEPANEL_JS)
        hdr_text = (hdr or {}).get("header", "") if isinstance(hdr, dict) else ""
        want = f"{y}年{mo}月"
        if hdr_text != want and not (hdr_text.startswith(f"{y}年") and hdr_text.endswith(f"{mo}月")):
            self.runtime.log("health.fill", f"{label} 抬头未切到目标年月，不点日", self.step,
                             level="WARNING", field=label, header=hdr_text, want=want)
            return False
        # 日
        if not self._health_date_ok(self.HEALTH_DATE_CELL_CLICK_JS, str(d)):
            self.runtime.log("health.fill", f"{label} 选日失败 {d}", self.step, level="WARNING")
        time.sleep(0.4)
        actual = el.property("value") or ""
        norm = f"{y}-{mo:02d}-{d:02d}"
        if norm in actual or f"{y}/{mo:02d}/{d:02d}" in actual:
            self.runtime.log("health.validity", f"已填 {label}", self.step, field=label, value=actual[:40])
            return True
        self.runtime.log("health.fill", f"{label} 日历选日期未生效", self.step, level="WARNING",
                         field=label, value=value, actual=actual[:40])
        return False

    def _health_click(self, text):
        """点健康标品对话框里的按钮。"""
        info = self._health_js(self.HEALTH_BUTTON_JS.replace("__TEXT__", json.dumps(text)))
        if not isinstance(info, dict) or info.get("state") != "ok":
            self.runtime.log("health.click", f"「{text}」定位失败: {info}", self.step, level="WARNING")
            return False
        frame = self._health_frame()
        el = (frame.ele(f'css:[data-health-btn="{text}"]', timeout=2) if frame else None) \
            or self.ele(f'css:[data-health-btn="{text}"]', timeout=2)
        if not el:
            return False
        el.click()
        self.runtime.log("health.click", f"已点「{text}」", self.step)
        time.sleep(1.0)
        return True

    def health_standard(self, product, device_kind="医疗器械", files=None, variant=None):
        """健康标品：选类型 → 按 品牌+注册证号+规格 查询 → 有结果勾选，无结果申请新标品。

        device_kind: 「医疗器械」或「非医疗器械」。当前业务先全部走医疗器械，
        后续要按商品数据区分时，在调用处传参即可（接口字段名待确认）。
        files: 商品主图路径列表。查不到标品走一键申请时，器械注册证书（最多 1 张）
        和外包装图片（1~5 张）这两项必传，暂时拿主图占位（mock 测试）；
        真实场景应由接口单独提供这两个字段各自的图片。
        return: True=已完成（勾选或已提交申请），False=失败（调用方记 skipped）
        """
        self.step = "health"
        # 默认按一级类目判断走哪套标品流程：营养保健=食品标品，其余=医疗器械。
        if variant is None:
            variant = "food" if (product.get("categories") or [None])[0] == "营养保健" else "device"
        # 1. 点 SKU 表「健康标品」列下的「请设置」
        trig = self.run_js(self.HEALTH_TRIGGER_JS)
        self.runtime.log("health.open", f"触发元素: {trig}", self.step, level="INFO")
        if not isinstance(trig, dict) or trig.get("state") != "ok":
            self.runtime.log("health.open", f"「请设置」定位失败: {trig}", self.step, level="WARNING")
            return False
        cell = self.ele('css:[data-health-trigger="1"]', timeout=2)
        if not cell:
            return False
        # 点击前先快照：点开后用 diff 认新增的弹窗，不依赖标题文字
        # （实测按「选择健康标品」搜 totalWithText=0，标题可能带 ® 等字符）
        self.run_js(self.HEALTH_SNAPSHOT_JS)
        cell.click()
        time.sleep(2.0)                      # iframe 加载 + 对话框渲染需要时间
        # 关键：该对话框在独立 iframe 里（根节点 #root，发品页是 #app），
        # 必须在 frame 内执行 JS，主文档里 querySelectorAll 什么都找不到
        self._health_frame_obj = "unset"     # 重置缓存，重新探测 frame
        dlg = self._health_js(self.HEALTH_DIALOG_JS)
        if not (isinstance(dlg, dict) and dlg.get("found")):
            time.sleep(2.0)
            self._health_frame_obj = "unset"
            dlg = self._health_js(self.HEALTH_DIALOG_JS)
        if not isinstance(dlg, dict) or not dlg.get("found"):
            self.runtime.log("health.open", f"对话框未出现: {dlg}", self.step, level="WARNING")
            return False
        self.runtime.log("health.open_dialog", "选择健康标品对话框已打开", self.step,
                         text=dlg.get("text"), labelCount=dlg.get("labelCount"),
                         inputCount=dlg.get("inputCount"))

        # 2. 选类型选项卡：医疗器械走「医疗器械/非医疗器械」，
        #    营养保健走「蓝帽保健品/非蓝帽保健品」（按是否保健食品区分蓝帽）。
        if variant == "food":
            is_hf = (product.get("attributes") or {}).get("是否保健食品", "")
            self._health_pick_type("蓝帽保健品" if "食健字" in is_hf else "非蓝帽保健品")
        else:
            self._health_pick_type(device_kind)

        # 3. 填查询条件。截图确认的四个字段：品牌、产品名称、批准文号、产品规格
        #    （不是「注册证号/备案凭证号」——实际页面文案是「批准文号」）
        brand_raw = (product.get("brand") or "").strip()
        brand = re.split(r"[-\s]", brand_raw)[0].strip() or brand_raw
        reg_no = (product.get("approvalNo") or "").strip()
        # 简表（data.xlsx）里「规格」落在 productSpec，product["spec"] 是销售规格
        # （简表没有销售规格列，为空）——两者都试，取第一个有值的
        spec = (product.get("spec") or product.get("productSpec") or "").strip()
        title = (product.get("title") or "").strip()
        if brand:
            self._health_fill("品牌", brand)
        if title:
            self._health_fill("产品名称", title)
        if reg_no:
            # 表单文案是「注册证号/备案凭证号」，个别版本是「批准文号」——都试
            for lab in ("注册证号", "批准文号"):
                if self._health_fill(lab, reg_no):
                    break
        if spec:
            self._health_fill("产品规格", spec)

        # 4. 查询
        if not self._health_click("查询"):
            return False
        time.sleep(2.0)                       # 结果列表走接口，比表单渲染慢

        # 5. 有结果就勾选第一条并「下一步」；无结果走一键申请新标品。
        #
        # 必须用 HEALTH_RESULT_JS 单独数结果行：data-health-dialog 标记的是
        # 查询表单容器，结果列表不在它里面。在表单里数 checkbox 行会把表单
        # 自己的复选框误当成 1 条结果，导致一键申请永远走不到（实测踩过）。
        res = self._health_js(self.HEALTH_RESULT_JS)
        ok = isinstance(res, dict) and res.get("state") == "ok"
        row_count = res.get("rowCount", 0) if ok else 0
        if ok:
            self.runtime.log("health.result", f"结果区: 行数={row_count}", self.step,
                             areaCls=res.get("areaCls"), allRowCount=res.get("allRowCount"),
                             emptyText=res.get("emptyText"), emptyish=res.get("emptyish"),
                             firstTexts=res.get("firstTexts"), areaText=res.get("areaText"))
        else:
            # 结果区没定位到。此时不能当「有结果」——页面上没有可勾选的行，
            # 按无结果走一键申请新标品（与业务预期一致：查不到就申请新的）。
            # 同时把真实结构打全（topContainers/formChain），下一轮照事实补定位。
            self.runtime.log("health.result", f"结果区未定位到，按无结果处理: {res}",
                             self.step, level="INFO")
        # emptyish 优先于 rowCount：「暂无数据」也常渲染成一行 tr
        if ok and not res.get("emptyish") and row_count:
            if not self._health_pick_first_row():
                return False
            if not self._health_click("下一步"):
                return False
            # 选中已有标品后同样弹出「标品设置」，也要点保存完成绑定
            self._safe(self._health_save_binding)
            return True
        # 无结果 → 一键申请新标品
        self.runtime.log("health.query", "未查到标品，转一键申请新标品", self.step, level="WARNING")
        if variant == "food":
            return self._apply_new_food_standard(product, brand, reg_no, spec, files=files)
        return self._apply_new_standard(product, brand, reg_no, spec, files=files)

    def _health_pick_first_row(self):
        """勾选结果区第一行的选择框。"""
        picked = self._health_js("""
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const cls = n => (n.className || '').toString();
const txt = n => (n.textContent || '').replace(/\\s+/g, ' ').trim();
const ROW = '.fit-pro-table-tr, tbody tr';
const HEAD = '.fit-pro-table-thead, .fit-pro-table-header, thead, [class*="thead"]';
const EMPTY = /^(暂无|没有|未找到|无匹配|查无)/;
const area = document.querySelector('[data-health-result="1"]');
if (!area) return {state: 'no-area'};
const heads = [...area.querySelectorAll(HEAD)];
const rows = [...area.querySelectorAll(ROW)].filter(vis)
  .filter(n => !heads.some(h => h === n || h.contains(n)))
  .filter(n => txt(n) && !EMPTY.test(txt(n)));
if (!rows.length) return {state: 'no-rows'};
const row = rows[0];
// 行首是勾选框：优先 input，其次自研 checkbox 组件
const box = row.querySelector('input[type="checkbox"], input[type="radio"], [class*="checkbox"], [class*="radio"]');
const target = box || row;
target.setAttribute('data-health-row', '1');
return {state: 'ok', hasBox: !!box,
        boxCls: box ? cls(box).slice(0, 50) : '',
        rowText: txt(row).slice(0, 70)};
""")
        if not isinstance(picked, dict) or picked.get("state") != "ok":
            self.runtime.log("health.pick", f"结果行定位失败: {picked}", self.step, level="WARNING")
            return False
        frame = self._health_frame()
        el = (frame.ele('css:[data-health-row="1"]', timeout=2) if frame else None) \
            or self.ele('css:[data-health-row="1"]', timeout=2)
        if not el:
            self.runtime.log("health.pick", "取不到结果行元素", self.step, level="WARNING")
            return False
        el.click()
        self.runtime.log("health.pick", f"已勾选: {picked.get('rowText')}", self.step)
        time.sleep(0.5)
        return True

    def _safe(self, fn, *args, **kwargs):
        """执行健康标品的一个步骤，异常只记日志不往外抛。

        为什么需要：run_js 遇到 JS 运行错误会抛异常（实测 TypeError 就是这么
        把整个 health_standard 掀翻的，导致后面两张图上传和提交全没执行）。
        健康标品是增强项，一步崩不该让其余步骤跟着完蛋。
        """
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("health.step_error",
                             f"{getattr(fn, '__name__', 'step')} 执行异常: {exc}",
                             self.step, level="WARNING")
            return False

    def _health_select(self, label, value):
        """申请表单里的自研下拉：点开触发框 → 在弹出层按文字选选项。

        与主页面 basic_form.select_option 同一套路（快照→点击→diff 找选项→
        Python 真实点击），因为这套自研组件只认真实输入，JS 合成事件无效
        （下拉枚举值那一轮 0/67 就是这么来的）。
        """
        if not value:
            return False
        js = self.HEALTH_SELECT_TRIGGER_JS.replace("__LABEL__", json.dumps(label))
        trig = self._health_js(js)
        if not isinstance(trig, dict) or trig.get("state") != "ok":
            self.runtime.log("health.select", f"{label} 触发框定位失败: {trig}",
                             self.step, level="WARNING")
            return False
        self.run_js(self.HEALTH_SNAPSHOT_JS)      # 快照供 diff 认弹出层
        frame = self._health_frame()
        el = (frame.ele('css:[data-health-select="1"]', timeout=2) if frame else None) \
            or self.ele('css:[data-health-select="1"]', timeout=2)
        if not el or el.click() is False:
            self.runtime.log("health.select", f"{label} 触发框点击失败", self.step, level="WARNING")
            return False
        time.sleep(0.6)                           # 选项可能异步渲染
        pick = self._health_js(
            self.HEALTH_SELECT_OPTION_JS.replace("__VALUE__", json.dumps(value)))
        if not isinstance(pick, dict) or not pick.get("ok"):
            # 远程搜索下拉（品牌 adv-select）展开时只渲染默认前几个选项，
            # 目标值不一定在首批（截图实测：浮层默认只有「复舒芬/玛尚廷…」，
            # 输入「万益蓝（WONDERLAB）」后选项才出现）——输入关键词再找一次。
            if not self._health_type_and_pick(el, value):
                self.runtime.log("health.select", f"{label} 未找到选项「{value}」: {pick}",
                                 self.step, level="WARNING")
                return False
        frame = self._health_frame()
        opt = (frame.ele('css:[data-health-option="1"]', timeout=2) if frame else None) \
            or self.ele('css:[data-health-option="1"]', timeout=2)
        if not opt or opt.click() is False:
            self.runtime.log("health.select", f"{label} 选项点击失败", self.step, level="WARNING")
            return False
        self.runtime.log("health.select", f"已选 {label}={value}", self.step)
        time.sleep(0.3)
        return True

    def _health_type_and_pick(self, el, value):
        """远程搜索下拉兜底：往触发框输入关键词，等搜索结果出来再标记选项。

        与 basic_form._type_and_pick 同思路。关键词取首段——
        「复舒芬[1652476] -湖南及正医药科技有限公司」这类合并字符串，
        首段才是搜索词；无分隔符时原样输入。
        """
        keyword = re.split(r"[-\s]", str(value))[0].strip() or str(value)
        try:
            box = el if (el.tag or "").lower() == "input" else el.ele("tag:input", timeout=1)
        except Exception:  # noqa: BLE001
            return False
        if not box:
            return False
        try:
            box.input(keyword)
        except Exception:  # noqa: BLE001
            return False
        time.sleep(1.2)                       # remote-method 防抖 + 接口往返
        pick = self._health_js(
            self.HEALTH_SELECT_OPTION_JS.replace("__VALUE__", json.dumps(value)))
        return isinstance(pick, dict) and bool(pick.get("ok"))

    def _health_upload(self, label, paths, limit=None):
        """申请表单的图片上传：直接往 file input 里塞文件，不点「上传」按钮。

        为什么不点按钮：点它会弹 Windows 原生文件选择框（截图确认），
        Page.setInterceptFileChooserDialog 拦不住（主图上传的 CDP 路径
        同样没捕获到 fileChooserOpened），原生框是模态的会卡住自动化。

        做法：定位表单项里的 input[type=file]，用 DataTransfer 构造 File
        塞进 input.files，再派发 change 事件。组件监听的是 input 的 change，
        文件是真实设置进去的，组件能正常读到。全程不弹任何系统对话框。

        paths: 待上传图片路径列表，张数按各字段的业务要求由调用方给
        （器械注册证书最多 1 张、外包装图片 1~5 张）。
        limit: 兜底截断，防止多传给组件拒收（组件通常自己也有 maxCount）。

        多张怎么传：input 带 multiple 就一次塞完；不带 multiple 只能一张一张来
        ——组件的 change 处理只读 files[0]，一次塞 5 张实际上只上传了第 1 张，
        外包装图片「至少 1 张」的校验会过得莫名其妙。
        """
        if not paths:
            return False
        paths = list(paths)[:limit] if limit else list(paths)
        # 1. 定位 file input（顺带拿到 accept / multiple）
        def locate():
            return self._health_js(self.HEALTH_UPLOAD_INPUT_JS.replace(
                "__LABEL__", json.dumps(label)))

        info = locate()
        if not isinstance(info, dict) or info.get("state") != "ok":
            self.runtime.log("health.upload", f"{label} 的 file input 定位失败: {info}",
                             self.step, level="WARNING")
            return False
        # 2. 读文件转 base64（图片几百 KB，走字符串传递足够）
        items = []
        for p in paths:
            try:
                data = Path(p).read_bytes()
            except Exception as exc:  # noqa: BLE001
                self.runtime.log("health.upload", f"{label} 读取失败 {p}: {exc}",
                                 self.step, level="WARNING")
                continue
            suffix = Path(p).suffix.lower()
            mime = {".png": "image/png", ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg"}.get(suffix, "image/png")
            items.append({"name": Path(p).name, "type": mime,
                          "b64": base64.b64encode(data).decode("ascii")})
        if not items:
            self.runtime.log("health.upload", f"{label} 无可读图片", self.step, level="WARNING")
            return False
        # 3. 分批写入。multiple 一次搞定，否则逐张（中间留时间等上一张传完）
        batches = [items] if info.get("multiple") else [[it] for it in items]
        total, names, accept, rechecks = 0, [], info.get("accept"), []
        for idx, batch in enumerate(batches):
            # 每张重新定位一次：组件上传完可能重建 input 节点，缓存的选择器会失效
            if idx:
                time.sleep(1.5)                       # 等上一张上传完并渲染出预览
                info = locate()
                if not (isinstance(info, dict) and info.get("state") == "ok"):
                    self.runtime.log("health.upload",
                                     f"{label} 第 {idx + 1} 张重新定位失败: {info}",
                                     self.step, level="WARNING")
                    break
            res = self._safe(self._health_js,
                             self.HEALTH_UPLOAD_FILES_JS.replace("__ITEMS__", json.dumps(batch)))
            if not (isinstance(res, dict) and res.get("ok")):
                self.runtime.log("health.upload",
                                 f"{label} 第 {idx + 1} 张写入失败: {res}", self.step,
                                 level="WARNING")
                break
            total += int(res.get("count") or 0)
            names.extend(res.get("names") or [])
            accept = res.get("accept") or accept
            rechecks.append(res.get("recheck"))
        if total <= 0:
            self.runtime.log("health.upload", f"{label} 一张都没传上去", self.step,
                             level="WARNING")
            return False
        self.runtime.log("health.upload",
                         f"{label} 已写入 {total}/{len(items)} 张图", self.step,
                         names=names, accept=accept, multiple=bool(info.get("multiple")),
                         # recheck 全 0 是正常的：组件 change 里会同步清空 input.value
                         # 以便重选同一文件；只有 count>0 而预览始终出不来时才可疑
                         recheck=rechecks)
        time.sleep(2.0)                       # 等上传完成 + 预览渲染
        return True

    # 申请新标品表单结构 dump：一次看清每个表单项的 label / 控件类型 / 文案。
    # 品牌下拉连失败日志都没打全过（截图里始终是「请选择」），
    # 靠猜 select 的类名已经错过多轮——直接照事实改。
    HEALTH_FORM_DUMP_JS = """
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const txt = n => (n.textContent || '').replace(/\\s+/g, ' ').trim();
const cls = n => (n.className || '').toString();
const dlg = document.querySelector('[data-health-dialog="1"]');
if (!dlg) return {state: 'no-dialog'};
const all = [...dlg.querySelectorAll('[class*="form-item"]')].filter(vis);
// 只保留最外层：表单项可能嵌套，内层的 label/文案会被外层重复计入
const items = all.filter(n => !all.some(m => m !== n && m.contains(n)));
return {state: 'ok', items: items.map(it => {
  const lab = it.querySelector('label');
  const file = it.querySelector('input[type="file"]');
  const inputs = [...it.querySelectorAll('input')].filter(i => i.type !== 'file');
  return {label: lab ? txt(lab).slice(0, 24) : '',
          title: lab ? (lab.getAttribute('title') || '') : '',
          itemCls: cls(it).slice(0, 55),
          hasFile: !!file,
          accept: file ? (file.getAttribute('accept') || '').slice(0, 45) : '',
          inputCount: inputs.length,
          shortTexts: [...it.querySelectorAll('*')].filter(vis)
            .map(n => txt(n)).filter(t => t && t.length <= 12).slice(0, 10)};
}).filter(x => x.label)};
"""

    # 提交标品申请后弹出的「标品设置」对话框：把新建的标品列成表格
    # （标品信息/品牌/注册证号/产品规格/件数），要点「保存」才真正绑到 SKU。
    # 不点的话健康标品列还是空的，商品照样提交不了。
    HEALTH_SAVE_JS = """
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cls = n => (n.className || '').toString();
// 对话框识别：标题「标品设置」或工具条「继续添加标品」。
// 这两个是业务文案，比 class 稳（这套组件类名换过好几版）。
const dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /标品设置|继续添加标品/.test((n.textContent || '').trim()))
  .filter(n => { const r = n.getBoundingClientRect(); return r.width > 300 && r.height > 150; });
if (!dlgs.length) return {state: 'no-dialog'};
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
// 「保存」按钮：文字精确相等（别用包含匹配，页面别处也有「保存为模板」之类）
const btns = [...dlg.querySelectorAll('button, [role="button"], a, span, div')].filter(vis)
  .filter(n => norm(n.textContent) === '保存');
if (!btns.length) return {state: 'no-save',
                          dlgBtns: [...dlg.querySelectorAll('button')].filter(vis)
                            .map(n => norm(n.textContent)).filter(Boolean).slice(0, 10)};
const target = btns.reduce((a, b) => (a.contains(b) ? b : a));
const clickable = target.closest('button, [role="button"], [class*="btn"]') || target;
clickable.setAttribute('data-health-save', '1');
return {state: 'ok', cls: cls(clickable).slice(0, 60)};
"""

    def _health_save_binding(self, timeout=20):
        """提交标品申请后，在「标品设置」对话框里点「保存」完成绑定。

        对话框可能还在 iframe 里，也可能提交后 iframe 关了回到主文档——
        两处都试，并且轮询等待（提交后要走接口，弹窗不是立刻出现的）。
        """
        deadline = time.time() + timeout
        info = None
        while time.time() < deadline:
            # iframe 可能已随提交关闭/重建，每轮重新探测
            self._health_frame_obj = "unset"
            info = self._health_js(self.HEALTH_SAVE_JS)
            if not (isinstance(info, dict) and info.get("state") == "ok"):
                info = self.run_js(self.HEALTH_SAVE_JS)     # 退回主文档再试
            if isinstance(info, dict) and info.get("state") == "ok":
                break
            time.sleep(1.0)
        if not (isinstance(info, dict) and info.get("state") == "ok"):
            self.runtime.log("health.save", f"「标品设置」或「保存」定位失败: {info}",
                             self.step, level="WARNING")
            return False
        frame = self._health_frame()
        el = (frame.ele('css:[data-health-save="1"]', timeout=2) if frame else None) \
            or self.ele('css:[data-health-save="1"]', timeout=2)
        if not el or el.click() is False:
            self.runtime.log("health.save", "「保存」点击失败", self.step, level="WARNING")
            return False
        self.runtime.log("health.save", "已点「保存」，标品已绑定到 SKU", self.step)
        time.sleep(2.0)                   # 等保存请求返回
        return True

    def _health_close_apply(self):
        """关闭未提交成功的健康标品弹窗（申请表单「返回」/查询框「取消」）。

        为什么必须关：申请表单是模态弹窗，失败直接 return 会把它留在页面
        最上层；主流程后续填描述/物流用的是真实鼠标点击（按元素坐标落点），
        落点被弹窗挡住就会点到弹窗上——实测点中了刚上传的凭证图缩略图
        （a[target=_blank]），弹出图片新标签页；无理由退货/发货地的下拉
        点击也被弹窗吞掉（浮层文案为空）。
        """
        for text in ("返回", "取消"):
            if self._safe(self._health_click, text):
                return
        self.runtime.log("health.apply", "未能关闭申请弹窗（返回/取消都没点到）",
                         self.step, level="WARNING")

    def _apply_new_standard(self, product, brand, reg_no, spec, files=None):
        """一键申请新标品：填表单 → 上传证书 + 外包装图 → 确认提交申请。

        必填项（截图确认）：标品库(默认医疗器械)、品牌(下拉)、注册证号、
        产品规格、医疗器械名称、器械注册证书(最多1张)、外包装图片(1~5张)。
        缺任何一项都提交不了——这就是「数据不完整提交不了」的原因。
        """
        if not self._health_click("一键申请新标品"):
            return False
        time.sleep(2.0)                       # 申请表单是另一个弹窗，渲染更慢
        # 必须先识别申请表单并改打标记：_health_fill/_health_click 都认
        # data-health-dialog，不换标记会继续填/点到背后那个查询表单
        # （查询表单和申请表单标签不同，靠「医疗器械名称」区分）
        dlg = self._health_js(self.HEALTH_APPLY_DIALOG_JS)
        if not (isinstance(dlg, dict) and dlg.get("found")):
            self.runtime.log("health.apply", f"申请表单未出现: {dlg}", self.step, level="WARNING")
            return False
        self.runtime.log("health.apply", "申请表单已打开", self.step,
                         cls=dlg.get("cls"), labels=dlg.get("labels"))
        # 先把表单结构打出来：品牌是自研 select，类名猜不准（连失败日志都没打全过），
        # 有了这份结构才能一次改对触发框定位
        dump = self._safe(self._health_js, self.HEALTH_FORM_DUMP_JS)
        if isinstance(dump, dict) and dump.get("state") == "ok":
            self.runtime.log("health.apply_form", f"申请表单项: {[i.get('label') for i in dump.get('items', [])]}", self.step)
        # 品牌是自研下拉（显示「请选择」），不是输入框——必须走 _health_select。
        # 优先用接口/mock 单独给的 healthBrand（干净、能和品牌库对上），
        # 它常是「XX[编号]-XX公司」这种脏数据，直接匹配必然选不中。
        apply_brand = self._clean_brand(product.get("healthBrand") or brand).strip()
        brand_ok = self._safe(self._health_select, "品牌", apply_brand)
        title = (product.get("title") or product.get("productName") or "").strip()
        if title:
            self._safe(self._health_fill, "医疗器械名称", title)
        if reg_no:
            # 表单文案是「注册证号/备案凭证号」，个别版本是「批准文号」——都试
            for lab in ("注册证号", "批准文号"):
                if self._safe(self._health_fill, lab, reg_no):
                    break
        if spec:
            for lab in ("规格", "产品规格"):
                if self._safe(self._health_fill, lab, spec):
                    break
        # 两张必传图，张数要求不同（截图确认）：
        #   器械注册证书 —— 最多 1 张
        #   外包装图片   —— 至少 1 张，最多 5 张
        # 之前两张都写死 imgs[:1]，外包装被砍成 1 张，多出来的主图白白浪费。
        #
        # 主图就是产品图，拿它当注册证书和外包装的占位（mock 测试用）；
        # 真实场景应由接口另外给这两个字段的图片地址。
        # 外包装优先用证书之外的图（够 2 张时不重复用同一张），
        # 只有 1 张主图时才退回复用；两个字段各留 limit 兜底，防止传超被组件拒。
        imgs = [str(p) for p in (files or [])]
        cert_ok = self._safe(self._health_upload, "器械注册证书", imgs[:1], limit=1) \
            if imgs else False
        pack_ok = self._safe(self._health_upload, "外包装图片", imgs[1:6] or imgs[:1], limit=5) \
            if imgs else False
        # 必填项没齐就不能提交：缺项时京东会拦下，而我们却记了「已提交」，
        # 事后从结果列看不出申请其实没递上去（上一轮就是这么误报的）。
        missing = [n for n, ok in (("品牌", brand_ok),
                                   ("器械注册证书", cert_ok),
                                   ("外包装图片", pack_ok)) if not ok]
        if missing:
            self.runtime.log("health.apply",
                             f"必填项未完成，不提交申请：{'、'.join(missing)}",
                             self.step, level="WARNING")
            self._health_close_apply()
            return False
        if not self._health_click("确认提交申请"):
            self._health_close_apply()
            return False
        self.runtime.log("health.apply", "新标品申请已提交", self.step)
        # 提交后还会弹出「标品设置」对话框，必须点「保存」才把标品绑到 SKU 上。
        # 保存失败不影响主流程（标题/价格/库存/主图都已填好），只记 skipped。
        self._safe(self._health_save_binding)
        return True

    def _apply_new_food_standard(self, product, brand, reg_no, spec, files=None):
        """一键申请新标品（营养保健食品）：填表单 → 上传三证图 → 确认提交申请。

        必填项（按营养保健截图，文案以实际页面为准，不符则按真实文案微调）：
        品牌(下拉)、产品名称、批准文号、产品规格、资质有效期(日期)、
        产品外包装、产品说明书、保健食品注册证/备案凭证图。
        """
        if not self._health_click("一键申请新标品"):
            return False
        time.sleep(2.0)
        dlg = self._health_js(self.HEALTH_APPLY_DIALOG_JS)
        if not (isinstance(dlg, dict) and dlg.get("found")):
            self.runtime.log("health.apply", f"申请表单未出现: {dlg}", self.step, level="WARNING")
            return False
        self.runtime.log("health.apply", "营养保健申请表单已打开", self.step,
                         cls=dlg.get("cls"), labels=dlg.get("labels"))
        dump = self._safe(self._health_js, self.HEALTH_FORM_DUMP_JS)
        if isinstance(dump, dict) and dump.get("state") == "ok":
            self.runtime.log("health.apply_form", f"申请表单项: {[i.get('label') for i in dump.get('items', [])]}", self.step)
        apply_brand = self._clean_brand(product.get("healthBrand") or brand).strip()
        brand_ok = self._safe(self._health_select, "品牌", apply_brand)
        title = (product.get("title") or product.get("productName") or "").strip()
        if title:
            self._safe(self._health_fill, "产品名称", title)
        if reg_no:
            # 营养保健表单用「批准文号」；「注册证号」仅作静默兜底
            if not self._safe(self._health_fill, "批准文号", reg_no):
                self._safe(self._health_fill, "注册证号", reg_no, silent=True)
        if spec:
            # 同理：主用「产品规格」，兜底「规格」
            if not self._safe(self._health_fill, "产品规格", spec):
                self._safe(self._health_fill, "规格", spec, silent=True)
        # 资质有效期是食品申请表单的必填日期（器械表单没有此字段，别往那边加）
        validity = (product.get("healthLicenseValidity") or "").strip()
        validity_ok = bool(self._safe(self._health_fill_date, "资质有效期", validity)) \
            if validity else False
        imgs = [str(p) for p in (files or [])]
        if imgs:
            # mock 测试：三张图都拿主图占位；真实场景应由接口另给各自图片
            pack_ok = self._safe(self._health_upload, "产品外包装", imgs[:1], limit=1)
            manual_ok = self._safe(self._health_upload, "产品说明书", imgs[:1], limit=1)
            cert_ok = self._safe(self._health_upload, "保健食品注册证/备案凭证图", imgs[:1], limit=1)
        else:
            pack_ok = manual_ok = cert_ok = False
        missing = [n for n, ok in (("品牌", brand_ok),
                                   ("产品外包装", pack_ok),
                                   ("产品说明书", manual_ok),
                                   ("保健食品注册证/备案凭证图", cert_ok),
                                   ("资质有效期", validity_ok)) if not ok]
        if missing:
            self.runtime.log("health.apply",
                             f"必填项未完成，不提交申请：{'、'.join(missing)}",
                             self.step, level="WARNING")
            self._health_close_apply()
            return False
        if not self._health_click("确认提交申请"):
            self._health_close_apply()
            return False
        self.runtime.log("health.apply", "营养保健新标品申请已提交", self.step)
        self._safe(self._health_save_binding)
        return True

    # 商品描述：wangEditor 富文本编辑器。
    # 编辑区是 contenteditable 的 div（wangEditor5 结构：
    #   div.w-e-text-container > div.w-e-editor[contenteditable=true]），
    # 占位文案「请输入正文」。工具栏那一堆按钮不用管，直接往编辑区写文字。
    # 页面上可能有多个 contenteditable（图文编辑/商详编辑两个 tab 各一个），
    # 取面积最大的那个可见的。
    DESCRIPTION_EDITOR_JS = """
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const cls = n => (n.className || '').toString();
const txt = n => (n.textContent || '').replace(/\\s+/g, ' ').trim();
const cands = [...document.querySelectorAll('[contenteditable="true"]')].filter(vis)
  .filter(n => { const r = n.getBoundingClientRect(); return r.width > 200 && r.height > 60; });
if (!cands.length) return {state: 'no-editor'};
const ed = cands.reduce((a, b) =>
  (a.getBoundingClientRect().width * a.getBoundingClientRect().height
   >= b.getBoundingClientRect().width * b.getBoundingClientRect().height) ? a : b);
// 滚到可见区域再标记：商品描述在页面下方，不在视口里点不中
ed.scrollIntoView({block: 'center'});
ed.setAttribute('data-desc-editor', '1');
return {state: 'ok', cls: cls(ed).slice(0, 60),
        size: (() => { const r = ed.getBoundingClientRect();
                       return {w: Math.round(r.width), h: Math.round(r.height)}; })(),
        placeholder: txt(ed).slice(0, 30)};
"""

    def description(self, product):
        """商品描述：往富文本编辑器里写商品简介。

        文案来源：接口 formFields.summary → product.summary → 商品标题。
        都取不到就跳过（不是所有类目都要求描述，且静默跳过不会阻断上架）。
        """
        self.step = "description"
        fields = product.get("formFields") or {}
        text = (fields.get("summary") or product.get("summary") or "").strip()
        if not text:
            text = (product.get("title") or "").strip()
        if not text:
            self.runtime.log("description.skipped", "没有可用的描述文案", self.step, level="WARNING")
            return
        info = self.run_js(self.DESCRIPTION_EDITOR_JS)
        if not isinstance(info, dict) or info.get("state") != "ok":
            self.runtime.log("description.editor_miss", f"编辑区定位失败: {info}",
                             self.step, level="WARNING")
            return
        el = self.ele('css:[data-desc-editor="1"]', timeout=2)
        if not el:
            self.runtime.log("description.editor_miss", "取不到编辑区元素",
                             self.step, level="WARNING")
            return
        el.click()                                  # 先聚焦，否则 insertText 不生效
        el.input(text)
        time.sleep(0.3)
        # 回读校验：去空白后比对（编辑器可能给文字加 <p> 包裹，textContent 仍可取到）
        actual = (el.text or "").strip()
        if text.replace(" ", "") not in actual.replace(" ", ""):
            self.runtime.log("description.mismatch", "描述写入后回读不一致", self.step,
                             level="WARNING", expected=text[:40], actual=actual[:40])
            return
        self.runtime.log("description.filled", "商品描述已填写", self.step,
                         length=len(text), text=text[:60])

    def transport(self, name=None):
        if not self.visible("transport"):
            return
        self.step = "transport"
        self.click("transport")
        options = self.wait(lambda: self.page.eles(self.selectors["transportOption"]) or None, "运费模板下拉未出现")
        target = next((item for item in options if name and name in item.text), None) if name else options[0]
        if target is None:
            raise FlowError("INPUT_INVALID", f"未找到运费模板：{name}")
        if target.click() is False:
            raise FlowError("PAGE_LAYOUT_CHANGED", "运费模板选择失败")
        self.runtime.log("transport.selected", "运费模板已选择", self.step, transportName=name or target.text)

    def _dump_form_structure(self):
        """诊断：打印编辑页所有表单项的真实结构（label / 控件 tag / class / placeholder）。

        SELECTORS 里的货号、型号、品牌等 xpath 是「按商品标题的模式推断」出来的，
        与实际页面不符时只会静默 skip，事后极难排查（本轮货号/型号就是这样）。
        这里一次性 dump 全部表单项，据此重写 xpath，避免逐个猜。
        """
        try:
            items = self.page.run_js("""
const items = [...document.querySelectorAll(
  '.jd-form-item, .rcd-form-item, .shop-form-item, [class*="form-item"]')];
const txt = n => (n.textContent || '').replace(/\\s+/g, ' ').trim();
return items.slice(0, 60).map(it => {
  const label = it.querySelector('.jd-form-item__label, label, [class*="label"]');
  const ctrl = it.querySelector('input, textarea, select');
  return {
    label: label ? txt(label).slice(0, 20) : '',
    title: label ? (label.getAttribute('title') || '').slice(0, 20) : '',
    itemCls: (it.className || '').toString().split(/\\s+/)[0],
    ctrl: ctrl ? ctrl.tagName.toLowerCase() : '-',
    ctrlCls: ctrl ? (ctrl.className || '').toString().slice(0, 45) : '',
    ph: ctrl ? (ctrl.getAttribute('placeholder') || '').slice(0, 16) : '',
    ro: ctrl ? (ctrl.readOnly ? 'RO' : '') : '',
  };
}).filter(x => x.label);
""")
            self.runtime.log("form.structure", f"表单项结构（{len(items)} 项）: {[i.get('label') for i in items]}", self.step)
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("form.structure", f"诊断失败: {exc}", self.step, level="WARNING")

    def _dump_image_area(self):
        """诊断：主图上传区结构。imageSlot 定位不到时打印真实容器与上传控件。

        #wareskuimg 已不存在（诊断 hasWareskuImg=False），需要新的定位依据：
        file input 挂在什么容器下、可点的上传占位长什么样。
        """
        try:
            info = self.page.run_js("""
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const txt = n => (n.textContent || '').replace(/\\s+/g, ' ').trim();
const cls = n => (n.className || '').toString().slice(0, 55);
// 所有 file input 及其容器链：主图上传最终都要落到某个 input[type=file]
const fileInputs = [...document.querySelectorAll('input[type="file"]')].map(n => ({
  vis: vis(n), accept: (n.getAttribute('accept') || '').slice(0, 30), multiple: !!n.multiple,
  parentCls: n.parentElement ? cls(n.parentElement) : '',
  grandCls: (n.parentElement && n.parentElement.parentElement) ? cls(n.parentElement.parentElement) : '',
}));
// 可点的上传占位：文字含「上传/主图」且子节点不多的元素
const upHits = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /上传|主图/.test(txt(n)) && n.children.length <= 3
              && ['DIV', 'LI', 'SPAN', 'I'].includes(n.tagName)).slice(0, 15)
  .map(n => ({text: txt(n).slice(0, 20), tag: n.tagName.toLowerCase(), cls: cls(n)}));
return {hasWareskuImg: !!document.querySelector('#wareskuimg'),
        fileInputCount: fileInputs.length, fileInputs: fileInputs.slice(0, 6),
        upHits};
""")
            self.runtime.log("form.image_area", f"主图区结构: {info}", self.step, level="WARNING")
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("form.image_area", f"诊断失败: {exc}", self.step, level="WARNING")

    def form(self, product, files, transport_name=None):
        self.step = "form"
        self.wait(lambda: self.visible("content"), "商品编辑页未加载")
        # 先把真实表单项结构打出来：SELECTORS 里多个 xpath 是按模式推断的，
        # 与实际不符时只会静默 skip（本轮货号/型号/国产/进口全中），
        # 有了这份结构才能一次性改对，不用逐个猜
        self._dump_form_structure()
        fields = product.get("formFields") or {}
        brand = product.get("brand") or fields.get("brand")
        if brand:
            product.setdefault("attributes", {}).setdefault("品牌", brand)

        # 基础信息区：配置驱动填写（名称/类型/取值来源全在 basic_form.FORM_FIELDS）。
        # 相比原来的逐字段硬编码，字段不存在时是跳过而非等满超时——
        # 之前货号输入框就是这样白等 40 秒后报 PAGE_TIMEOUT。
        from modules.basic_form import fill_basic_form, FORM_FIELDS, CATEGORY_VALUE_MAPPING
        filled, skipped = fill_basic_form(self, product)
        # FORM_FIELDS + CATEGORY_VALUE_MAPPING 认领的字段名集合：properties() 不再碰这些，
        # 否则同一字段会被两条路径各处理一次（品牌就这样在 skipped 里报了两遍）。
        # CATEGORY_VALUE_MAPPING 里登记的是「类目特有字段」，值同样来自 attributes，
        # 由 fill_basic_form 的 build_field_plan 统一填，properties() 只兜底剩余的
        # attributes（如 类别/国产·进口/适用人群 这类不在 mapping 里、由页面属性区直接定位的）。
        FORM_OWNED_FIELDS = tuple(FORM_FIELDS) + tuple(CATEGORY_VALUE_MAPPING)
        # 边填边记：中途抛异常时 main.py 也要能拿到已填/未填清单，
        # 否则 FAILED 行的结果列只有一句「失败」，看不出进行到哪
        self.last_form_result = {"filled": list(filled), "skipped": list(skipped)}
        if self.visible("known"):
            self.click("known")
        # 动态属性兜底：attributes 里上述已认领字段之外的走 properties()。
        # 已认领字段不要重复填——重复点开远程搜索下拉可能把已选值重置掉，
        # 而且会在 skipped 里报两次，看不出真正原因。
        owned = set(FORM_OWNED_FIELDS)
        prop_product = dict(product)
        prop_product["attributes"] = {k: v for k, v in (product.get("attributes") or {}).items()
                                      if k not in owned}
        prop_filled, prop_skipped = self.properties(prop_product)
        skipped.extend(prop_skipped)
        self.spec(product)
        self.sale_spec(product)
        self.sku(product)
        self.images(product, files)
        # 健康标品：图片之后、运费之前的必填项。
        # 失败不中断——但要记进 skipped，让结果列能看出是哪一项没完成
        # （之前只打日志，Excel 里永远是个固定的「已填写，待提交」）。
        try:
            if not self.health_standard(product, files=files):
                skipped.append("健康标品(未完成)")
        except Exception as exc:  # noqa: BLE001
            skipped.append(f"健康标品(异常:{exc})")
            self.runtime.log("health.failed", f"健康标品处理异常: {exc}",
                             self.step, level="WARNING")
        # 商品描述：wangEditor 富文本。失败不中断（描述非所有类目都必填）
        try:
            self.description(product)
        except Exception as exc:  # noqa: BLE001
            skipped.append(f"商品描述(异常:{exc})")
            self.runtime.log("description.failed", f"商品描述处理异常: {exc}",
                             self.step, level="WARNING")
        # 商品物流：毛重、无理由退货等。必填项缺失时提交会被拦，
        # 所以失败要显式记进 skipped，不能静默。
        from modules.basic_form import fill_logistics_form
        log_filled, log_skipped = fill_logistics_form(self, product)
        for item in log_skipped:
            skipped.append(f"物流:{item}")
        self.runtime.log("logistics.filled", "商品物流填写完成", self.step,
                         filled="、".join(log_filled) or "无",
                         skipped="、".join(log_skipped) or "无",
                         productId=product.get("productId"))
        self.transport(transport_name)
        self.runtime.log(
            "form.filled", "商品信息填写完成", self.step,
            productId=product["productId"],
            filled="、".join(filled) or "无",
            skipped="、".join(skipped) or "无")
        # 把填写明细交出去：main.py 要写进 Excel 结果列，
        # 出过问题的字段必须让人在表格里直接看到，而不是只有个固定状态
        self.last_form_result = {"filled": filled, "skipped": skipped}
        return self.last_form_result

    # 底部三个提交按钮的兜底定位：xpath 依赖 btn-box 这个容器类名，换版就废。
    # 按按钮文字匹配不依赖任何类名，与前面几处验证过的思路一致。
    # __TEXT__ 由 publish() 按 action 填：提交并上架 / 提交暂不上架 / 保存草稿。
    SUBMIT_BUTTON_JS = """
const text = __TEXT__;
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cands = [...document.querySelectorAll('button, [role="button"], a')].filter(vis)
  .filter(n => norm(n.textContent) === text);
if (!cands.length) return {state: 'notfound', want: text,
                           // 把底部可见按钮名打出来：文案可能随版本变
                           // （如「保存草稿」变成「存草稿」），照事实改
                           btns: [...document.querySelectorAll('button, [role="button"]')].filter(vis)
                             .map(n => norm(n.textContent)).filter(Boolean).slice(-12)};
const target = cands.reduce((a, b) => (a.contains(b) ? b : a));
target.setAttribute('data-submit-btn', '1');
return {state: 'ok', text: norm(target.textContent)};
"""

    # 提交动作 → 按钮文案 + 结果状态说明。
    # draft 放第一位是因为它最安全：只存本地草稿，不进审核流、不上架。
    SUBMIT_ACTIONS = {
        "draft": ("保存草稿", "草稿"),
        "noList": ("提交暂不上架", "待上架"),
        "list": ("提交并上架", "已上架"),
    }

    def publish(self, product, action="draft"):
        """走底部提交动作。

        action: "draft"  点「保存草稿」    —— 默认，最安全，只存本地草稿
                "noList" 点「提交暂不上架」—— 进待上架/仓库，需人工去后台上架
                "list"   点「提交并上架」  —— 直接上线，风险最高

        为什么默认 draft：上架是业务最后一步，价格/图片一旦上线就可能被
        买家看到，批量跑的时候万一条目有问题就是事故。草稿可以先人工核。
        """
        self.step = "submit"
        label, result = self.SUBMIT_ACTIONS.get(action, self.SUBMIT_ACTIONS["draft"])
        # 定位要按当前 action 查对应的按钮，不能图省事用「提交并上架」的就绪判断：
        # 那个按钮页面上一直存在，ready() 恒为 True，会跳过打标记那步，
        # 随后按标记取元素时扑空（草稿/暂不上架就这么失败的）。
        if action == "list":
            if not self.ready("submit"):
                raise FlowError("PAGE_TIMEOUT", "「提交并上架」按钮未就绪")
        else:
            info = self.run_js(self.SUBMIT_BUTTON_JS.replace("__TEXT__", json.dumps(label)))
            if not (isinstance(info, dict) and info.get("state") == "ok"):
                raise FlowError("PAGE_TIMEOUT", f"「{label}」按钮未就绪: {info}")
        self.runtime.checkpoint(product, "SUBMITTING")
        self.runtime.log("submit.started", f"开始{label}", self.step, productId=product["productId"])
        # No retries after this boundary. A timeout can mean the server accepted it.
        try:
            if action == "list":
                self.click("submit")                 # 原有 xpath 仍可用
            else:
                el = self.ele('css:[data-submit-btn="1"]', timeout=2)
                if not el or el.click() is False:
                    raise FlowError("PAGE_LAYOUT_CHANGED", f"「{label}」按钮点击失败")
            confirm = self.visible("confirmPublish")
            if confirm:
                confirm.click()
            # 保存草稿不一定跳 success 页（可能只弹「已保存」提示），
            # 所以不强制等 succeeded，给页面一点反应时间即可
            if action == "draft":
                time.sleep(2.0)
            else:
                self.wait(self.succeeded, "提交结果待核对", timeout=max(self.timeout, 60))
        except Exception as exc:
            raise FlowError("SUBMIT_UNKNOWN", "已点击提交或提交状态不明确，请核对商家后台") from exc
        self.runtime.checkpoint(product, "SUCCEEDED", url=self.page.url)
        self.runtime.log("submit.succeeded", f"商品已{result}", self.step, productId=product["productId"])

    def succeeded(self):
        path = urlparse(self.page.url).path.lower()
        return bool(re.search(r"(?:^|/)success(?:/|$)", path)) or bool(self.visible("success"))

    def screenshot(self, product_id):
        path = self.runtime.work / f"failure-{product_id}.png"
        self.page.get_screenshot(path=str(path))
        return str(path)

"""京东商家后台「便民预约核销卡」上架页面对象；原生 DrissionPage 输入、选择、上传和点击。

SOP 12 步映射见 methods：login / start_listing / select_category / fill_title /
fill_brand_item / prepare_main_image / upload_main_image / set_main_image_category /
fill_spec_sku / add_detail_images / set_store_group / other_settings_and_save / publish。

选择器集中在 SELECTORS，可由 inputs.selectors 覆盖；真实后台联调前为保守选择器，
待联调后收紧（与现有流程一致）。涉及真实 DOM 的步骤均标注 TODO。
"""
from __future__ import annotations

import base64
import json
import os
import random
import re
import time
from pathlib import Path

from modules.catalog import DEFAULT_CATEGORY_PATH, FlowError

# ---- 用户日志过滤 ----
# 控制台只输出「用户能看懂的里程碑」日志（白名单 INFO）+ 所有 WARNING/ERROR；
# JD_DEBUG=1 恢复 SDK 全量结构化输出。
_JD_DEBUG = os.environ.get("JD_DEBUG") == "1"

_USER_LOG_EVENTS = frozenset({
    "login.waiting", "login.detected", "login.opened",
    "product.started", "product.finished",
    "category.completed",
    "image.fetched", "image.ready", "image.jfs_reused",
    "image.jfs_start", "image.jfs_login", "image.jfs_done", "image.jfs_debug",
    "image.jfs_editor", "image.jfs_replaced", "image.jfs_warn",
    "form.filled",
})

_CLEAN_INSTALLED = False


def install_clean_console():
    """接管 rpa_sdk 控制台输出：只打印白名单事件的「纯中文信息」。。"""
    global _CLEAN_INSTALLED
    if _CLEAN_INSTALLED:
        return
    _CLEAN_INSTALLED = True
    if _JD_DEBUG:
        return
    import sys
    from rpa_sdk import log as _rpa_log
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


HOME_URL = "https://shop.jd.com/jdm/home/"
CATEGORY_URL = "https://wares-jdm.jd.com/ware/categorySelectNew?source=1"

# 已登录态判据：京麦后台右上角的店铺名元素（与 jd_health_create_dpage 同源）。
SHOP_NAME_LOC = "css:.shop-menu-accountV1__right-account-top-name"


SELECTORS = {
    # 登录后首页的「商品发布」入口
    "publishEntry": 'xpath://*[normalize-space(text())="商品发布"]',
    # 类目选择：新版发品页默认落在「智能发品」，需先切「普通发品」才渲染类目组件
    "categoryContent": 'css:.vc-category-select__content',
    "normalTab": 'xpath://*[normalize-space(text())="普通发品"]',
    "categorySearch": 'css:input[placeholder*="输入类目名称"]',
    "searchOptions": 'xpath://*[contains(@class,"dropdown")]//li | //*[@role="option"]',
    "next": 'xpath://button[contains(@class,"jd-button--primary") and (contains(.,"下一步") or contains(.,"确定") or contains(.,"确认"))]',
    "content": 'css:.content-box',
    # 商品编辑页（参考 tests/html 真实 DOM 反推）
    # 标题：input 无 name/动态 id，按 placeholder 定位（与其余 label 结构不同）。
    "title": 'xpath://input[contains(@placeholder,"商品标题")]',
    # 品牌：独立「品牌」字段（不是标题行前缀！）。真实容器 div.shop-brand（title="品牌"
    #   componentcode="WareBrand" placeholder="请搜索或选择" remote），内含 jd-select(is-filterable)
    #   > input 可录入触发远程搜索；选项为 li.jd-select-dropdown__item.shop-brand__option。
    #   注意用「空格分隔的类名」精确匹配 shop-brand，避免误中 shop-title__fill_pre__brand。
    "brand": 'xpath://div[contains(concat(" ",normalize-space(@class)," ")," shop-brand ")]',
    # 货号：div.shop-form-item-tips.shop-itemnum 内，input.jd-input__inner 为录入框。
    "itemNum": 'xpath://div[contains(@class,"shop-itemnum")]//input',
    # 类别：div.shop-dynamic-component 内，shop-dynamic-component-title 含「类别」，
    #   同级 shop-form-item-tips 是 selectSingle(jd-select-v2) 容器。
    "category": ('xpath://div[contains(@class,"shop-dynamic-component-title")'
                 ' and contains(normalize-space(.),"类别")]'
                 '/following-sibling::div[contains(@class,"shop-form-item-tips")]'),
    # 单卡面值：同上结构，title 含「单卡面值」，内部 adv-input > input。
    "faceValue": ('xpath://div[contains(@class,"shop-dynamic-component-title")'
                  ' and contains(normalize-space(.),"单卡面值")]'
                  '/following-sibling::div[contains(@class,"shop-form-item-tips")]//input'),
    # 主图（JFS 链接上传）
    "mainImageJfsInput": 'css:input[placeholder*="请输入图片地址"]',
    # 主图（本地文件上传）：真实 DOM 确认是京东 shop-upload 组件，
    #   .shop-main-img-upload-wrapper > .shop-main-img > .shop-upload
    #     > ul > li.shop-upload__upload__upload-logo   ← 「+ 主图」可点卡片
    # 点它会弹出文件框，用 DrissionPage click.to_upload 拦截并填入本地文件。
    "mainImageUploadCard": 'css:.shop-main-img [class*="upload-logo"]',
    "mainImageFileInput": 'css:.shop-main-img input[type="file"]',
    # 裁剪弹窗的「确定/确认」：只在「可见」时点，隐藏的点了会抛 NoRectError。
    "mainImageConfirm": 'xpath://button[contains(.,"确定") or contains(.,"确认")]',
    "mainImageCategoryBtn": 'xpath://button[contains(.,"主图类目")]',
    "mainImageCategoryOption": 'xpath://li[contains(.,"药品卡固定图片")]',
    # 规格 / SKU
    "spec": 'xpath://label[contains(.,"规格")]/following-sibling::div//input',
    "skuPrice": 'xpath://div[@id="skuTable"]//tbody[contains(@class,"render-content")]//tr[@data-index="0"]//div[contains(@class,"shop-jd-price")]//input',
    "skuStock": 'xpath://div[@id="skuTable"]//tbody[contains(@class,"render-content")]//tr[@data-index="0"]//div[contains(@class,"shop-inventory")]//input',
    "skuCode": 'xpath://div[@id="skuTable"]//tbody[contains(@class,"render-content")]//tr[@data-index="0"]//div[contains(@class,"shop-sku")]//input',
    # 详情页图片
    "detailAddImage": 'xpath://button[contains(.,"添加图片")]',
    # 门店组与核销
    "storeGroup": 'xpath://label[contains(.,"门店组")]/following-sibling::div//input',
    "storeGroupOption": 'xpath://li[contains(.,"启石医院")]',
    "verifyDays": 'xpath://label[contains(.,"核销时间")]/following-sibling::div//input',
    # 其他设置
    "otherSettings": 'xpath://*[contains(.,"其他设置")]',
    "serviceType": 'xpath://label[contains(.,"服务类型")]/following-sibling::div//input',
    "serviceTypeOption": 'xpath://li[contains(.,"不选择门店")]',
    "save": 'xpath://button[contains(.,"保存")]',
    # 提交
    "submit": 'xpath://button[contains(.,"提交并上架")]',
    "submitDraft": 'xpath://button[contains(.,"保存草稿")]',
    "submitNoList": 'xpath://button[normalize-space()="提交暂不上架"]',
    "success": 'xpath://*[self::h1 or self::h2 or self::div][normalize-space(.)="商品提交成功" or normalize-space(.)="商品发布成功" or normalize-space(.)="发布成功"]',
    # 「保存成功」模态框的「我知道了」：publish 直接「提交并上架」一般不弹此框，仅作兜底
    "saveSuccessOk": 'xpath://button[normalize-space(.)="我知道了"]',
}


def xpath_literal(value):
    if "'" not in value:
        return "'" + value + "'"
    return 'concat(' + ',"\'",'.join("'" + part + "'" for part in value.split("'")) + ')'


# 逐级点选类目：读取某一列当前渲染的类目名，用于判断下一级是否加载完成。
COLUMN_SNAPSHOT = """
const column = document.querySelectorAll('.vc-category-select__content > .vc-category-column')[arguments[0] - 1];
if (!column) { return null; }
const names = [...column.querySelectorAll('.vc-category-column__name')].map(n => n.textContent.trim()).filter(Boolean);
return {count: names.length, text: names.join('|')};
"""


def column_xpath(index):
    return ('xpath:(//div[contains(@class,"vc-category-select__content")]'
            f'/div[contains(@class,"vc-category-column")])[{index}]')


def column_item_xpath(index, name):
    literal = xpath_literal(name)
    return (f"{column_xpath(index)}"
            f'//div[contains(@class,"vc-category-column__name") and normalize-space()={literal}]'
            '/ancestor::div[contains(@class,"vc-category-column__item")]')


# 搜索式选类目：在结果里按「归一化后完全相等的完整路径」找选项并打标记。
# 结果行既不是 li 也没有 role=option，改用业务文案（完整类目路径）定位，不猜类名。
CATEGORY_OPTION_JS = """
const want = __LEVELS__;
const norm = s => (s || '').replace(/\\s+/g, '');
const strip = s => (s || '')
  .replace(/\\[[^\\]]*\\]/g, '')
  .replace(/[^0-9a-zA-Z\\u4e00-\\u9fff]/g, '');
const target = want.map(strip).join('');
const vis = () => true;
const cands = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => strip(n.textContent) === target);
if (!cands.length) return {state: 'notfound', want: target,
                           oddChars: [...new Set([...target, ...want.join('')]
                             .filter(c => !/[0-9a-zA-Z\\u4e00-\\u9fff]/.test(c))
                             .map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase()))],
                           near: [...document.querySelectorAll('body *')].filter(vis)
                             .map(n => norm(n.textContent))
                             .filter(t => t.includes(norm(want[want.length - 1])) && t.length <= 80)
                             .slice(0, 10)};
const hit = cands.reduce((a, b) => (a.contains(b) ? b : a));
// 标记最内层命中元素（最深、最贴近文字），避免外层行容器中心是空白导致点不中。
// 之后用 JS 派发点击（by_js=True），事件直接冒泡到行级选中 handler。
hit.setAttribute('data-category-option', '1');
return {state: 'ok', text: norm(hit.textContent).slice(0, 80)};
"""


# 类目页底部「商品类型」单选（实测 DOM）：
#   div.product-type > div.product-type-list > div.jd-radio-group
#     > label.jd-radio（选中项带 is-checked）
#         > span.jd-radio__label > span 文字
# 按组内 .jd-radio__label 精确匹配「到店服务」，再点整 label（点内部文字/圆点常常无效，
# 与 jd_health_create_dpage 勾选同一坑）。区块懒渲染：找不到时由 Python 侧先滚动再重试，
# 这里只负责「找 + 打标记 + 返回诊断」。
GOODS_TYPE_JS = """
const label = __LABEL__;
const norm = s => (s || '').replace(/\\s+/g, '');
const vis = () => true;
// 优先锁定商品类型区块，找不到再退全页（兼容后台类名差异）
const scope = document.querySelector('.product-type-list')
  || [...document.querySelectorAll('*')].find(n =>
       /商品类型/.test(n.textContent || '') && n.querySelectorAll('label,input').length)
  || document;
const textOf = l => norm((l.querySelector('.jd-radio__label') || l).textContent);
const inScope = [
  ...scope.querySelectorAll('label.jd-radio'),
  ...[...scope.querySelectorAll('label')].filter(l => l.querySelector('input[type="radio"]')),
];
let hit = inScope.filter(vis).find(l => textOf(l) === norm(label));
if (!hit) {
  // 兜底：全页任何含 radio 的 label，文字精确匹配
  hit = [...document.querySelectorAll('label')]
    .filter(l => l.querySelector('input[type="radio"]'))
    .filter(vis).find(l => textOf(l) === norm(label));
}
if (!hit) {
  const opts = [...document.querySelectorAll('label.jd-radio')].map(l => norm(l.textContent));
  return {state: 'notfound', hasScope: !!document.querySelector('.product-type-list'),
          options: [...new Set(opts)].slice(0, 12)};
}
hit.setAttribute('data-goods-type', '1');
return {state: 'ok', checked: /is-checked/.test(hit.className || '')};
"""

# 滚动逼出懒渲染区块：京东后台滚动条在内部容器，只滚 window 不动；
# 同 jd_health_create_dpage.SCROLL_JS，先滚内部滚动容器再滚文档，找不到目标就滚一屏。
SCROLL_JS = """
const key = String(__TEXT__).replace(/\\s+/g, '');
const inView = n => { const r = n.getBoundingClientRect();
  return r.top >= -80 && r.bottom <= (window.innerHeight || 0) + 80 && r.width > 0; };
const found = [...document.querySelectorAll('body *')].filter(n => {
  return true; })
  .filter(n => { const t = (n.textContent || '').replace(/\\s+/g, '');
    return t.indexOf(key) === 0 && t.length <= key.length + 30; });
if (found.length) {
  found.sort((a, b) => (a.textContent || '').length - (b.textContent || '').length);
  const el = found[0];
  if (!inView(el)) el.scrollIntoView({block: 'center', inline: 'nearest'});
  const clickable = el.closest('button,a,[role="button"]') || el;
  clickable.setAttribute('data-rpa-doc', '1');
  return {state: 'found', inView: inView(el), tag: clickable.tagName,
          text: (clickable.textContent || '').replace(/\\s+/g, '').slice(0, 30)};
}
const scrollers = [...document.querySelectorAll('*')].filter(n => {
  try { const st = getComputedStyle(n);
    if (!/auto|scroll|overlay/.test((st.overflowY || '') + (st.overflow || ''))) return false;
    return n.scrollHeight > n.clientHeight + 20 && n.clientHeight > 150;
  } catch (e) { return false; }
});
let moved = false;
for (const n of scrollers) { const b = n.scrollTop; n.scrollTop = b + Math.round(n.clientHeight * 0.8);
  if (n.scrollTop !== b) moved = true; }
const y0 = window.scrollY;
window.scrollBy(0, Math.round((window.innerHeight || 800) * 0.8));
if (window.scrollY !== y0) moved = true;
const innerBottom = scrollers.length
  ? scrollers.every(n => n.scrollTop + n.clientHeight >= n.scrollHeight - 4) : true;
const docBottom = (window.innerHeight || 0) + window.scrollY >= document.body.scrollHeight - 4;
return {state: 'scrolled', moved: moved, bottom: innerBottom && docBottom, scrollers: scrollers.length};
"""

# 单步下滚一屏（内部滚动容器 + window），用于「滚 → 找 → 可见？」循环。
# 京东上架页从「商品图片」到「销售属性/规格」有很长一段，规格区懒渲染，
# 不滚到位元素根本不在 DOM 里，直接查元素只会空等/卡住。
SCROLL_STEP_JS = """
const scrollers = [...document.querySelectorAll('*')].filter(n => {
  try { const st = getComputedStyle(n);
    if (!/auto|scroll|overlay/.test((st.overflowY || '') + (st.overflow || ''))) return false;
    return n.scrollHeight > n.clientHeight + 20 && n.clientHeight > 150;
  } catch (e) { return false; }
});
let moved = false;
for (const n of scrollers) { const b = n.scrollTop;
  n.scrollTop = b + Math.round(n.clientHeight * 0.75);
  if (n.scrollTop !== b) moved = true; }
const y0 = window.scrollY;
window.scrollBy(0, Math.round((window.innerHeight || 800) * 0.75));
if (window.scrollY !== y0) moved = true;
const innerBottom = scrollers.length
  ? scrollers.every(n => n.scrollTop + n.clientHeight >= n.scrollHeight - 4) : true;
const docBottom = (window.innerHeight || 0) + window.scrollY >= document.body.scrollHeight - 4;
return {moved: moved, bottom: innerBottom && docBottom};
"""

# 主图上传区：真实 DOM（截图确认）——京东 shop-upload 组件，主图区结构：
#   .shop-main-img-upload-wrapper
#     > .shop-upload-Image.shop-main-img            ← 1:1 主图容器
#       > .shop-upload
#         > .shop-upload__upload > ul > li.shop-upload__upload__upload-logo  ← 「+ 主图」可点卡片
#         > .shop-upload-dragdrop (style="display:none")                     ← 隐藏拖拽层，不可直接派发
# 上传主路径：点击「+ 主图」卡片 → 拦截文件框并填文件（DrissionPage click.to_upload）。
# 拖拽/设文件均为兜底，派发对象必须落在「可见」的真实容器上，否则 Vue 收不到。
IMAGE_DROP_JS = """
const payload = (arguments[0] || {}).items || [];
const root = document.querySelector('.shop-main-img-upload-wrapper')
          || document.querySelector('.shop-main-img')
          || document.querySelector('[class*="shop-upload"]');
if (!root) return {ok: false, reason: 'no-zone'};
const isVis = () => true;
// 真实可拖拽目标：+ 主图 卡片 / ul / shop-upload 容器 / 外层 wrapper（逐个派发，命中谁算谁）
const targets = [
  root.querySelector('[class*="upload-logo"]'),
  root.querySelector('ul'),
  root.querySelector('.shop-upload'),
  root,
].filter(t => t && isVis(t));
if (!targets.length) return {ok: false, reason: 'no-visible-target'};
const dt = new DataTransfer();
let added = 0;
for (const item of payload) {
  const bin = atob(item.data);
  const buf = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
  dt.items.add(new File([buf], item.name, {type: item.type}));
  added++;
}
const opts = {bubbles: true, cancelable: true, dataTransfer: dt};
const hit = [];
for (const t of targets) {
  t.dispatchEvent(new DragEvent('dragenter', opts));
  t.dispatchEvent(new DragEvent('dragover', opts));
  t.dispatchEvent(new DragEvent('drop', opts));
  hit.push((t.className || t.tagName || '').toString().slice(0, 30));
}
return {ok: true, added: added, dtFiles: dt.files.length, targets: hit};
"""

# 定位主图区隐藏 file input 并打标记，供 CDP setFileInputFiles 现场命中。
# Vue 重渲染后 DrissionPage 缓存的 backendNodeId 会失效，故这里现场 querySelector。
IMAGE_INPUT_JS = """
const root = document.querySelector('.shop-main-img')
          || document.querySelector('.shop-main-img-upload-wrapper')
          || document.querySelector('[class*="shop-upload"]');
if (!root) return {state: 'no-zone'};
const inp = root.querySelector('input[type="file"]') || document.querySelector('input[type="file"]');
if (!inp) return {state: 'no-input'};
inp.setAttribute('data-main-image-input', '1');
return {state: 'ok', accept: (inp.getAttribute('accept') || '').slice(0, 30),
        multiple: !!inp.multiple, zoneCls: (root.className || '').toString().slice(0, 40)};
"""

# 直接把 File 塞进主图区原有 input[type=file] 并派发 change。
# 完全不触发 file chooser → 不弹原生「打开」框，且支持窗口最小化运行
# （file chooser 拦截在最小化/后台下会失效弹框，此路绕开它）。
# 借鉴 jd-non-drug-sale 的 HEALTH_UPLOAD_FILES_JS：CDP setFileInputFiles 对 Vue
# 组件静默无效（fileCount 恒 0），须 JS 直接赋值 input.files + dispatch change。
MAIN_IMAGE_FILES_JS = """
return (function(arg){
  const b64 = arg.b64, name = arg.name, type = arg.mime;
  const inputs = [...document.querySelectorAll('input[type="file"]')];
  const input = document.querySelector('.shop-sku-img-uploader input[type="file"]')
             || document.querySelector('.shop-sku-spec-image input[type="file"]')
             || document.querySelector('#skuTable input[type="file"]')
             || inputs.find(i => /image/i.test(i.getAttribute('accept') || ''));
  if(!input) return {ok:false, reason:'no-input',
    inputs: inputs.map(i => ({cls: (i.parentElement && i.parentElement.className || '').toString().slice(0,60),
                              accept: (i.getAttribute('accept') || '').slice(0,60)}))};
  const bin = atob(b64); const len = bin.length;
  const bytes = new Uint8Array(len);
  for(let i=0;i<len;i++) bytes[i]=bin.charCodeAt(i);
  const dt = new DataTransfer();
  dt.items.add(new File([bytes], name, {type:type}));
  input.files = dt.files;
  input.dispatchEvent(new Event('change', {bubbles:true}));
  input.dispatchEvent(new Event('input', {bubbles:true}));
  return {ok:true, count: input.files ? input.files.length : 0,
          recheck: input.files ? input.files.length : -1,
          cls: (input.parentElement && input.parentElement.className || '').toString().slice(0,60)};
})(arguments[0]);
"""

# 上传进度：新页面没有 .shop-main-img，主图区在「1:1主图 / SKU 表规格图」下。
# 占位「+ 主图 / 上传图片」是 <svg>，故 img 数变正或 add-item 消失即视为完成。
IMAGE_PROGRESS_JS = """
const root = document.querySelector('.shop-sku-img-group')
          || document.querySelector('.shop-sku-spec-image')
          || document.querySelector('#skuTable')
          || document.querySelector('.shop-main-img')
          || document.querySelector('.shop-main-img-upload-wrapper');
if (!root) return {zoneFound: false, imgCount: 0};
return {zoneFound: true, imgCount: root.querySelectorAll('img').length,
        itemCount: root.querySelectorAll('[class*="upload-item"]').length,
        addRemoved: !root.querySelector('.add-item'),
        loading: /(上传中|uploading)/i.test(root.textContent || '')};
"""

# ---------------- 「图片空间」弹框（点「+ 主图」后弹出）----------------
# 用户确认的交互：弹框内左侧切「开发」文件夹 → 右上「本地上传」→ 选刚生成的主图
# → 选中它 → 点底部「确定」。弹框类名未知，故一律按「图片空间」文案 + 可见容器识别，
# 再在容器内部按按钮/文字定位，避免匹配到页面上的同名元素。
#
# 弹框识别：可见且含「图片空间」，并带 aria-modal 或 dialog/modal/drawer/image-space 类；
# 兜底：同时含「图片空间 / 本地上传 / 确定」的可见容器（新组件类名不确定时更稳）。
IMAGE_SPACE_DIALOG_JS = """
const vis = () => true;
const cls = n => (n.className || '').toString();
let cands = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test(n.textContent || ''))
  .filter(n => n.getAttribute('aria-modal') === 'true'
              || /dialog|modal|drawer|image-?space/i.test(cls(n)));
if (!cands.length) {
  cands = [...document.querySelectorAll('body *')].filter(vis).filter(n => {
    const t = n.textContent || '';
    return /图片空间/.test(t) && /本地上传/.test(t) && /确定/.test(t);
  });
}
if (!cands.length) return {found: false};
const dlg = cands.reduce((a, b) => (a.contains(b) ? a : b));
return {found: true, cls: cls(dlg).slice(0, 70),
        text: (dlg.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 50)};
"""

# 弹框内按「精确文本」定位并打标记（用于「开发」文件夹 / 「本地上传」按钮）。
# 取最深匹配（文字节点）再向上找可点击的行/卡片；__TEXT__/__ATTR__ 由 Python 注入。
IMAGE_MARK_TEXT_JS = """
const want = __TEXT__;
const attr = __ATTR__;
const vis = () => true;
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cls = n => (n.className || '').toString();
let dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test(n.textContent || ''))
  .filter(n => n.getAttribute('aria-modal') === 'true'
              || /dialog|modal|drawer|image-?space/i.test(cls(n)));
if (!dlgs.length) {
  const alt = [...document.querySelectorAll('body *')].filter(vis).filter(n => {
    const t = n.textContent || '';
    return /图片空间/.test(t) && /本地上传/.test(t) && /确定/.test(t);
  });
  if (!alt.length) return {state: 'no-dialog'};
  dlgs = [alt.reduce((a, b) => (a.contains(b) ? b : a))];
}
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
const hits = [...dlg.querySelectorAll('*')].filter(vis)
  .filter(n => norm(n.textContent) === norm(want));
if (!hits.length) return {state: 'notfound',
                          texts: [...dlg.querySelectorAll('*')].filter(vis)
                            .map(n => norm(n.textContent))
                            .filter(t => t && t.length <= 6).slice(0, 25)};
const deepest = hits.reduce((a, b) => (a.contains(b) ? b : a));
const clickable = deepest.closest('[class*="tree-node__content"], [class*="tree-node"], '
                 + '[role="treeitem"], li, [role="menuitem"], [class*="item"], '
                 + 'button, [class*="btn"]') || deepest.parentElement || deepest;
clickable.setAttribute(attr, '1');
return {state: 'ok', cls: cls(clickable).slice(0, 60),
      text: (clickable.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 30)};
"""

# 进入图片空间「可搜索素材视图」：先清除旧 data-img-tab 标记，再按候选标签
# （「上传图片」/「图片空间」）精确匹配并打标记，供 Python 点击。
# 关键：京东图片空间直接打开时默认不在素材库视图，须先点该标签才能搜索已有图片。
IMAGE_TAB_JS = """
const labels = __LABELS__;
const vis = () => true;
const norm = s => (s || '').replace(/\\s+/g, '').trim();
let dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test(n.textContent || ''))
  .filter(n => n.getAttribute('aria-modal') === 'true'
              || /dialog|modal|drawer|image-?space/i.test(n.className || ''));
if (!dlgs.length) return {state: 'no-dialog'};
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
dlg.querySelectorAll('[data-img-tab]').forEach(n => n.removeAttribute('data-img-tab'));
let hit = null, want = null;
for (const lab of labels) {
  const els = [...dlg.querySelectorAll('*')].filter(vis)
    .filter(n => norm(n.textContent) === norm(lab));
  if (els.length) {
    const deepest = els.reduce((a, b) => (a.contains(b) ? b : a));
    const clickable = deepest.closest(
      '[class*="tree-node__content"],[class*="tree-node"],[role="treeitem"],li,'
      + '[role="menuitem"],[class*="item"],button,[class*="btn"]')
      || deepest.parentElement || deepest;
    clickable.setAttribute('data-img-tab', '1');
    hit = clickable; want = lab; break;
  }
}
if (!hit) return {state: 'notfound', labels: labels};
return {state: 'ok', label: want,
        text: (hit.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 30)};
"""

# 弹框内按「子串」定位文件夹并打标记（与 IMAGE_MARK_TEXT_JS 精确匹配不同，
# 这里的文件夹名可能带数量角标如「主图 (12)」，用 includes 避免失手）。
# __TEXT__/__ATTR__ 由 Python 注入。
IMAGE_FOLDER_JS = """
const want = __TEXT__;
const attr = __ATTR__;
const vis = () => true;
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cls = n => (n.className || '').toString();
let dlgs = [...document.querySelectorAll('body *')].filter(vis)
.filter(n => /图片空间/.test(n.textContent || ''))
.filter(n => n.getAttribute('aria-modal') === 'true'
            || /dialog|modal|drawer|image-?space/i.test(cls(n)));
if (!dlgs.length) {
const alt = [...document.querySelectorAll('body *')].filter(vis).filter(n => {
  const t = n.textContent || '';
  return /图片空间/.test(t) && /本地上传/.test(t) && /确定/.test(t);
});
if (!alt.length) return {state: 'no-dialog'};
dlgs = [alt.reduce((a, b) => (a.contains(b) ? a : b))];
}
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
const hits = [...dlg.querySelectorAll('*')].filter(vis)
.filter(n => norm(n.textContent).includes(norm(want)));
if (!hits.length) return {state: 'notfound'};
const deepest = hits.reduce((a, b) => (a.contains(b) ? b : a));
const clickable = deepest.closest('[class*="tree-node__content"], [class*="tree-node"], '
               + '[role="treeitem"], li, [role="menuitem"], [class*="item"], '
               + 'button, [class*="btn"]') || deepest.parentElement || deepest;
clickable.setAttribute(attr, '1');
return {state: 'ok', cls: cls(clickable).slice(0, 60),
      text: (clickable.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 30)};
"""

# 「本地上传」若是下拉：展开后子项为 上传图片/上传文件/上传文件夹，点它才弹文件框。
IMAGE_UPLOAD_SUB_JS = """
const vis = () => true;
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cls = n => (n.className || '').toString();
let dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test(n.textContent || ''))
  .filter(n => n.getAttribute('aria-modal') === 'true'
              || /dialog|modal|drawer|image-?space/i.test(cls(n)));
if (!dlgs.length) {
  const alt = [...document.querySelectorAll('body *')].filter(vis).filter(n => {
    const t = n.textContent || '';
    return /图片空间/.test(t) && /本地上传/.test(t) && /确定/.test(t);
  });
  if (!alt.length) return {state: 'no-dialog'};
  dlgs = [alt.reduce((a, b) => (a.contains(b) ? b : a))];
}
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
const cands = [...dlg.querySelectorAll('*')].filter(vis)
  .filter(n => /^(上传图片|上传文件|上传文件夹)$/.test(norm(n.textContent)));
if (!cands.length) return {state: 'notfound'};
const t = cands.reduce((a, b) => (a.contains(b) ? b : a));
const clickable = t.closest('button, li, [role="menuitem"], [class*="item"]') || t;
clickable.setAttribute('data-upload-sub', '1');
return {state: 'ok', text: norm(t.textContent)};
"""

# 网格里是否已出现本次上传的文件名（上传是异步的，需轮询）。
IMAGE_GRID_HAS_JS = """
const name = __NAME__;
const vis = () => true;
const cls = n => (n.className || '').toString();
let dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test(n.textContent || ''))
  .filter(n => n.getAttribute('aria-modal') === 'true'
              || /dialog|modal|drawer|image-?space/i.test(cls(n)));
if (!dlgs.length) {
  const alt = [...document.querySelectorAll('body *')].filter(vis).filter(n => {
    const t = n.textContent || '';
    return /图片空间/.test(t) && /本地上传/.test(t) && /确定/.test(t);
  });
  if (!alt.length) return {found: false, dialog: false};
  dlgs = [alt.reduce((a, b) => (a.contains(b) ? b : a))];
}
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
const has = [...dlg.querySelectorAll('*')].some(n => (n.textContent || '').includes(name));
return {found: has, dialog: true, imgs: dlg.querySelectorAll('img').length};
"""

# 按文件名选中本次上传的图；找不到文件名时兜底选网格第一张（默认「最新上传在前」）。
IMAGE_PICK_JS = """
const name = __NAME__;
const vis = () => true;
const cls = n => (n.className || '').toString();
let dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test(n.textContent || ''))
  .filter(n => n.getAttribute('aria-modal') === 'true'
              || /dialog|modal|drawer|image-?space/i.test(cls(n)));
if (!dlgs.length) {
  const alt = [...document.querySelectorAll('body *')].filter(vis).filter(n => {
    const t = n.textContent || '';
    return /图片空间/.test(t) && /本地上传/.test(t) && /确定/.test(t);
  });
  if (!alt.length) return {state: 'no-dialog'};
  dlgs = [alt.reduce((a, b) => (a.contains(b) ? b : a))];
}
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
let card = null, byName = false;
const hits = [...dlg.querySelectorAll('*')].filter(vis)
  .filter(n => (n.textContent || '').includes(name));
if (hits.length) {
  const deepest = hits.reduce((a, b) => (a.contains(b) ? b : a));
  card = deepest.closest('li, [class*="item"], [class*="card"]') || deepest;
  byName = true;
}
if (!card) {
  const img = [...dlg.querySelectorAll('img')].filter(vis)[0];
  if (img) card = img.closest('li, [class*="item"], [class*="card"]') || img;
}
if (!card) return {state: 'no-card'};
card.setAttribute('data-image-pick', '1');
return {state: 'ok', byName: byName, cls: cls(card).slice(0, 50)};
"""

# 弹框内「确定」按钮（可能多个，取最后一个＝底部那个），打标记。
IMAGE_DIALOG_CONFIRM_JS = """
const vis = () => true;
const norm = s => (s || '').replace(/\\s+/g, '').trim();
const cls = n => (n.className || '').toString();
let dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test(n.textContent || ''))
  .filter(n => n.getAttribute('aria-modal') === 'true'
              || /dialog|modal|drawer|image-?space/i.test(cls(n)));
if (!dlgs.length) {
  const alt = [...document.querySelectorAll('body *')].filter(vis).filter(n => {
    const t = n.textContent || '';
    return /图片空间/.test(t) && /本地上传/.test(t) && /确定/.test(t);
  });
  if (!alt.length) return {state: 'no-dialog'};
  dlgs = [alt.reduce((a, b) => (a.contains(b) ? b : a))];
}
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
const btns = [...dlg.querySelectorAll('button')].filter(vis)
  .filter(b => norm(b.textContent) === '确定');
if (!btns.length) return {state: 'notfound',
                          btns: [...dlg.querySelectorAll('button')].filter(vis)
                            .map(b => norm(b.textContent)).filter(Boolean).slice(0, 10)};
btns[btns.length - 1].setAttribute('data-image-confirm', '1');
return {state: 'ok', count: btns.length};
"""

# 弹框顶部搜索框（按文件名过滤网格）。注意排除左侧「请输入文件夹名称」过滤框。
# 定位图片空间弹框内的隐藏 <input type=file>（直接写文件，无需点「本地上传」，
# 因此不会触发系统原生文件框）。标记 data-imgspace-file=1 供 DrissionPage 取元素。
IMAGE_FILE_INPUT_JS = """
const vis = () => true;
const cls = n => (n.className || '').toString();
let dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test(n.textContent || ''))
  .filter(n => n.getAttribute('aria-modal') === 'true'
              || /dialog|modal|drawer|image-?space/i.test(cls(n)));
if (!dlgs.length) return {state: 'no-dialog'};
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
dlg.querySelectorAll('[data-imgspace-file]')
  .forEach(n => n.removeAttribute('data-imgspace-file'));
const inputs = [...dlg.querySelectorAll('input[type="file"]')];
if (!inputs.length) return {state: 'no-file-input', count: 0};
const pick = inputs.find(n => !n.disabled) || inputs[0];
pick.setAttribute('data-imgspace-file', '1');
return {state: 'ok', count: inputs.length, disabled: !!pick.disabled,
        name: pick.getAttribute('name') || cls(pick).slice(0, 40)};
"""

IMAGE_SEARCH_JS = """
const vis = () => true;
const cls = n => (n.className || '').toString();
let dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test(n.textContent || ''))
  .filter(n => n.getAttribute('aria-modal') === 'true'
              || /dialog|modal|drawer|image-?space/i.test(cls(n)));
if (!dlgs.length) {
  const alt = [...document.querySelectorAll('body *')].filter(vis).filter(n => {
    const t = n.textContent || '';
    return /图片空间/.test(t) && /本地上传/.test(t) && /确定/.test(t);
  });
  if (!alt.length) return {state: 'no-dialog'};
  dlgs = [alt.reduce((a, b) => (a.contains(b) ? b : a))];
}
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
const inputs = [...dlg.querySelectorAll('input')].filter(vis).filter(n => {
  const t = (n.getAttribute('type') || 'text').toLowerCase();
  return t === 'text' || t === 'search' || t === '';
});
// 排除：左侧「文件夹名称」过滤框、只读框（日期选择器等）、日期/时间输入框
const cand = inputs.filter(n => {
  const ph = n.getAttribute('placeholder') || '';
  return !/文件夹名称/.test(ph)
      && !n.readOnly
      && !/日期|时间|开始|结束|请选择/.test(ph);
});
if (!cand.length) return {state: 'no-input',
  placeholders: inputs.map(n => n.getAttribute('placeholder') || '').slice(0, 8)};
let pick = cand.find(n => /(搜索|名称|图片)/.test(n.getAttribute('placeholder') || ''));
if (!pick) pick = cand.find(n => /请输入/.test(n.getAttribute('placeholder') || ''));
if (!pick) pick = cand.reduce((a, b) =>
  (a.getBoundingClientRect().top <= b.getBoundingClientRect().top ? a : b));
pick.setAttribute('data-image-search', '1');
return {state: 'ok', placeholder: pick.getAttribute('placeholder') || '', count: cand.length};
"""

# 读取弹框底部「已选 N 个」用于校验是否真的选中（-1 表示没找到该文案）。
IMAGE_SELECTED_JS = """
const vis = () => true;
const cls = n => (n.className || '').toString();
let dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test(n.textContent || ''))
  .filter(n => n.getAttribute('aria-modal') === 'true'
              || /dialog|modal|drawer|image-?space/i.test(cls(n)));
if (!dlgs.length) return {count: -1, dialog: false};
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
const m = (dlg.textContent || '').match(/已选\\s*([0-9]+)\\s*个/);
return {count: m ? parseInt(m[1], 10) : -1, dialog: true};
"""

# 按文件名定位网格卡片并标记其「缩略图 img」（选中通常绑在缩略图上）。
IMAGE_SELECT_JS = """
const name = __NAME__;
const vis = () => true;
const cls = n => (n.className || '').toString();
let dlgs = [...document.querySelectorAll('body *')].filter(vis)
  .filter(n => /图片空间/.test(n.textContent || ''))
  .filter(n => n.getAttribute('aria-modal') === 'true'
              || /dialog|modal|drawer|image-?space/i.test(cls(n)));
if (!dlgs.length) {
  const alt = [...document.querySelectorAll('body *')].filter(vis).filter(n => {
    const t = n.textContent || '';
    return /图片空间/.test(t) && /本地上传/.test(t) && /确定/.test(t);
  });
  if (!alt.length) return {state: 'no-dialog'};
  dlgs = [alt.reduce((a, b) => (a.contains(b) ? b : a))];
}
const dlg = dlgs.reduce((a, b) => (a.contains(b) ? a : b));
dlg.querySelectorAll('[data-image-select],[data-image-card]')
  .forEach(n => { n.removeAttribute('data-image-select'); n.removeAttribute('data-image-card'); });
let card = null, byName = false;
if (name) {
  const norm = s => (s || '').replace(/\\s+/g, '');
  const want = norm(name);
  const all = [...dlg.querySelectorAll('*')].filter(vis);
  // 精确匹配文件名：元素文本（去空白）完全等于 name。
  // 关键：搜索 4.png 时排除「主图4.png」（它不是 4.png），避免选错卡片点到裁剪。
  let exact = all.filter(n => {
    const t = norm(n.textContent);
    // 完全等于文件名；或叶子节点以文件名开头（兼容名字后紧跟 800*800 尺寸文字）。
    // 「主图4.png」不以 4.png 开头，故不会被误命中。
    return t === want || (n.children.length === 0 && t.startsWith(want));
  });
  exact = exact.filter(n => !exact.some(m => m !== n && n.contains(m)));  // 只留最深的
  if (exact.length) {
    const cards = [];
    for (const n of exact) {
      const c = n.closest('li, [class*="item"], [class*="card"], [class*="img"]') || n;
      if (!cards.includes(c)) cards.push(c);
    }
    // 优先完整落在视口内的卡片，避开最左/最右半出屏那张（点它会点空或误触裁剪）
    const fullyVisible = () => true;
    card = cards.find(fullyVisible) || cards[0];
    byName = true;
  }
}
if (!card) {
  const img = [...dlg.querySelectorAll('img')].filter(vis)[0];
  if (img) card = img.closest('li, [class*="item"], [class*="card"]') || img;
}
if (!card) return {state: 'no-card'};
const thumb = card.querySelector('img') || card;
thumb.setAttribute('data-image-select', '1');
card.setAttribute('data-image-card', '1');
// 选择复选框（若存在）：位于卡片角落，点它只做多选、不进裁剪。
// 优先用它，避免点图片/卡片误触底部「裁剪」悬停按钮。
let check = card.querySelector('input[type="checkbox"]');
if (!check) {
  const cands = [...card.querySelectorAll('[class*="checkbox"],[class*="check"]')]
    .filter(n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
  check = cands[0] || null;
}
if (check) check.setAttribute('data-image-check', '1');
return {state: 'ok', byName: byName, tag: thumb.tagName, hasCheck: !!check,
        cls: cls(thumb).slice(0, 50), cardCls: cls(card).slice(0, 50)};
"""

# 下拉选项点击（兼容京东自研下拉：选项行是 li / role=option）：
# 打开下拉后调用，按「整行」归一化文字「精确」或「包含」匹配再点击。
# 关键：品牌选项的文字被拆成两个 span（品牌名 + 公司名），必须用整行 li 的
# textContent 匹配，不能下钻到内层 span（否则只剩公司名，匹配不到品牌名）。
# 找不到时返回页面实际选项，便于核对文案（如品牌选项带 [编号] 公司名后缀）。
SELECT_OPTION_JS = """
const value = __VALUE__;
const contains = __CONTAINS__;
const norm = s => (s || '').replace(/\\s+/g, '');
const vis = () => true;
const want = norm(value);
// 选项行：li / role=option / 各类 dropdown item（取整行，兼容文字被拆成多段）
let rows = [...document.querySelectorAll(
  'li,[role="option"],[class*="dropdown__item"],[class*="dropdown-item"],[class*="select-item"]'
)].filter(vis);
// 去掉被其它选项行包住的嵌套节点，避免重复
rows = rows.filter(n => !rows.some(m => m !== n && m.contains(n)));
let opts = rows.map(n => ({el: n, t: norm(n.textContent)}))
  .filter(o => o.t && o.t.length <= 120);
let hit = opts.find(o => (contains ? o.t.includes(want) : o.t === want));
if (!hit) {
  // 兜底：扫所有 option 类容器
  const any = [...document.querySelectorAll('[class*="option"]')].filter(vis)
    .map(n => ({el: n, t: norm(n.textContent)})).filter(o => o.t && o.t.length <= 120);
  hit = any.find(o => (contains ? o.t.includes(want) : o.t === want));
  if (!hit) return {state: 'notfound', options: [...new Set(any.map(o => o.t))].slice(0, 20)};
}
['mousedown','mouseup','click'].forEach(t =>
  hit.el.dispatchEvent(new MouseEvent(t, {bubbles:true, cancelable:true, view:window})));
return {state: 'ok', text: hit.t.slice(0, 60)};
"""

# 详情页图片在「图片空间-主图」文件夹里的固定命名前缀（非商品 ID）。
# 用户确认：4 张固定叫 0276320f16877e6b[1]-1.png … -4.png，不随商品 ID 变化。
DETAIL_IMAGE_PREFIX = "0276320f16877e6b"

# 提交前装错误监听：MutationObserver 缓存一闪而过的报错 toast/面板。
# DrissionPage 会把非 function 开头的脚本包进箭头函数体，故脚本须自己 return。
ERROR_WATCH_START_JS = """
var step = __STEP__;
var old = window.__rpaErrorWatch;
if (old && old.observer && old.observer.disconnect) {
  try { old.observer.disconnect(); } catch (e) {}
}
var SEL = '.fit-message-error,.ant-message-error,.tips-list--error .warning-box,'
        + '.jd-message-error,.jd-notification-error,[class*="error-tip"],'
        + '[class*="validate-error"],[class*="message-error"],'
        + '[class*="dialog"]:not([style*="display: none"]) [class*="body"]';
var vis = n => { const r = n.getBoundingClientRect();
  return r.width > 0 && r.height > 0 && getComputedStyle(n).visibility !== 'hidden'; };
function watchText(el) {
  return ((el && (el.innerText || el.textContent)) || '').replace(/\\s+/g, ' ').trim();
}
var oldNodes = document.querySelectorAll(SEL);
for (var i = 0; i < oldNodes.length; i++) {
  try { oldNodes[i].setAttribute('data-rpa-error-old', '1'); } catch (e) {}
}
var watch = {step: step, startedAt: Date.now(), errors: [], seen: {}, observer: null, parse: null};
window.__rpaErrorWatch = watch;
function parse(el) {
  if (!el || !el.getAttribute || el.getAttribute('data-rpa-error-old') === '1') return;
  var raw = watchText(el);
  if (!raw || raw.length > 500) return;
  if (!/不能|无法|失败|错误|不允许|违规|请.*修改|请.*重试|必填|缺少/.test(raw)) return;
  var key = step + '|' + raw;
  if (watch.seen[key]) return;
  watch.seen[key] = 1;
  watch.errors.push({step: step, errorMsg: raw, errorPath: '', raw: raw.slice(0, 800)});
}
watch.parse = parse;
try {
  var obs = new MutationObserver(function(muts) {
    muts.forEach(function(m) {
      (m.addedNodes || []).forEach(function(n) {
        if (n.nodeType !== 1) return;
        if (n.matches && n.matches(SEL)) parse(n);
        (n.querySelectorAll ? n.querySelectorAll(SEL) : []).forEach(function(c) { parse(c); });
      });
    });
  });
  obs.observe(document.body, {childList: true, subtree: true});
  watch.observer = obs;
} catch (e) {}
return {state: 'ok'};
"""

ERROR_WATCH_READ_JS = """
var w = window.__rpaErrorWatch;
if (!w) return {state: 'ok', errors: []};
var SEL = '.fit-message-error,.ant-message-error,.tips-list--error .warning-box,'
        + '.jd-message-error,.jd-notification-error,[class*="error-tip"],'
        + '[class*="validate-error"],[class*="message-error"]';
if (w.parse) {
  var nodes = document.querySelectorAll(SEL);
  for (var i = 0; i < nodes.length; i++) w.parse(nodes[i]);
}
var out = (w.errors || []).slice(0, 20);
if (w.observer && w.observer.disconnect) {
  try { w.observer.disconnect(); } catch (e) {}
}
return {state: 'ok', step: w.step, errors: out};
"""

# 「报错反馈」持久面板：.tips-list--error > .warning-box > .warning，
# 每条含 .warning-title（如「1、品牌」）和 .platformError-content（报错信息）。
# 这类面板不会一闪而过，提交后直接读 DOM 即可，不依赖 MutationObserver 的关键词过滤。
PUBLISH_ERROR_PANEL_JS = """
const vis = n => { const r = n.getBoundingClientRect();
  return r.width > 0 && r.height > 0 && getComputedStyle(n).visibility !== 'hidden'; };
const norm = s => ((s || '') + '').replace(/\\s+/g, ' ').trim();
const panels = [...document.querySelectorAll('.tips-list--error, [class*="tips-list--error"]')]
  .filter(vis);
if (!panels.length) return {found: false, errors: []};
const errors = [];
panels.forEach(panel => {
  const rows = [...panel.querySelectorAll('.warning')];
  rows.forEach(row => {
    const field = norm((row.querySelector('.warning-title') || {}).textContent);
    const msgs = [...row.querySelectorAll('.platformError-content, .alert__content, .platform-tips-content')]
      .map(n => norm(n.textContent))
      .filter(t => t && t.length <= 500);
    if (field || msgs.length) {
      errors.push({field: field, message: [...new Set(msgs)].join('；')});
    }
  });
});
return {found: true, count: errors.length, errors: errors.slice(0, 20)};
"""


class JdPage:
    def __init__(self, page, runtime, timeout=40, selectors=None):
        self.page, self.runtime = page, runtime
        install_clean_console()
        self.timeout = timeout
        self.selectors = {**SELECTORS, **(selectors or {})}
        self.last_form_result = {"filled": [], "skipped": []}

    # ----------------------------- 基础工具 ----------------------------- #
    def sleep(self, min_seconds=1, max_seconds=3):
        """底层操作间随机休眠，打散固定节奏降低风控概率（对齐 jd-health-create-dpage）。"""
        time.sleep(random.uniform(min_seconds, max_seconds))

    def _begin_error_watch(self, step):
        """提交前安装错误监听，缓存短暂出现的报错面板内容。"""
        info = self.page.run_js(ERROR_WATCH_START_JS.replace("__STEP__", json.dumps(step)))
        if not (isinstance(info, dict) and info.get("state") == "ok"):
            self.runtime.log("error_watch.start_failed", f"[{step}] 错误监听启动失败: {info}",
                             "flow", level="WARNING")

    def _read_error_watch(self):
        """读取本次操作捕获到的平台错误，返回错误列表。"""
        info = self.page.run_js(ERROR_WATCH_READ_JS)
        if not (isinstance(info, dict) and info.get("state") == "ok"):
            return []
        return info.get("errors") or []

    def _read_publish_error_panel(self):
        """读取「报错反馈」持久面板（品牌/商品属性等字段错误），返回统一格式的错误列表。"""
        info = self.page.run_js(PUBLISH_ERROR_PANEL_JS)
        if not (isinstance(info, dict) and info.get("found")):
            return []
        errors = []
        for item in info.get("errors") or []:
            field = str(item.get("field") or "").strip()
            message = str(item.get("message") or "").strip()
            if not message:
                continue
            errors.append({
                "errorMsg": f"{field}: {message}" if field else message,
                "errorPath": field,
            })
        return errors

    @staticmethod
    def _format_platform_errors(errors):
        parts = []
        for item in errors or []:
            msg = str(item.get("errorMsg") or item.get("raw") or "").strip()
            if not msg:
                continue
            path = str(item.get("errorPath") or "").strip()
            parts.append(f"[{path}] {msg}" if path else msg)
        return "；".join(dict.fromkeys(parts))[:500]

    def find(self, key, timeout=0.1):
        return self.page.ele(self.selectors.get(key, key), timeout=timeout)

    def ele(self, loc, timeout=None):
        return self.page.ele(loc, timeout=timeout)

    def run_js(self, script, *args):
        return self.page.run_js(script, *args)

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
        return (element if element and element.states.is_enabled
                and element.attr("aria-disabled") != "true"
                and "disabled" not in (element.attr("class") or "").lower() else None)

    def snapshot(self, index):
        return self.page.run_js(COLUMN_SNAPSHOT, index)

    def level(self, index, name, next_index=None):
        """逐级点选类目：点击第 index 级名为 name 的项，等待下一级加载。"""
        self.wait(lambda: self.find(column_xpath(index)), f"第 {index} 级类目列未出现")
        before = self.snapshot(next_index) if next_index else None
        element = self.wait(lambda: self.ready(column_item_xpath(index, name)),
                            f"未找到第 {index} 级类目：{name}")
        if element.click(by_js=True) is False:
            raise FlowError("PAGE_LAYOUT_CHANGED", f"类目点击失败：{name}")
        self.sleep(0.8, 1.5)
        if not next_index:
            return

        def loaded():
            current = self.snapshot(next_index)
            return bool(current and current.get("count", 0) > 0 and current != before)

        self.wait(loaded, f"第 {next_index} 级类目未加载")

    def _record(self, kind, name, value=None):
        self.last_form_result.setdefault(kind, []).append(name)
        # 每次「填写成功」打一条 INFO 日志；传了 value 就连值一起打印。
        if kind == "filled":
            if value is None:
                self.runtime.log("form.filled", f"已填写: {name}", "form")
            else:
                self.runtime.log("form.filled", f"已填写: {name} = {value}", "form")

    def _wait_ele(self, key):
        """关键表单字段多为 Vue 懒渲染：进入编辑页后 content 可见，但内部 input
        未必立刻就绪。用整页超时等待元素出现，避免 0.1s 硬超时误判。"""
        try:
            return self.wait(lambda: self.find(key), f"未找到输入框: {key}")
        except FlowError:
            return None

    def _in_view(self, ele):
        """元素是否已进入视口（隐藏/0 尺寸视为不可见）。"""
        try:
            return bool(ele.run_js(
                "const r=this.getBoundingClientRect();"
                "return r.top>=-20 && r.bottom<=(window.innerHeight||0)+20"
                " && r.width>0 && r.height>0;"))
        except Exception:  # noqa: BLE001
            return False

    def _scroll_until_visible(self, *locators, tries=24, pause=0.4):
        """往下滚屏，直到目标元素出现且进入视口，返回元素（失败返回 None）。

        京东上架页很长（商品图片 → 销售属性/规格 → SKU 表）且规格区懒渲染：
        上传图片后页面通常停在顶部，只滚一次或直接查 DOM 都拿不到「请设置规格」，
        表现为「规格没出来、一直卡在那里」。这里用「滚一屏 → 重新查找 → 判可见」循环，
        并兼容滚动条在内部容器（window 不动）的情况。
        """
        for _ in range(tries):
            for locator in locators:
                if not locator:
                    continue
                try:
                    ele = self.page.ele(locator, timeout=0.3)
                except Exception:  # noqa: BLE001
                    ele = None
                if ele is None:
                    continue
                # 最小化下元素 rect 为 0、_in_view 恒 false，故不再判可见：
                # 元素已存在于 DOM 即返回，滚动触发懒渲染交给 SCROLL_STEP_JS 循环。
                return ele
            try:
                state = self.page.run_js(SCROLL_STEP_JS)
            except Exception:  # noqa: BLE001
                state = None
            # 已经滚到底仍找不到 → 再滚也不会出现，提前退出避免空等
            if isinstance(state, dict) and not state.get("moved") and state.get("bottom"):
                break
            time.sleep(pause)
        return None

    def _set_input(self, key, value, critical=False):
        """清空并输入；元素不存在时按需记 skipped 或抛错。"""
        ele = self._wait_ele(key)
        if ele is None:
            locator = self.selectors.get(key, key)
            msg = f"未找到输入框: {key}（定位器: {locator}）"
            if critical:
                raise FlowError("PAGE_ELEMENT_MISSING", msg)
            self._record("skipped", f"{key}(页面无此字段)")
            return False
        try:
            ele.clear()
            self.sleep(0.3, 0.7)
            ele.input(str(value))
            self.sleep(0.4, 1.0)
        except Exception as exc:
            if critical:
                raise FlowError("INPUT_FAILED", f"填写 {key} 失败: {exc}") from exc
            self._record("skipped", f"{key}(填写失败: {exc})")
            return False
        self._record("filled", key, value)
        return True

    def _select(self, container_key, value, critical=False, contains=False, type_first=False):
        """点击下拉容器 → 选中选项。

        京东自研下拉选项可能是 li / role=option / div[class*=option]，且文案常带
        后缀（如品牌「倍特罗[116831] 四川倍特药业股份有限公司」），故：
        - contains=True 时按「包含」匹配（品牌用），否则精确匹配（类别用）；
        - type_first=True 时先在容器内输入框录入关键字过滤（品牌可搜索）；
        - 找不到时把页面实际选项一并抛出，便于核对文案。
        """
        box = self._wait_ele(container_key)
        if box is None:
            if critical:
                raise FlowError("PAGE_ELEMENT_MISSING", f"未找到下拉: {container_key}")
            self._record("skipped", f"{container_key}(页面无此字段)")
            return
        # 元素存在但隐藏时 click 会抛 NoRectError（如被折叠/模板残留），先滚动再点，
        # 仍失败则按「不可点击」优雅跳过或抛 FlowError，避免原始异常中断整条流程。
        try:
            box.click(by_js=True)
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("select.click_error",
                             f"{container_key} 首次点击失败: {exc}", "actions", level="WARNING")
            try:
                box.scroll.to_see()
                box.click(by_js=True)
            except Exception as exc2:  # noqa: BLE001
                if critical:
                    raise FlowError("PAGE_ELEMENT_UNCLICKABLE",
                                    f"下拉不可点击: {container_key} ({exc2})") from exc2
                self._record("skipped", f"{container_key}(不可点击)")
                return
        self.sleep(0.5, 1.2)

        def scan():
            return self.page.run_js(
                SELECT_OPTION_JS
                .replace("__VALUE__", json.dumps(str(value)))
                .replace("__CONTAINS__", "true" if contains else "false"))

        def wait_options(timeout=3.0):
            """remote 搜索（品牌）输入后选项异步返回，轮询等待候选渲染出来。"""
            deadline = time.monotonic() + timeout
            last = None
            while True:
                last = scan()
                if isinstance(last, dict) and last.get("state") == "ok":
                    return last
                if time.monotonic() >= deadline:
                    return last
                time.sleep(0.35)

        if type_first:
            try:
                inp = box.ele('tag:input', timeout=1)
                if inp:
                    inp.clear()
                    self.sleep(0.2, 0.5)
                    inp.input(str(value))
                    self.sleep(0.4, 0.9)
            except Exception:  # noqa: BLE001
                pass

        info = wait_options()
        if not (isinstance(info, dict) and info.get("state") == "ok"):
            # 点外层容器没弹出下拉时（自研 select 触发点在内部），改点内层触发元素重试。
            for sel in ('css:.jd-select', 'css:.adv-select', 'css:.ad-select', 'tag:input'):
                try:
                    trig = box.ele(sel, timeout=0.5)
                    if not trig:
                        continue
                    trig.click()
                    self.sleep(0.3, 0.8)
                    if type_first:
                        try:
                            inner = trig if sel == 'tag:input' else trig.ele('tag:input', timeout=0.5)
                            if inner:
                                inner.clear()
                                self.sleep(0.2, 0.5)
                                inner.input(str(value))
                                self.sleep(0.4, 0.9)
                        except Exception:  # noqa: BLE001
                            pass
                    info = wait_options()
                    if isinstance(info, dict) and info.get("state") == "ok":
                        break
                except Exception:  # noqa: BLE001
                    continue
        if not (isinstance(info, dict) and info.get("state") == "ok"):
            options = info.get("options") if isinstance(info, dict) else info
            if critical:
                raise FlowError("PAGE_ELEMENT_MISSING", f"未找到选项: {value}（页面选项={options}）")
            self._record("skipped", f"{container_key}={value}(页面无此选项: {options})")
            return
        self._record("filled", f"{container_key}={info.get('text') or value}")
        # 选中后主动收起下拉浮层：失焦 + Esc，避免浮层一直悬着遮挡后续操作
        try:
            if type_first:
                inp = box.ele('tag:input', timeout=0.5)
                if inp:
                    inp.run_js("this.blur();")
        except Exception:  # noqa: BLE001
            pass
        try:
            self.page.actions.key_down("Escape").key_up("Escape")
        except Exception:  # noqa: BLE001
            pass

    # ----------------------------- 步骤实现 ----------------------------- #
    def login(self, wait_seconds=600):
        """导航到商家首页，轮询店铺名元素确认已登录（直接复用已有登录态）。

        与 jd_health_create_dpage 同款机制：只判定页面是否出现店铺名元素，
        出现即说明 profile 里已有有效会话，直接返回店铺名供前置检查使用。
        """
        self.page.get(HOME_URL)
        self._enable_auto_alert()
        # 早注入 beforeunload 守卫：在每个新文档（含之后的编辑页）脚本执行前就拦掉
        # beforeunload/unload 注册，避免「提交/返回/切下一条」时弹原生离开确认框。
        self.clear_beforeunload_guard()
        self.dismiss_leave_modal()
        self.runtime.log("login.waiting", "请在浏览器完成店铺登录，登录后流程自动继续", "login")
        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            name = self.shop_name()
            if name:
                self.runtime.log("login.detected", f"登录店铺已确认: {name}", "login")
                return name
            time.sleep(2)
        raise FlowError("LOGIN_TIMEOUT", f"等待店铺登录超时（{wait_seconds}s），请重新运行")

    def shop_name(self):
        """读取已登录店铺名；未登录（无该元素）返回空串。"""
        element = self.page.ele(SHOP_NAME_LOC, timeout=1)
        if not element:
            return ""
        return (element.text or "").strip()

    def _enable_auto_alert(self, tab=None):
        """开启原生弹框自动处理（beforeunload 等），避免导航时被确认框卡住。"""
        try:
            (tab or self.page).set.auto_handle_alert(True, accept=True)
        except Exception:
            pass

    def dismiss_leave_modal(self):
        """尽力点掉可能存在的原生「离开此网站？」确认框（beforeunload 弹的浏览器对话框）。

        正常情况 clear_beforeunload_guard 已在登录时阻止 JD 的 beforeunload 守卫注册，
        这里只是兜底：handle_alert 默认不等待，无弹框时直接返回不报错。
        """
        try:
            self.page.handle_alert(accept=True)
        except Exception:  # noqa: BLE001
            pass

    def clear_beforeunload_guard(self):
        """阻止 JD 表单注册 beforeunload/unload 守卫，避免「返回/切下一条」时弹原生
        「离开此网站？」确认框（浏览器级对话框，JS 点不到，只能靠 CDP）。

        对齐 jd_health_create_dpage.clear_beforeunload_guard：JD 用
        addEventListener('beforeunload'/'unload')（React useBeforeUnload/Prompt）挂守卫，
        window.onbeforeunload=null 清不掉它；这里覆盖 window.addEventListener 让这类
        监听器根本注册不进去，并注入到每个新文档（含 SPA 之后新开的标签页）。
        须在表单注册守卫【之前】调用才有效。
        """
        override = r"""
        (function () {
          var patch = function (target) {
            var _add = target.addEventListener;
            target.addEventListener = function (type, listener, options) {
              if (type === 'beforeunload' || type === 'unload') return;
              return _add.apply(this, arguments);
            };
          };
          patch(window);
          try { patch(document); } catch (e) {}
          try { window.onbeforeunload = null; } catch (e) {}
          try { document.onbeforeunload = null; } catch (e) {}
        })();
        """
        try:
            self.page.run_js(override)
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("navigation", f"清除 beforeunload 守卫失败: {exc}",
                             "login", level="WARNING")
        # 注入到之后加载的每个新文档/新标签页，在京东脚本执行前就拦掉注册。
        try:
            self.page.add_init_js(override)
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("navigation", f"注入 beforeunload 拦截失败: {exc}",
                             "login", level="WARNING")

    def start_listing(self):
        """进入类目选择页：切「普通发品」并等待类目组件渲染。

        新版发品页默认落在「智能发品」，必须先切「普通发品」标签才渲染类目选择
        组件；旧页面没有该标签，找不到就跳过（由后续 wait 给出明确错误）。
        """
        # 上一条商品处理完返回类目页时，可能触发浏览器原生「离开此网站？」弹框，
        # 先兜底点掉（正常情况已被 clear_beforeunload_guard 拦截）。
        self.dismiss_leave_modal()
        self.page.get(CATEGORY_URL)
        tab = self.find("normalTab", timeout=3)
        if tab:
            try:
                if tab.click(by_js=True) is False:
                    self.runtime.log("category.tab_failed", "普通发品标签点击失败",
                                     "category", level="WARNING")
            except Exception as exc:
                self.runtime.log("category.tab_failed", f"普通发品标签点击异常: {exc}",
                                 "category", level="WARNING")
        self.wait(lambda: self.visible("categoryContent"), "类目选择页未加载")

    def select_category(self, path):
        """按固定类目路径选择：医药 > 药品卡药品 > 便民预约核销卡 > 其他便民预约核销卡。

        优先搜索式选中（搜索末级类目名，按归一化完整路径精确匹配候选行）；
        搜索失败回退逐级点选。最后点「下一步」进入商品编辑页。
        """
        if len(path) < 4:
            raise FlowError("CATEGORY_INVALID", f"类目路径至少四级: {path}")
        levels = list(path)
        if not self.search_category(levels):
            for index, name in enumerate(levels, 1):
                self.level(index, name, index + 1 if index < len(levels) else None)
        # 类目页底部「商品类型」需选「到店服务」，否则后续表单按寄品处理。
        self.select_goods_type("到店服务")
        # 选完商品类型后：若仍在类目页则点「下一步」进入编辑页；
        # 搜索式直达可能已跳到编辑页（无「下一步」），此时 content 已可见，直接继续。
        # 关键：点完「下一步」后用表单页的标题输入框作为「是否真正进入编辑页」的判据
        # （content 容器在类目页也可能存在，光等它会出现假导航）。
        nxt = self.find("next")
        if nxt is not None:
            nxt.click(by_js=True)
            try:
                self.wait(lambda: self.find("title") is not None,
                          "确认类目后未进入商品编辑页")
            except FlowError:
                if not self.visible("content"):
                    raise FlowError("PAGE_ELEMENT_MISSING", "既无「下一步」也未进入商品编辑页")
        elif not self.visible("content"):
            raise FlowError("PAGE_ELEMENT_MISSING", "既无「下一步」也未进入商品编辑页")
        self.runtime.log("category.completed",
                         f"已选择类目：{' > '.join(levels)}", "category")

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
            if option is None:
                raise FlowError("PAGE_LAYOUT_CHANGED", "搜索类目结果点击元素缺失")
            # 用 JS 派发点击，确保行级选中 handler 触发（之前坐标点在外层容器空白区，
            # 点了等于没选，故类目页底部「商品类型」区块一直不渲染）。
            try:
                option.click(by_js=True)
            except Exception:  # noqa: BLE001
                if option.click(by_js=True) is False:
                    raise FlowError("PAGE_LAYOUT_CHANGED", "搜索类目点击失败")
            # 验证：类目真正选中后底部「商品类型」区块才会渲染；没出现=点击没生效→回退逐级点选
            try:
                self.wait(lambda: self.page.run_js(
                    "return !!document.querySelector('.product-type-list')"),
                    "搜索选类目后未渲染商品类型区块", timeout=8)
            except FlowError:
                raise FlowError("PAGE_LAYOUT_CHANGED",
                                "搜索结果点击后类目未选中（商品类型未出现）")
            self.runtime.log("category.searched", "通过搜索选中类目", "category",
                             category=" > ".join(levels), matched=info.get("text"))
            return True
        except Exception as exc:  # noqa: BLE001
            # 搜索只是加速手段，任何失败都退回逐级点选（run_js 抛的是非 FlowError）。
            self.runtime.log("category.search_fallback", f"搜索式选类目失败，回退逐级点选：{exc}",
                             "category", level="WARNING")
            self.page.get(CATEGORY_URL)          # 重载页面，清掉搜索框残留状态
            self.wait(lambda: self.visible("categoryContent"), "类目选择页未加载")
            return False

    def select_goods_type(self, label="到店服务"):
        """类目页底部的「商品类型」需选「到店服务」，否则后续表单会按寄品处理。

        该区块懒渲染、常在长页底部：先「滚动逼出 + 等到 .product-type-list 区块出现」，
        再「等到 .jd-radio 选项填充」后定位点击。原先只在选项缺失时短轮询即放弃，
        偶发卡在「区块/选项还没异步到位」这一步，故改成带较长预算的两段式等待。
        """
        budget = max(30, int(self.timeout) if self.timeout else 30)
        deadline = time.monotonic() + budget
        info = None
        phase = "block"          # 先等区块容器，再等选项填充
        while time.monotonic() < deadline:
            info = self.page.run_js(GOODS_TYPE_JS.replace("__LABEL__", json.dumps(label)))
            if isinstance(info, dict) and info.get("state") == "ok":
                break
            if isinstance(info, dict) and info.get("hasScope"):
                phase = "options"
            # 滚动逼出懒渲染区块（商品类型在类目页/编辑页底部，可能尚未渲染）
            self.page.run_js(SCROLL_JS.replace("__TEXT__", json.dumps("商品类型")))
            time.sleep(1.0)
        if not (isinstance(info, dict) and info.get("state") == "ok"):
            self.runtime.log("category.goods_type_dump",
                             f"商品类型定位失败（停在 {phase}）：页面选项={info.get('options')} "
                             f"hasScope={info.get('hasScope')}", "category", level="WARNING")
            raise FlowError("PAGE_ELEMENT_MISSING",
                            f"未找到商品类型选项：{label}（页面选项={info.get('options')}）")
        if info.get("checked"):
            self.runtime.log("category.goods_type", f"商品类型已是：{label}", "category")
            return
        option = self.ele('css:[data-goods-type="1"]', timeout=2)
        if not option or option.click(by_js=True) is False:
            # 兜底：直接点文字节点 / 内部 radio
            node = self.ele(f'xpath://*[normalize-space(text())={xpath_literal(label)}]', timeout=1)
            if node is None or node.click(by_js=True) is False:
                raise FlowError("PAGE_LAYOUT_CHANGED", f"商品类型点击失败：{label}")
        time.sleep(0.3)
        checked = self.page.run_js("""
const el = document.querySelector('[data-goods-type="1"]');
return !!(el && /is-checked/.test(el.className || ''));
""")
        if not checked:
            raise FlowError("PAGE_LAYOUT_CHANGED", f"商品类型未选中：{label}")
        self.runtime.log("category.goods_type", f"商品类型已选择：{label}", "category")

    def fill_title(self, product):
        self._set_input("title", product["title"], critical=True)

    def fill_brand_item(self, product):
        # 品牌：自研下拉，选项形如「倍特罗[116831] 四川倍特药业股份有限公司」，
        # 数据表里只有「倍特罗」——先输入过滤，再按「包含」选中最近项；失败记 skipped。
        self._select("brand", product["brand"], contains=True, critical=True,type_first=True)
        # 货号 = 商品 ID
        self._set_input("itemNum", product["productId"], critical=True)
        # 类别 = 电子卡
        self._select("category", "电子卡", critical=True)
        # 单卡面值 = 成本价
        self._set_input("faceValue", product["costPrice"])

    def prepare_main_image(self, product, image_tool, work_dir):
        """步骤4-6：取得主图来源。返回 ('link', url) 或 ('file', 本地png路径)。

        优先 Excel JFS/imageUrl（直接填链接）；否则本地套模板生成 PNG 后本地上传。
        """
        if product.get("jfs") or product.get("imageUrl"):
            link = image_tool.prepare(product, work_dir)
            self.runtime.log("image.ready", f"主图链接已就绪: {link}", "images",
                             productId=product["productId"], jfs=link)
            return ("link", link)
        local = image_tool.compose_local(product, work_dir)
        self.runtime.log("image.ready", f"本地主图已生成: {local}", "images",
                         productId=product["productId"], path=local)
        return ("file", local)

    def upload_main_image(self, source):
        """步骤7：上传主图。source 为 ('link', url) 或 ('file', 本地png路径)。"""
        kind, value = source
        if kind == "link":
            self._upload_main_image_by_link(value)
        else:
            self._upload_main_image_by_file(value)

    def _upload_main_image_by_link(self, jfs):
        if not jfs:
            raise FlowError("IMAGE_MISSING", "缺少主图链接，无法上传")
        self._set_input("mainImageJfsInput", jfs, critical=True)
        self._safe_click(self.find("mainImageConfirm"), "mainImageConfirm")
        self._record("filled", "mainImage(jfs)")

    def _main_image_card(self):
        """主图上传入口。新版京东后台无 .shop-main-img，入口在销售属性「1:1主图」
        下的 .shop-sku-img-uploader.add-item，或 SKU 表规格图列的上传图片卡片。"""
        for sel in (".shop-sku-img-uploader.add-item",
                    "#skuTable .shop-img-upload__upload-logo",
                    ".shop-img-upload__upload-logo",
                    ".shop-main-img [class*='upload-logo']"):
            ele = self.page.ele(f"css:{sel}", timeout=0.5)
            if not ele:  # DrissionPage 找不到时返回 NoneElement（布尔值为 False）
                continue
            try:
                if ele.states.is_displayed:
                    return ele
            except Exception:  # noqa: BLE001
                continue
        return None

    def _safe_click(self, ele, tag="", by_js=True):
        """点击元素。by_js=True 时用 JS 直接触发 DOM click，不依赖窗口可见（支持最小化运行）。"""
        if not ele:
            return False
        try:
            if by_js:
                ele.click(by_js=True)
            else:
                # CDP 真实点击：既能触发文件框(file chooser)拦截，又不依赖窗口可见（支持最小化）
                ele.click(by_js=False)
            return True
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("click.skipped", f"{tag} 点击跳过: {exc}", "actions", level="WARNING")
            return False

    def _goto_product_images(self, tries=20):
        """点顶部锚点导航「商品图片」，直接滚到主图模式/主图区（比盲滚可靠）。"""
        info = None
        for _ in range(tries):
            info = self.page.run_js("""
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const navs = [...document.querySelectorAll('.head-navigation .nav')].filter(vis);
const hit = navs.find(n => (n.textContent || '').replace(/\\s+/g, '').includes('商品图片'));
if (!hit) return {state: 'notfound', navs: navs.map(n => (n.textContent || '').trim())};
hit.setAttribute('data-nav-images', '1');
return {state: 'ok', active: /active/.test(hit.className || '')};
""")
            if isinstance(info, dict) and info.get("state") == "ok":
                nav = self.page.ele('css:[data-nav-images="1"]', timeout=2)
                if nav and self._safe_click(nav, "navProductImages"):
                    time.sleep(1.0)
                    return info
            step = self.page.run_js(SCROLL_STEP_JS) or {}
            time.sleep(0.3)
            if step.get("bottom") and not step.get("moved"):
                break
        self.runtime.log("image.nav", f"导航栏未找到「商品图片」: {info}", "images",
                         level="WARNING")
        return info

    def _switch_single_main_image_mode(self):
        """滚到商品图片区后，若选中的是「多套主图模式」，切到「一套主图模式」。"""
        info = self.page.run_js("""
const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const tabs = [...document.querySelectorAll('.shop-image-mode-switch [role="tab"]')].filter(vis);
const single = tabs.find(t => (t.textContent || '').replace(/\\s+/g, '').includes('一套主图模式'));
if (!single) return {state: 'notfound', tabs: tabs.map(t => (t.textContent || '').trim())};
if (single.getAttribute('aria-selected') === 'true' || /is-active/.test(single.className || ''))
  return {state: 'already'};
single.setAttribute('data-main-mode-tab', '1');
return {state: 'ok'};
""")
        if isinstance(info, dict) and info.get("state") == "ok":
            tab = self.page.ele('css:[data-main-mode-tab="1"]', timeout=2)
            if tab and self._safe_click(tab, "mainModeSingle"):
                time.sleep(1.0)
        return info

    def _scroll_until_main_image_card(self, tries=20):
        """逐步下滚，直到「主图」上传卡片真实出现且可见；滚到底没有则返回 None。"""
        for _ in range(tries):
            card = self._main_image_card()
            if card:
                try:
                    if card.states.is_displayed:
                        return card
                except Exception:  # noqa: BLE001
                    pass
            info = self.page.run_js(SCROLL_STEP_JS) or {}
            time.sleep(0.4)
            if info.get("bottom") and not info.get("moved"):
                break
        return None

    def _upload_main_image_by_file(self, path):
        """本地文件上传主图（替代羚珑 JFS 链接）。

        根治原生「打开」框：该内核下 file chooser 拦截（set_file_chooser /
        setInterceptFileChooserDialog）仅窗口可见时生效，最小化/后台运行即失效弹框。
        故主路径改用**完全不触发 file chooser** 的两条路（参考 jd-non-drug-sale）：
          1) JS 把 File 塞进主图区原有 input.files 并派发 change（首选）
          2) 拖拽模拟（drop 事件）兜底
        均不弹系统框、支持窗口最小化运行；二者皆败才回退图片空间（可见时才稳）。
        """
        p = Path(path)
        if not p.is_file():
            raise FlowError("IMAGE_MISSING", f"主图文件不存在: {p}")

        # 1) 点顶部导航「商品图片」，滚到主图模式/主图区
        self._goto_product_images()

        # 2) 若当前是「多套主图模式」，切到「一套主图模式」——切完上传控件才渲染
        mode = self._switch_single_main_image_mode()
        self.runtime.log("image.mode", f"主图模式: {mode}", "images")

        # 3) 切模式后 DOM 重渲染，重新定位「主图」上传卡片
        card = self._scroll_until_main_image_card()
        self.runtime.log("image.zone",
                         "主图上传卡片已定位" if card else "切模式后仍未找到上传卡片",
                         "images", level="INFO" if card else "WARNING")

        # 4) 首选：JS 直写主图区 input（不触发 file chooser，不弹框，支持最小化）
        ok = self._set_main_image_files_js(str(p)) and self._wait_upload_done()

        # 3) 兜底：拖拽模拟（drop 事件，不触发 file chooser，不弹框）
        if not ok:
            self.runtime.log("image.fallback", "JS 直写未确认，尝试拖拽模拟",
                             "images", level="WARNING")
            dropped = self._drop_main_image(str(p))
            if isinstance(dropped, dict) and dropped.get("ok"):
                ok = self._wait_upload_done()

        # 4) 最后兜底：图片空间弹框（会弹原生框，仅当 2/3 都失败、且窗口可见时才稳）
        if not ok:
            self.runtime.log("image.space_fallback",
                             "直写/拖拽均失败，回退图片空间弹框", "images", level="WARNING")
            card = self._main_image_card()
            if card is not None:
                self._safe_click(card, "mainImageCard")
                time.sleep(1.2)
                try:
                    self._upload_main_image_via_image_space(p)
                except Exception as exc:  # noqa: BLE001
                    self.runtime.log("image.dialog_flow_failed",
                                     f"图片空间上传异常: {exc}", "images", level="WARNING")
            ok = self._wait_upload_done()

        if not ok:
            raise FlowError("IMAGE_UPLOAD_FAILED",
                            "主图上传失败：JS 直写、拖拽、图片空间均未生效")

        # 5) 第二轮：主图2/3/4（暂沿用图片空间弹框，多图直写待后续验证）
        # 5) 第二轮：主图2/3/4（暂沿用图片空间弹框，多图直写待后续验证）
        self.runtime.log("image.round2_wait", "主图1已上传，休眠 3 秒准备第二轮", "images",level="WARNING")
        time.sleep(3)
        self.runtime.log("image.round2_start", "开始第二轮：添加主图2/3", "images",
                         names=["0276320320f043fa[1].png", "0276320320f1516e[1].png"],level="WARNING")
        try:
            self._add_images_via_image_space(["0276320320f1516e[1].png","0276320320f1516e[1].png", "0276320320f043fa[1].png"])
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("image.add_error", f"第二轮多选失败: {exc}", "images",
                             level="WARNING")
        self.runtime.log("image.round2_end", "第二轮结束", "images",level="WARNING")

        self._record("filled", f"mainImage(file:{p.name})")

    # ------------------------ 图片空间弹框上传 ------------------------ #
    def _image_space_dialog(self):
        info = self.page.run_js(IMAGE_SPACE_DIALOG_JS)
        return info if isinstance(info, dict) and info.get("found") else None

    def _wait_image_space(self, timeout=12):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            dlg = self._image_space_dialog()
            if dlg:
                return dlg
            time.sleep(0.5)
        return None

    def _mark_dialog_text(self, text, attr):
        """在图片空间弹框内按精确文本标记元素，返回 DrissionPage 元素（找不到返回 None）。"""
        info = self.page.run_js(
            IMAGE_MARK_TEXT_JS
            .replace("__TEXT__", json.dumps(text))
            .replace("__ATTR__", json.dumps(attr)))
        if isinstance(info, dict) and info.get("state") == "ok":
            return self.page.ele(f'css:[{attr}="1"]', timeout=1)
        self.runtime.log("image.mark_text", f"弹框内未找到「{text}」: {info}",
                         "images", level="WARNING")
        return None

    def _mark_dialog_folder(self, text, attr):
        """弹框内按子串定位文件夹（带数量角标也能命中），返回元素或 None。"""
        info = self.page.run_js(
            IMAGE_FOLDER_JS
            .replace("__TEXT__", json.dumps(text))
            .replace("__ATTR__", json.dumps(attr)))
        if isinstance(info, dict) and info.get("state") == "ok":
            return self.page.ele(f'css:[{attr}="1"]', timeout=1)
        self.runtime.log("image.mark_folder", f"弹框内未找到文件夹「{text}」: {info}",
                         "images", level="WARNING")
        return None

    def _click_upload_submenu(self):
        """「本地上传」是下拉时，点子项「上传图片/上传文件」打开文件框。"""
        info = self.page.run_js(IMAGE_UPLOAD_SUB_JS)
        if isinstance(info, dict) and info.get("state") == "ok":
            el = self.page.ele('css:[data-upload-sub="1"]', timeout=1)
            if el is not None:
                self._safe_click(el, "upload-submenu", by_js=False)
                return True
        return False

    def _upload_pending(self):
        """DrissionPage 预置但尚未被文件框消费的文件列表是否仍待处理。"""
        try:
            return bool(self.page._upload_list)
        except Exception:  # noqa: BLE001
            return False

    def _upload_via_file_input(self, abs_path):
        """首选：直接把文件写进弹框内的隐藏 <input type=file>。

        走 DOM.setFileInputFiles（ele.input 内部），不会触发系统文件框，
        因此彻底杜绝弹原生「打开」窗口卡死流程的情况。
        """
        info = self.page.run_js(IMAGE_FILE_INPUT_JS)
        if not (isinstance(info, dict) and info.get("state") == "ok"):
            self.runtime.log("image.file_input", f"弹框内未找到 file input: {info}", "images",
                             level="WARNING")
            return False
        ele = self.page.ele('css:[data-imgspace-file="1"]', timeout=2)
        if ele is None:
            self.runtime.log("image.file_input", "file input 标记元素缺失", "images", level="WARNING")
            return False
        try:
            ele.input(abs_path)
            self.runtime.log("image.file_input", "已直接写入文件到 file input（不弹系统框）",
                             "images", name=info.get("name"))
            return True
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("image.file_input", f"写入 file input 失败: {exc}", "images",
                             level="WARNING")
            return False

    # def _upload_via_chooser(self, abs_path):
    #     """兜底：点击「本地上传」并拦截文件框注入（set.upload_files）。
    #
    #     注意 set.upload_files 仅在 _upload_list 为空时才开启拦截；先清空 +
    #     显式开启拦截，避免残留导致跳过开启、弹出系统原生文件框。
    #     """
    #     btn = self._mark_dialog_text("本地上传", "data-local-upload")
    #     if btn is None:
    #         return False
    #     try:
    #         try:
    #             self.page._upload_list = None
    #         except Exception:  # noqa: BLE001
    #             pass
    #         self.page.run_cdp('Page.setInterceptFileChooserDialog', enabled=True)
    #         self.page.set.upload_files(abs_path)
    #         self._safe_click(btn, "local-upload", by_js=False)
    #         time.sleep(1.0)
    #         if self._click_upload_submenu():
    #             time.sleep(1.0)
    #         injected = not self._upload_pending()
    #         self.runtime.log("image.chooser",
    #                          f"已走文件框拦截（{'已注入' if injected else '未确认注入'}）", "images")
    #         return injected
    #     except Exception as exc:  # noqa: BLE001
    #         self.runtime.log("image.chooser", f"文件框拦截异常: {exc}", "images", level="WARNING")
    #         return False
    #     finally:
    #         try:
    #             self.page._upload_list = None
    #         except Exception:  # noqa: BLE001
    #             pass
    #         try:
    #             self.page.run_cdp('Page.setInterceptFileChooserDialog', enabled=False)
    #         except Exception:  # noqa: BLE001
    #             pass

    def _upload_via_chooser(self, abs_path):
        btn = self._mark_dialog_text("本地上传", "data-local-upload")
        if btn is None:
            return False
        try:
            # 第一步：展开下拉菜单
            self._safe_click(btn, "local-upload")
            time.sleep(0.8)
            sub = None
            if self._click_upload_submenu():
                sub = self.page.ele('css:[data-upload-sub="1"]', timeout=1.5)
            target = sub if sub is not None else btn

            # ========== 替换原来的 target.click.to_upload ==========
            # 手动开启CDP文件选择拦截，先订阅事件，超时拉长到2秒
            with self.page.set_file_chooser(abs_path, timeout=2.0):
                target.click()  # 点击，交给CDP拦截
            # =====================================================

            time.sleep(1.0)
            injected = not self._upload_pending()
            self.runtime.log("image.chooser",
                             f"set_file_chooser（{'已注入' if injected else '未确认注入'}）", "images")
            return injected
        except Exception as exc:
            self.runtime.log("image.chooser", f"set_file_chooser 异常: {exc}", "images", level="WARNING")
            return False

    def _upload_main_image_via_image_space(self, p):
        """在「图片空间」弹框内：切「开发」→ 本地上传 → 按文件名选中 → 确定。

        返回 True 表示走完弹框流程（是否真正回填由 _wait_upload_done 再确认）。
        """
        name = p.name
        dlg = self._wait_image_space()
        if not dlg:
            self.runtime.log("image.dialog", "点击卡片后未出现「图片空间」弹框", "images",
                             level="WARNING")
            return False
        self.runtime.log("image.dialog", "「图片空间」弹框已打开", "images", cls=dlg.get("cls"))

        # 1) 左侧切到「开发」文件夹（上传/展示都走该目录）
        folder = self._mark_dialog_text("开发", "data-folder-dev")
        if folder is not None:
            self._safe_click(folder, "folder-dev")
            time.sleep(0.9)
        else:
            self.runtime.log("image.folder_missing", "弹框内未找到「开发」文件夹，继续",
                             "images", level="WARNING")

        # 2)【幂等去重】图片空间不自动去重，重跑会用同一商品ID把本地主图再上传一遍，
        #    导致「开发」文件夹堆出多张同名图、后续搜索还会命中多张选错。因此先搜该
        #    商品ID：若已在图片空间存在（上一次/本轮已上传过），直接复用、跳过上传。
        self._search_in_dialog(p.stem)
        deadline = time.monotonic() + 8
        exists = False
        while time.monotonic() < deadline:
            info = self.page.run_js(IMAGE_GRID_HAS_JS.replace("__NAME__", json.dumps(p.stem)))
            if isinstance(info, dict) and info.get("found"):
                exists = True
                break
            time.sleep(0.6)
        if exists:
            self.runtime.log("image.already_exists",
                             f"图片空间已存在 {name}，跳过上传直接复用（去重）", "images")
            injected = False
        else:
            # 2b) 注入文件：优先直接写弹框内隐藏 <input type=file>（DOM.setFileInputFiles，
            #     不经过系统文件框，故绝不弹原生「打开」窗口）；失败再回退「点本地上传+拦截」。
            abs_path = str(p.absolute())
            injected = self._upload_via_file_input(abs_path)
            if not injected:
                self.runtime.log("image.upload_fallback",
                                 "直接写 file input 失败，回退点击本地上传", "images", level="WARNING")
                injected = self._upload_via_chooser(abs_path)

            # 3) 等网格里出现该文件（上传异步，轮询确认落库）
            deadline = time.monotonic() + 30
            appeared = False
            while time.monotonic() < deadline:
                info = self.page.run_js(IMAGE_GRID_HAS_JS.replace("__NAME__", json.dumps(name)))
                if isinstance(info, dict) and info.get("found"):
                    appeared = True
                    break
                time.sleep(0.8)
            self.runtime.log("image.upload_done" if appeared else "image.grid_timeout",
                             f"网格{'已出现' if appeared else '未出现'} {name}（injected={injected}）",
                             "images", level="INFO" if appeared else "WARNING")

        # 4) 在弹框顶部搜索框输入文件名主干（如 876104），把网格缩小到该图
        self._search_in_dialog(p.stem)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            info = self.page.run_js(IMAGE_GRID_HAS_JS.replace("__NAME__", json.dumps(name)))
            if isinstance(info, dict) and info.get("found"):
                break
            time.sleep(0.5)

        # 5) 点缩略图选中，并读「已选N个」校验；没选中绝不点确定
        if not self._select_uploaded_image(name):
            raise FlowError("IMAGE_UPLOAD_FAILED",
                            "图片空间内未能选中刚上传的主图（已选数为 0）")

        # 6) 点弹框底部「确定」
        conf = self.page.run_js(IMAGE_DIALOG_CONFIRM_JS)
        if isinstance(conf, dict) and conf.get("state") == "ok":
            btn2 = self.page.ele('css:[data-image-confirm="1"]', timeout=1)
            self._safe_click(btn2, "image-dialog-confirm")
            self.runtime.log("image.dialog_confirm", "已点弹框「确定」", "images")
            time.sleep(1.2)
        else:
            self.runtime.log("image.dialog_confirm", f"弹框「确定」未找到: {conf}",
                             "images", level="WARNING")
        return True

    def _search_in_dialog(self, keyword):
        """在图片空间弹框顶部搜索框输入文件名主干，触发过滤。"""
        info = self.page.run_js(IMAGE_SEARCH_JS)
        if not (isinstance(info, dict) and info.get("state") == "ok"):
            self.runtime.log("image.search", f"未找到搜索框: {info}", "images", level="WARNING")
            return False
        ele = self.page.ele('css:[data-image-search="1"]', timeout=2)
        if ele is None:
            self.runtime.log("image.search", "搜索框标记元素缺失", "images", level="WARNING")
            return False
        try:
            ele.clear()
        except Exception:  # noqa: BLE001
            pass
        try:
            ele.input(keyword)
            time.sleep(0.3)
            try:
                from DrissionPage.common import Keys
                ele.input(Keys.ENTER)
            except Exception:  # noqa: BLE001
                pass
            self.runtime.log("image.search", f"搜索框已输入「{keyword}」", "images",
                             placeholder=info.get("placeholder"))
            return True
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("image.search", f"搜索框输入失败: {exc}", "images", level="WARNING")
            return False

    def _clear_image_search(self):
        """清空图片空间顶部搜索框，使当前文件夹下的全部图片重新可见。

        关键：第一轮用搜索框过滤过上传图的主干，该值会残留在搜索框里，导致第二轮
        切到「主图」文件夹后这些图被过滤成隐藏零尺寸卡片（点不到、选中数为 0）。
        Vue v-model 依赖 input 事件，故除 DrissionPage clear 外，再用 JS 主动派发事件。
        """
        info = self.page.run_js(IMAGE_SEARCH_JS)
        if not (isinstance(info, dict) and info.get("state") == "ok"):
            self.runtime.log("image.search", f"清空：未找到搜索框: {info}", "images", level="WARNING")
            return False
        ele = self.page.ele('css:[data-image-search="1"]', timeout=2)
        if ele is None:
            self.runtime.log("image.search", "清空：搜索框标记元素缺失", "images", level="WARNING")
            return False
        try:
            ele.clear()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.page.run_js(
                "const el=document.querySelector('[data-image-search=\"1\"]');"
                "if(el){const s=Object.getOwnPropertyDescriptor("
                "window.HTMLInputElement.prototype,'value').set;"
                "s.call(el,'');el.dispatchEvent(new Event('input',{bubbles:true}));"
                "el.dispatchEvent(new Event('change',{bubbles:true}));}")
        except Exception:  # noqa: BLE001
            pass
        try:
            from DrissionPage.common import Keys
            ele.input(Keys.ENTER)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.6)
        self.runtime.log("image.search_cleared", "图片空间搜索框已清空（显示当前文件夹全部图片）", "images")
        return True

    def _selected_count(self):
        """弹框底部「已选 N 个」中的 N；-1 表示没读到该文案。"""
        info = self.page.run_js(IMAGE_SELECTED_JS)
        return info.get("count", -1) if isinstance(info, dict) else -1

    def _click_grid_image(self, name):
        """选中网格中的一张图（不进裁剪）。用 JS 点击，不依赖窗口可见，支持最小化。"""
        try:
            ele = self.page.ele('css:[data-image-select="1"]', timeout=2)
        except Exception:  # noqa: BLE001
            ele = None
        if ele is None:
            return False
        try:
            ele.click(by_js=True)   # 不再用坐标点击（最小化时 rect=0 失败）
            return True
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("image.click_skip", f"{name} 点击跳过: {exc}", "images",
                             level="WARNING")
            return False

    def _select_uploaded_image(self, name):
        """按文件名点缩略图选中，读「已选N个」校验；只点 img 上方，避免误触裁剪。"""
        # 先点「上传图片/图片空间」标签进入可搜索素材视图，否则直接搜索可能无效
        self._enter_image_space_library()
        for attempt in range(3):
            info = self.page.run_js(IMAGE_SELECT_JS.replace("__NAME__", json.dumps(name)))
            if isinstance(info, dict) and info.get("state") == "ok":
                if self._click_grid_image(name):
                    time.sleep(0.5)
                    count = self._selected_count()
                    if count >= 1:
                        self.runtime.log("image.selected", "已选中主图", "images",
                                         byName=info.get("byName"), tag=info.get("tag"),
                                         count=count, hasCheck=info.get("hasCheck"))
                        return True
                    self.runtime.log("image.select_retry",
                                     f"第{attempt + 1}次点击后已选数={count}，重试",
                                     "images", level="WARNING")
            else:
                self.runtime.log("image.select_retry",
                                 f"第{attempt + 1}次未定位卡片: {info}",
                                 "images", level="WARNING")
            time.sleep(0.6)
        return False

    def _click_image_by_name(self, name):
        """按可见标签（如 '主图2' / '3].png'）选中网格中的一张图（单张选中模式）。

        优先点选择复选框（data-image-check），否则点缩略图 img 上方约 20% 处——
        两者都避开了卡片底部的「裁剪」悬停按钮。点后读「已选N个」确认已选中
        （>=1）再返回；没选中才重试。
        返回是否点中。
        """
        for attempt in range(4):
            info = self.page.run_js(IMAGE_SELECT_JS.replace("__NAME__", json.dumps(name)))
            if isinstance(info, dict) and info.get("state") == "ok":
                if self._click_grid_image(name):
                    time.sleep(0.4)
                    count = self._selected_count()
                    if count >= 1:
                        self.runtime.log("image.pick",
                                         f"已选中 {name}（已选数 {count}）",
                                         "images", hasCheck=info.get("hasCheck"))
                        return True
                    self.runtime.log("image.pick_retry",
                                     f"点 {name} 后已选数={count}，重试",
                                     "images", level="WARNING")
                else:
                    self.runtime.log("image.pick_no_ele", f"未取到 {name} 的缩略图/复选框",
                                     "images", level="WARNING")
            else:
                self.runtime.log("image.pick_miss", f"未定位卡片 {name}: {info}", "images",
                                 level="WARNING")
            time.sleep(0.5)
        return False

    def _close_image_space(self):
        """关掉图片空间弹框（点「取消」按钮），仅作安全兜底。"""
        info = self.page.run_js(
            "const vis=()=>true;"
            "const dlg=[...document.querySelectorAll('body *')].filter(vis).find("
            "n=>/图片空间/.test(n.textContent||'')&&n.getAttribute('aria-modal')==='true');"
            "if(!dlg) return {state:'no'};"
            "const b=[...dlg.querySelectorAll('button')].filter(vis).find("
            "x=>(x.textContent||'').trim()==='取消');"
            "if(!b) return {state:'none'};"
            "b.setAttribute('data-image-cancel','1'); return {state:'ok'};")
        if isinstance(info, dict) and info.get("state") == "ok":
            btn = self.page.ele('css:[data-image-cancel="1"]', timeout=1)
            self._safe_click(btn, "image-dialog-cancel")
            time.sleep(0.8)

    def _enter_image_space_library(self):
        """点「上传图片/图片空间」标签进入可搜索的素材视图（否则直接搜索无效）。

        先清除旧标记再按候选标签精确匹配，避免重复点击到上次残留的元素。
        返回是否点到了入口标签。
        """
        info = self.page.run_js(
            IMAGE_TAB_JS.replace("__LABELS__", json.dumps(["上传图片", "图片空间"])))
        if isinstance(info, dict) and info.get("state") == "ok":
            ele = self.page.ele('css:[data-img-tab="1"]', timeout=1)
            self._safe_click(ele, "img-tab")
            self.runtime.log("image.tab", f"已点「{info.get('label')}」标签进入素材视图",
                             "images", text=info.get("text"))
            time.sleep(0.8)
            return True
        self.runtime.log("image.tab", f"未找到「上传图片/图片空间」标签: {info}", "images",
                         level="WARNING")
        return False

    def _open_detail_image_dialog(self):
        """点「添加图片」打开图片空间弹框（商品描述/图文编辑的详情图入口）。"""
        ele = self._find_text_ele("添加图片")
        if ele is None:
            self.runtime.log("detail.entry", "未找到「添加图片」按钮", "images", level="WARNING")
            return False
        return self._safe_click(ele, "detailAddImage")

    def _add_images_via_image_space(self, names, opener=None):
        """逐个添加图片——每张都走一遍「打开图片空间→切主图文件夹→
        搜索这张图名→选中这一张→点确定→（弹框关了下轮就重开）」。一张一张来，
        彻底避开多选/裁剪干扰。

        names 的顺序即添加顺序（如 ['主图2','3].png','4.png']）。
        opener：打开图片空间弹框的方式；默认点「+主图」卡片（主图第二轮），
        详情页图传 _open_detail_image_dialog（点「添加图片」按钮）。
        返回 True 表示至少成功添加一张。
        """
        # 防御：自动放行任何原生 alert/confirm，避免阻塞后续 run_js/click
        try:
            self.page.set.auto_handle_alert(True, accept=True)
        except Exception:  # noqa: BLE001
            pass

        added = 0
        for i, nm in enumerate(names, 1):
            self.runtime.log("image.add_one", f"[{i}/{len(names)}] 开始添加 {nm}", "images")
            try:
                # 1) 先清掉上一轮残留的弹框/原生提示框，保证从干净状态开始
                if self._image_space_dialog() is not None:
                    self._close_image_space()
                    time.sleep(0.6)
                self._dismiss_alert()
                # 2) 打开图片空间弹框：主图走「+主图」卡片，详情图走「添加图片」按钮
                if opener is not None:
                    if not opener():
                        self.runtime.log("image.add_open",
                                         f"[{i}] 打开图片空间失败，跳过 {nm}", "images",
                                         level="WARNING")
                        continue
                else:
                    card = self._scroll_until_main_image_card(tries=12)
                    if not card:
                        self.runtime.log("image.add_no_card",
                                         f"[{i}] 未定位 +主图 卡片，跳过 {nm}", "images",
                                         level="WARNING")
                        continue
                    self._safe_click(card, f"mainImageCard-{i}")
                time.sleep(2)
                if not self._wait_image_space():
                    self.runtime.log("image.add_dialog", f"[{i}] 未出现弹框，跳过 {nm}",
                                     "images", level="WARNING")
                    continue
                # 3) 切「主图」文件夹
                zhutu = self._mark_dialog_folder("主图", "data-folder-zhutu")
                if zhutu is not None:
                    self._safe_click(zhutu, "folder-zhutu")
                    time.sleep(1.0)
                else:
                    self.runtime.log("image.add_folder", f"[{i}] 未找到「主图」文件夹",
                                     "images", level="WARNING")
                # 4) 搜索这张图名（清空旧值 + 录入，网格过滤到只剩它）
                if not self._search_in_dialog(nm):
                    self.runtime.log("image.add_search", f"[{i}] 搜索 {nm} 失败", "images",
                                     level="WARNING")
                time.sleep(1)
                # 5) 选中这一张（点图片上方/复选框，不进裁剪）
                if not self._click_image_by_name(nm):
                    self.runtime.log("image.add_select_fail",
                                     f"[{i}/{len(names)}] 未选中 {nm}", "images", level="WARNING")
                    if self._image_space_dialog() is not None:
                        self._close_image_space()
                    continue
                # 6) 点「确定」
                time.sleep(1)
                conf = self.page.run_js(IMAGE_DIALOG_CONFIRM_JS)
                if isinstance(conf, dict) and conf.get("state") == "ok":
                    btn = self.page.ele('css:[data-image-confirm="1"]', timeout=1)
                    self._safe_click(btn, "image-dialog-confirm")
                    self.runtime.log("image.add_confirm", f"[{i}] 已点确定添加 {nm}", "images")
                    added += 1
                    time.sleep(1.2)
                else:
                    self.runtime.log("image.add_confirm", f"[{i}] 确定未找到: {conf}", "images",
                                     level="WARNING")
            except Exception as exc:  # noqa: BLE001
                self.runtime.log("image.add_item_error", f"[{i}] 处理 {nm} 异常: {exc}",
                                 "images", level="WARNING")
                self._dismiss_alert()
                if self._image_space_dialog() is not None:
                    self._close_image_space()
                continue
        # 结尾兜底：若弹框还开着（多选模式未自动关闭），关掉它
        if self._image_space_dialog() is not None:
            self._close_image_space()
        self.runtime.log("image.add_done", f"逐个添加完成：成功 {added}/{len(names)} 张",
                         "images", level="INFO" if added == len(names) else "WARNING")
        return added > 0

    def _dismiss_alert(self):
        """尽力清掉可能弹出的原生 alert/confirm，避免阻塞后续 run_js/click。"""
        try:
            self.page.run_cdp('Page.handleJavaScriptDialog', accept=True)
        except Exception:  # noqa: BLE001
            pass

    def _drop_main_image(self, path):
        """把本地图片转 base64 后，在页面里构造成 File 并派发拖拽事件。

        浏览器安全限制下 JS 读不了本地磁盘，文件内容由 Python 读出转 base64 带入；
        run_js 参数只支持 int/float/str/bool/dict，list 必须包一层 dict。
        """
        raw = Path(path).read_bytes()
        mime = "image/png" if str(path).lower().endswith(".png") else "image/jpeg"
        payload = [{"name": Path(path).name, "type": mime,
                    "data": base64.b64encode(raw).decode("ascii")}]
        return self.page.run_js(IMAGE_DROP_JS, {"items": payload})

    def _set_main_image_files(self, path):
        """把文件喂给主图区隐藏的 file input。

        方式一（首选）：CDP DOM.setFileInputFiles，用「现场 querySelector 拿 nodeId」
        而非 DrissionPage 缓存的 backendNodeId——后者在 Vue 重渲染后失效导致静默无效
        （jd-non-drug-sale 项目验证）。需先用 IMAGE_INPUT_JS 给 input 打
        data-main-image-input=1。
        方式二（兜底）：element.input()，DrissionPage 原生，可能 backendNodeId 失效。
        """
        abs_path = str(Path(path).absolute())
        # 先现场给 file input 打标记（Vue 重渲染后旧标记会丢，故每次重打）
        try:
            self.page.run_js(IMAGE_INPUT_JS)
        except Exception:  # noqa: BLE001
            pass
        try:
            doc = self.page.run_cdp('DOM.getDocument')
            node = self.page.run_cdp('DOM.querySelector',
                                     nodeId=doc['root']['nodeId'],
                                     selector='[data-main-image-input="1"]')
            node_id = (node or {}).get('nodeId')
            if node_id:
                self.page.run_cdp('DOM.setFileInputFiles', files=[abs_path], nodeId=node_id)
                return True
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("image.cdp_error", f"CDP 设文件失败: {exc}", "images", level="WARNING")
        try:
            ele = self.find("mainImageFileInput")
            if ele is not None:
                ele.input(abs_path)
                return True
        except Exception as exc:  # noqa: BLE001
            self.runtime.log("image.input_error", f"element.input 失败: {exc}", "images", level="WARNING")
        return False

    def _set_main_image_files_js(self, path):
        """用 JS 把图片构造成 File 直接塞进主图区原有 input.files 并派发 change。

        完全不触发 file chooser，故不弹原生框、支持窗口最小化运行。
        借鉴 jd-non-drug-sale HEALTH_UPLOAD_FILES_JS：CDP setFileInputFiles 对 Vue
        组件静默无效，JS 直接赋值 input.files + dispatch change 有效。
        """
        import base64
        try:
            raw = Path(path).read_bytes()
        except Exception as exc:
            self.runtime.log("image.read_error", f"读取主图失败: {exc}", "images", level="WARNING")
            return False
        mime = "image/png" if str(path).lower().endswith(".png") else "image/jpeg"
        b64 = base64.b64encode(raw).decode("ascii")
        try:
            res = self.page.run_js(MAIN_IMAGE_FILES_JS,
                                   {"b64": b64, "name": Path(path).name, "mime": mime})
            if isinstance(res, dict) and res.get("ok") and res.get("count", 0) >= 1:
                self.runtime.log("image.file_set", "已通过 JS 把文件塞入主图 input（不弹框）",
                                 "images", count=res.get("count"))
                return True
            self.runtime.log("image.file_set_fail", f"JS 塞文件失败: {res}", "images", level="WARNING")
        except Exception as exc:
            self.runtime.log("image.file_set_error", f"JS 塞文件异常: {exc}", "images", level="WARNING")
        return False

    def _wait_upload_done(self, timeout=60):
        """轮询主图区：出现 >=1 张缩略图，或上传占位卡片消失即视为完成。"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            info = self.page.run_js(IMAGE_PROGRESS_JS)
            if isinstance(info, dict) and info.get("zoneFound"):
                if info.get("imgCount", 0) >= 1 or info.get("addRemoved"):
                    return True
            time.sleep(0.8)
        return False

    def _find_text_ele(self, *texts):
        """整页按文案定位一个可见可点元素（button/div/span/a/li 等），返回元素或 None。

        用于「主图类目」这类入口：文案可能不是 <button> 而是可点的 div/span，且懒渲染。
        优先整段精确匹配并取最短元素（避免命中含其他文案的大容器），找不到再退包含匹配。
        """
        js = """
const wants = __WANTS__;
const vis = () => true;
const norm = s => (s||'').replace(/\\s+/g,'');
document.querySelectorAll('[data-text-ele]')
  .forEach(n=>n.removeAttribute('data-text-ele'));
const sel = 'button,div,span,a,li,[role=button],[role=option]';
let hits = [...document.querySelectorAll(sel)].filter(vis)
  .filter(n => wants.includes(norm(n.textContent)));
if (!hits.length) {
  hits = [...document.querySelectorAll(sel)].filter(vis)
    .filter(n => wants.some(w => norm(n.textContent).includes(w)));
}
if (!hits.length) return {state:'no', wants: wants};
const el = hits.sort((a,b)=>norm(a.textContent).length-norm(b.textContent).length)[0];
el.setAttribute('data-text-ele','1');
return {state:'ok', text: norm(el.textContent), tag: el.tagName};
"""
        info = self.page.run_js(js.replace("__WANTS__", json.dumps([str(t) for t in texts])))
        if isinstance(info, dict) and info.get("state") == "ok":
            try:
                return self.page.ele('css:[data-text-ele="1"]', timeout=1)
            except Exception:  # noqa: BLE001
                return None
        return None

    def set_main_image_category(self):
        """步骤8：主图类目选「药品卡固定图片」。

        交互（开发文档）：点「主图类目」→ 选「药品卡固定图片」→ 顺序不乱 → 点确定。
        入口按钮在主图上传区下方且懒渲染，且可能不是 <button> 而是可点 div/span，
        故先用文案整页定位并滚到可见，再点开选值（找不到才回退原下拉选择器）。
        """
        # 1) 定位「主图类目」入口：先滚到可见，再按文案整页兜底
        btn = self._scroll_until_visible(
            'xpath://*[self::button or self::div or self::span or self::a]'
            '[contains(.,"主图类目")]',
            self.selectors.get("mainImageCategoryBtn"),
            tries=20)
        if btn is None:
            btn = self._find_text_ele("主图类目")
        if btn is None:
            raise FlowError(
                "PAGE_ELEMENT_MISSING",
                "未找到「主图类目」入口（请确认主图已上传成功且停留在「商品图片」页签）")
        self._safe_click(btn, "mainImageCategoryBtn")
        time.sleep(0.8)
        # 2) 弹层/下拉里选「药品卡固定图片」（复用通用选项选择 JS，兼容 li/role=option）
        info = self.page.run_js(SELECT_OPTION_JS
                                .replace("__VALUE__", json.dumps("药品卡固定图片"))
                                .replace("__CONTAINS__", "true"))
        if isinstance(info, dict) and info.get("state") == "ok":
            self._record("filled", "mainImageCategory=药品卡固定图片")
            self.runtime.log("mainImageCategory", "已选主图类目「药品卡固定图片」", "form")
        else:
            self.runtime.log("mainImageCategory.option",
                             f"未找到选项「药品卡固定图片」: {info}", "form", level="WARNING")
            self._record("skipped", "mainImageCategory(选项未找到)")
        # 3) 若弹层需要「确定」（顺序不乱），尽力点一下（可见才点，无则跳过）
        confirm = self._find_text_ele("确定")
        if confirm is not None:
            self._safe_click(confirm, "mainImageCategoryConfirm")

    def _set_native_value(self, ele, value):
        """受控组件吞输入时不靠逐字符事件：直接原生 setter 置值再派发事件。

        对齐 jd_health_create_dpage 的 SET_VALUE_JS：京东自研组件有时收不到
        DrissionPage 的 input 事件，写完后回读发现没生效就用这个兜底。
        """
        try:
            ele.run_js(
                "const v=__V__;const p=Object.getPrototypeOf(this);"
                "const d=Object.getOwnPropertyDescriptor(p,'value')||"
                "(window.HTMLInputElement?"
                "Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value'):null);"
                "if(d&&d.set)d.set.call(this,v);else this.value=v;"
                "['input','change','keyup','blur'].forEach("
                "t=>this.dispatchEvent(new Event(t,{bubbles:true})));"
                .replace("__V__", json.dumps(str(value))))
        except Exception:  # noqa: BLE001
            pass

    def ensure_merchant_sku_column(self):
        """确保 SKU 表的「商家SKU」列已勾选（未勾选时表格里没有商家SKU输入框）。

        对齐 jd_health_create_dpage.enable_merchant_sku：该勾选项是开关，已勾选就别再点
        （再点反而把列关掉，后面商家SKU 全填不上）。找不到勾选项属正常（列可能默认显示），跳过。
        """
        # 列已显示（表格里已有商家SKU输入框）就绝不碰开关：误点会把列关掉
        try:
            col = self.page.ele('xpath://div[contains(@class,"shop-sku")]//input', timeout=1)
        except Exception:  # noqa: BLE001
            col = None
        if col is not None:
            self.runtime.log("sku.col", "「商家SKU」列已显示，跳过勾选", "form")
            return
        try:
            label = self.page.ele(
                'xpath://label[contains(@class,"jd-checkbox") and '
                './/input[@value="商家SKU"]]', timeout=2)
        except Exception:  # noqa: BLE001
            label = None
        if label is None:
            self.runtime.log("sku.col", "未找到「商家SKU」勾选项，跳过（列可能已默认显示）",
                             "form")
            return
        try:
            checked = bool(label.ele('tag:input', timeout=0.5).is_checked())
        except Exception:  # noqa: BLE001
            checked = False
        if checked:
            self.runtime.log("sku.col", "「商家SKU」列已勾选，跳过", "form")
            return
        try:
            label.click(by_js=True)
        except Exception:  # noqa: BLE001
            # 点击失败不代表列没显示：再探一次列输入框，有就继续、没有才告警
            try:
                col = self.page.ele('xpath://div[contains(@class,"shop-sku")]//input',
                                    timeout=1)
            except Exception:  # noqa: BLE001
                col = None
            if col is not None:
                self.runtime.log("sku.col", "勾选项点击失败，但「商家SKU」列已显示，继续", "form")
            else:
                self.runtime.log("sku.col", "「商家SKU」列勾选点击失败，商家SKU 可能填不上",
                                 "form", level="WARNING")
            return
        time.sleep(0.5)
        self.runtime.log("sku.col", "已勾选「商家SKU」列", "form")
        # 关掉「其他信息」浮层，避免遮挡后续操作
        try:
            self.page.actions.key_down("Escape").key_up("Escape")
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.3)

    def _spec_input_visible(self):
        """「请设置规格」输入框当前是否可见（用来判断是否已在「销售信息」页签）。"""
        try:
            ele = self.page.ele('css:input[placeholder*="请设置规格"]', timeout=0.5)
        except Exception:  # noqa: BLE001
            return False
        try:
            return bool(ele is not None and ele.states.is_displayed)
        except Exception:  # noqa: BLE001
            return False

    def _click_tab(self, *texts):
        """点顶部步骤页签（如「销售信息」）。

        京东上架页是分步 Tab 表单（商品基本信息/商品属性/商品图片/销售信息/…），
        规格与 SKU 在「销售信息」页签下；不切页签，往下滚多久规格区都不会渲染
        （表现为「填完主图后一直卡住、找不到填写规格」）。匹配策略：优先整段文本
        精确相等并取最短元素（页签本身，避免命中含其他页签名的大容器），退化为
        短文本（≤12 字）包含匹配。
        """
        js = """
const wants = __WANTS__;
const vis = () => true;
const norm = s => (s||'').replace(/\\s+/g,'');
document.querySelectorAll('[data-flow-tab]')
  .forEach(n=>n.removeAttribute('data-flow-tab'));
let hits = [...document.querySelectorAll('div,li,span,a')]
  .filter(vis).filter(n => wants.includes(norm(n.textContent)));
if (!hits.length) {
  hits = [...document.querySelectorAll('div,li,span,a')].filter(vis)
    .filter(n => wants.some(w => norm(n.textContent).includes(w)
                             && norm(n.textContent).length <= 12));
}
if (!hits.length) return {state:'no', wants: wants};
const el = hits.sort((a,b)=>norm(a.textContent).length-norm(b.textContent).length)[0];
el.setAttribute('data-flow-tab','1');
return {state:'ok', text: norm(el.textContent), tag: el.tagName};
"""
        info = self.page.run_js(
            js.replace("__WANTS__", json.dumps([str(t) for t in texts])))
        if isinstance(info, dict) and info.get("state") == "ok":
            try:
                ele = self.page.ele('css:[data-flow-tab="1"]', timeout=1)
            except Exception:  # noqa: BLE001
                ele = None
            if ele is not None and self._safe_click(ele, f"tab-{info.get('text')}"):
                self.runtime.log("form.tab", f"已切到页签「{info.get('text')}」", "form")
                time.sleep(1.0)
                return True
        self.runtime.log("form.tab", f"未找到页签: {info}", "form", level="WARNING")
        return False

    def fill_spec_sku(self, product):
        """步骤9：规格（可多组）+ SKU 表逐行填 价格/库存/商家SKU。

        Excel 里一组「规格/价格/库存/商家sku」对应 SKU 表一行（.1/.2 为第 2、3 组）；
        「商品规格」列是商品级规格（用于标题/控价），不填到 SKU 行。
        该页是分步页签表单：规格/SKU 在「销售信息」页签下——填完主图后停在
        「商品图片」页，不切页签往下滚多久规格区都不渲染。故先切页签再滚动定位。
        """
        skus = list(product.get("skus") or []) or [product]
        specs = [str(s.get("spec") or "").strip() for s in skus]
        specs = [s for s in specs if s]
        # 「销售属性」页签里已有可见的规格输入框就不用切（幂等，防重复点击）。
        # 截图确认页签名是「销售属性」（旧版可能叫「销售信息」，两个都试）。
        if not self._spec_input_visible():
            self._click_tab("销售属性", "销售信息")
        # 切到页签后规格区仍可能懒渲染：滚到「请设置规格」输入框可见再录入
        spec_ele = self._scroll_until_visible(
            'css:input[placeholder*="请设置规格"]', self.selectors.get("spec"))
        if spec_ele is None:
            self.runtime.log("spec.not_rendered",
                             "切页签+滚动后仍未出现「请设置规格」输入框", "form", level="WARNING")
            self._record("skipped", "spec(切页签后仍未渲染)")
        elif specs:
            self._fill_spec_values(spec_ele, specs)
        # 填 SKU 行前先确保「商家SKU」列可见（新页面可能未勾选，导致 shop-sku 不存在）
        self.ensure_merchant_sku_column()
        for index, sku in enumerate(skus):
            self._fill_sku_row(index, sku)

    def _find_empty_spec_box(self):
        """定位「当前空的规格输入框」并打标记，返回元素或 None。

        截图确认：规格显示为多个并排输入框（1盒装/2盒装/3盒装），每回车一次页面
        会新建一个空框。这些框的 placeholder 恒为「请设置规格」（填了值也存在），
        因此不能只按 placeholder 取第一个（会拿到已填的框），必须过滤掉已有值的框。
        兼容两种实现：回车后新建一格 / 单框回车把值变成标签后自身清空。
        """
        info = self.page.run_js(
            "const vis=()=>true;"
            "document.querySelectorAll('[data-spec-empty]')"
            ".forEach(n=>n.removeAttribute('data-spec-empty'));"
            "const boxes=[...document.querySelectorAll('input')].filter(vis)"
            ".filter(n=>(n.getAttribute('placeholder')||'').includes('请设置规格'))"
            ".filter(n=>!(n.value||'').trim());"
            "if(!boxes.length) return {state:'no'};"
            "boxes[0].setAttribute('data-spec-empty','1');"
            "return {state:'ok',count:boxes.length};")
        if isinstance(info, dict) and info.get("state") == "ok":
            try:
                return self.page.ele('css:[data-spec-empty="1"]', timeout=1)
            except Exception:  # noqa: BLE001
                return None
        return None

    def _fill_spec_values(self, ele, values):
        """逐个录入规格值（每个后回车），生成对应的多规格框与 SKU 行。

        截图确认：3 个规格是 3 个并排输入框「1盒装/2盒装/3盒装」。每回车一次页面
        新建一个空输入框，原来的 ele 会失效。若一直复用同一个 ele，后面的值会写到
        旧框或写不进去，表现为「只有一个规格、SKU 行数不足」。故每次录入前都重新
        定位当前空框。
        """
        from DrissionPage.common import Keys
        enter_js = ("var el=document.querySelector(\"input[placeholder*='请设置规格']\");"
                    "if(el){['keydown','keypress','keyup'].forEach(function(t){"
                    "el.dispatchEvent(new KeyboardEvent(t,{key:'Enter',code:'Enter',"
                    "keyCode:13,which:13,bubbles:true}));});}")
        if ele is not None:
            try:
                ele.scroll.to_see()
            except Exception:  # noqa: BLE001
                pass
        ok = True
        for i, value in enumerate(values, 1):
            box = self._find_empty_spec_box()
            if box is None:
                self.runtime.log("spec.no_box",
                                 f"第{i}个规格「{value}」未找到空输入框，停止录入",
                                 "form", level="WARNING")
                ok = False
                break
            try:
                box.scroll.to_see()
            except Exception:  # noqa: BLE001
                pass
            try:
                box.clear()
                box.input(str(value))
                try:
                    box.input(Keys.ENTER)
                except Exception:  # noqa: BLE001
                    self.page.run_js(enter_js)
                time.sleep(0.6)
                self._record("filled", f"spec{i}:{value}")
                self.runtime.log("spec.value", f"已录入规格[{i}]={value}", "form")
            except Exception as exc:  # noqa: BLE001
                self.runtime.log("spec.value_fail",
                                 f"规格[{i}]「{value}」录入失败: {exc}",
                                 "form", level="WARNING")
                ok = False
                break
        # 校验：规格值应生成对应数量的 SKU 行（便于联调时第一时间发现没生成）
        try:
            rows = self.page.run_js(
                "var t=document.querySelector('#skuTable');"
                "return t?t.querySelectorAll('tbody tr').length:-1;")
        except Exception:  # noqa: BLE001
            rows = -1
        level = "INFO" if isinstance(rows, int) and rows >= len(values) else "WARNING"
        self.runtime.log("spec.filled", f"规格值 {values} 已录入，SKU 行数={rows}",
                         "form", level=level)
        self._record("filled", "spec")
        return ok

    def _sku_input_by_header(self, index, headers):
        """按表头文案定位 SKU 表第 index 行目标列的输入框（class 对不上时的兜底）。

        截图确认列头：规格 / SKU编码 / 规格图 / 京东价(¥) / 当前库存 / 增减库存 /
        修改库存 / 启停状态（商家SKU 可能需横向滚动才显示）。列多且可能分固定/
        滚动两段表，按表头文案定位比猜 class 稳；找到后打 data-sku-cell 标记返回。
        失败时把读到的表头一并打日志，便于联调时核对真实列名。
        """
        js = """
const idx = __ROW__;
const wants = __HEADERS__;
const vis = () => true;
const norm = s => (s||'').replace(/\\s+/g,'');
document.querySelectorAll('[data-sku-cell]')
  .forEach(n=>n.removeAttribute('data-sku-cell'));
let table = document.querySelector('#skuTable');
if (!table) {
  const cands = [...document.querySelectorAll('table')].filter(vis)
    .filter(t => [...t.querySelectorAll('th')]
      .some(h => /京东价|SKU编码/.test(h.textContent||'')));
  table = cands[0] || null;
}
if (!table) return {state:'no-table'};
const ths = [...table.querySelectorAll('th')];
let col = -1, hit = '';
for (const w of wants) {
  col = ths.findIndex(h => norm(h.textContent).includes(norm(w)));
  if (col >= 0) { hit = w; break; }
}
if (col < 0) return {state:'no-col',
  headers: ths.map(h=>norm(h.textContent)).filter(Boolean).slice(0, 16)};
const trs = [...table.querySelectorAll('tbody tr')]
  .filter(r => (r.textContent||'').trim());
const row = trs.find(r => r.getAttribute('data-index') === String(idx));
if (!row) return {state:'no-row', rows: trs.length};
const tds = row.querySelectorAll('td');
const cell = tds[col];
if (!cell) return {state:'no-cell', cols: tds.length};
const inputs = [...cell.querySelectorAll('input')].filter(vis);
if (!inputs.length) return {state:'no-input'};
inputs[0].setAttribute('data-sku-cell','1');
return {state:'ok', header: hit, col: col};
"""
        info = self.page.run_js(js
                                .replace("__ROW__", json.dumps(index))
                                .replace("__HEADERS__", json.dumps(list(headers))))
        if isinstance(info, dict) and info.get("state") == "ok":
            try:
                return self.page.ele('css:[data-sku-cell="1"]', timeout=1)
            except Exception:  # noqa: BLE001
                return None
        if isinstance(info, dict):
            self.runtime.log("sku.header_locate",
                             f"按表头定位第{index + 1}行{list(headers)}失败: {info}",
                             "form", level="WARNING")
        return None

    def _fill_sku_row(self, index, sku):
        """填 SKU 表第 index 行（data-index）：价格/库存/商家SKU。行未渲染时先等待。

        列定位优先按 class（shop-jd-price / shop-inventory / shop-sku），对不上
        真实页面时回退按表头文案定位（截图列头：京东价(¥) / 修改库存 / 商家SKU）。
        """
        base = ('xpath://div[@id="skuTable"]//tbody[contains(@class,"render-content")]'
                f'//tr[@data-index="{index}"]')
        # 规格值回车后表格才生成对应行：滚动并等待该行进入视口。
        # 价格列 class 找不到时退而求其次滚到行本身，别急着判「行未渲染」。
        row_probe = self._scroll_until_visible(
            f'{base}//div[contains(@class,"shop-jd-price")]', base, tries=8)
        if row_probe is None:
            self.runtime.log("sku.row_missing",
                             f"SKU 第{index + 1}行未渲染（价格列不可见）", "form", level="WARNING")
            return
        fields = (
            ("价格", '//div[contains(@class,"shop-jd-price")]//input',
             sku.get("price"), True, ("京东价",)),
            ("库存", '//div[contains(@class,"shop-inventory")]//input',
             sku.get("stock"), True, ("修改库存", "库存")),
            ("商家SKU", '//div[contains(@class,"shop-sku")]//input',
             sku.get("skuCode"), False, ("商家SKU",)),
        )
        for name, tail, value, critical, headers in fields:
            if value in (None, ""):
                continue
            try:
                ele = self.page.ele(base + tail, timeout=2)
            except Exception:  # noqa: BLE001
                ele = None
            if ele is None:
                ele = self._sku_input_by_header(index, headers)
            if ele is None:
                if critical:
                    raise FlowError("PAGE_ELEMENT_MISSING",
                                    f"SKU 第{index + 1}行未找到{name}输入框")
                self._record("skipped", f"sku{index + 1}.{name}(页面无此字段)")
                continue
            # 写值 + 回读校验，受控组件吞输入时用原生 setter 兜底（对齐 jd_health_create_dpage）
            try:
                ele.input(str(value), clear=True)
                self.sleep(0.5, 1.1)
                actual = str(ele.value or "")
                if str(value) not in actual:
                    self._set_native_value(ele, str(value))
                    self.sleep(0.5, 1.1)
                    try:
                        actual = str(ele.value or "")
                    except Exception:  # noqa: BLE001
                        actual = ""
                if str(value) not in actual:
                    self.runtime.log("sku.cell_mismatch",
                                     f"SKU 第{index + 1}行 {name} 写入未生效（值={value}）",
                                     "form", level="WARNING")
                else:
                    self._record("filled", f"sku{index + 1}.{name}", value)
                self.sleep(0.4, 0.9)
            except Exception as exc:  # noqa: BLE001
                if critical:
                    raise FlowError("INPUT_FAILED",
                                    f"SKU 第{index + 1}行{name}填写失败: {exc}") from exc
                self._record("skipped", f"sku{index + 1}.{name}(填写失败)")

    def add_detail_images(self, product, image_tool=None):
        """步骤10：商品描述 → 商品详情（图文编辑）→ 添加图片，严格按顺序逐张添加。

        交互（用户确认）：商品描述页签 → 「图文编辑」选中 → 点「添加图片」弹图片空间
        → 切「主图」文件夹 → 按顺序选 {productId}[1]-1.png … -4.png → 确定。
        顺序不可打乱（一张一张添加，天然保序）。图名优先取 Excel「详情图」列；
        为空时按 {productId}[1]-{i}.png 推导（与真实上传命名一致）。
        """
        names = [str(x).strip() for x in (product.get("detailImages") or []) if str(x).strip()]
        if not names:
            names = [f"{DETAIL_IMAGE_PREFIX}[1]-{i}.png" for i in (1, 2, 3, 4)]
        # 1) 切「商品描述」页签（详情编辑在该页签下；已在该页签则幂等跳过）
        self._click_tab("商品描述")
        # 2) 确保「图文编辑」模式选中（默认推荐已选中，丢了才点一次）
        mode_state = self.page.run_js(
            "const els=[...document.querySelectorAll('.jd-radio,label,span')]"
            ".filter(n=>/图文编辑/.test(n.textContent||''));"
            "if(!els.length) return {state:'no'};"
            "const hit=els.find(r=>/is-checked|checked/.test(r.className||''));"
            "if(hit) return {state:'checked'};"
            "els.sort((a,b)=>a.textContent.length-b.textContent.length)[0]"
            ".setAttribute('data-detail-mode','1');"
            "return {state:'unchecked'};")
        if isinstance(mode_state, dict) and mode_state.get("state") == "unchecked":
            try:
                mode = self.page.ele('css:[data-detail-mode="1"]', timeout=1)
                self._safe_click(mode, "detailMode")
                time.sleep(0.4)
            except Exception:  # noqa: BLE001
                pass
        # 3) 逐张添加（复用图片空间机制，入口换成「添加图片」按钮）
        self._add_images_via_image_space(names, opener=self._open_detail_image_dialog)

    def set_store_group(self, group, verify_days):
        """步骤11：门店组 = 启石医院，核销时间 = verify_days 天。

        截图确认：支持门店组 / 服务有效期都在「功能设置」页签下，先切页签。
        """
        self._click_tab("功能设置")
        self._select("storeGroup", group, critical=True)
        self._set_verify_days(verify_days)

    def _set_verify_days(self, days):
        """填「服务有效期/核销时间」天数（购买成功后 N 天有效）。

        真实 DOM（截图确认）：「服务有效期」是 radio 组，选中项为
        「购买成功后 [输入框] 天有效」，输入框在 div.service-validity-period__input
        （adv-input，placeholder「请输入」）里；表单标签是 div.jd-form-item__label
        而非 <label>，旧的 //label[contains(.,\"核销时间\")] 定位器永远找不到。
        依次尝试内层 input → 区块内 input → div 自身，写入后回读校验并兜底。
        """
        # 1) 确保「购买成功后」radio 真正选中。踩坑记录：对 label 中心做鼠标点击会
        #    落在中间被禁用的天数输入框上（label 很宽），圆钮没被点到、状态不切换
        #    （DOM 里 is-checked 仍在「开始时间」上）。改用 JS 点内圆钮/原生 input
        #    并派发 change，点完回读 is-checked 校验，最多重试 3 次。
        for _ in range(3):
            state = self.page.run_js(
                "const radios=[...document.querySelectorAll("
                "'.service-validity-period .jd-radio')];"
                "const hit=radios.find(r=>(r.textContent||'').includes('购买成功后'));"
                "if(!hit) return {state:'no'};"
                "if(/is-checked/.test(hit.className||'')) return {state:'checked'};"
                "return {state:'unchecked'};")
            if not (isinstance(state, dict) and state.get("state") == "unchecked"):
                break
            self.page.run_js(
                "const radios=[...document.querySelectorAll("
                "'.service-validity-period .jd-radio')];"
                "const hit=radios.find(r=>(r.textContent||'').includes('购买成功后'));"
                "if(!hit) return {state:'no'};"
                "const inp=hit.querySelector('input');"
                "if(inp){inp.checked=true;"
                "inp.dispatchEvent(new Event('change',{bubbles:true}));inp.click();}"
                "const circle=hit.querySelector('.jd-radio__input');"
                "if(circle) circle.click();"
                "hit.click();"
                "return {state:'clicked'};")
            time.sleep(0.6)
        else:
            self.runtime.log("verifyDays.radio",
                             "「购买成功后」radio 多次点击仍未选中", "form", level="WARNING")
        # 2) 定位天数输入框
        value = str(days)
        ele = None
        for loc in ('css:.service-validity-period__input input',
                    'css:.service-validity-period__days input',
                    'css:.service-validity-period__input'):
            try:
                cand = self.page.ele(loc, timeout=1)
            except Exception:  # noqa: BLE001
                cand = None
            if cand is not None:
                ele = cand
                try:
                    if (cand.tag or "").lower() == "input":
                        break
                except Exception:  # noqa: BLE001
                    pass
        if ele is None:
            raise FlowError("PAGE_ELEMENT_MISSING",
                            "未找到「核销时间/服务有效期」输入框（service-validity-period）")
        # 仍带 disabled 说明 radio 切换没被 Vue 接收：JS 强制启用后再写（兜底并告警）
        try:
            if ele.attr("disabled") is not None:
                ele.run_js("this.disabled=false;this.removeAttribute('disabled');")
                self.runtime.log("verifyDays.enable",
                                 "输入框仍为 disabled，已 JS 启用后写入", "form",
                                 level="WARNING")
        except Exception:  # noqa: BLE001
            pass
        try:
            ele.scroll.to_see()
        except Exception:  # noqa: BLE001
            pass
        try:
            ele.clear()
            ele.input(value)
        except Exception as exc:  # noqa: BLE001
            raise FlowError("INPUT_FAILED", f"填写核销时间失败: {exc}") from exc
        time.sleep(0.2)
        try:
            actual = str(ele.value or "")
        except Exception:  # noqa: BLE001
            actual = ""
        if value not in actual:
            # 受控组件吞输入时用原生 setter 兜底（对齐其他字段的写法）
            self._set_native_value(ele, value)
            self.runtime.log("verifyDays.native",
                             "普通输入未回读到值，已用原生 setter 兜底", "form", level="WARNING")
        self._record("filled", "verifyDays", value)
        self.runtime.log("verifyDays.filled", f"核销时间已填 {value} 天", "form")

    def _check_service_type(self, value):
        """勾选「请选择服务类型」下的 value（如「不选择门店」）。

        截图 DOM 确认：服务类型是 checkbox 组（label.jd-checkbox >
        input.jd-checkbox__original + span.adv-checkbox-label「不选择门店」）。
        搜索范围以「请选择服务类型」文案为锚点限定在其区块内，避免勾到其他
        页签/区块里的同类控件。checkbox 是开关：已勾选绝不能再点（再点会取消）。
        """
        js = """
const want = __V__;
const norm = s => (s||'').replace(/\\s+/g,'');
const vis = () => true;
const anchors = [...document.querySelectorAll('*')].filter(vis)
  .filter(n => norm(n.textContent) === '请选择服务类型');
if (!anchors.length) return {state:'no-anchor'};
const anchor = anchors.sort((a,b)=>a.textContent.length-b.textContent.length)[0];
let box = anchor.parentElement;
for (let i = 0; i < 5 && box; i++) {
  if (box.querySelectorAll('label.jd-checkbox').length) break;
  box = box.parentElement;
}
if (!box) box = anchor.parentElement;
const labels = [...box.querySelectorAll('label.jd-checkbox')].filter(vis);
const hit = labels.find(l => norm(l.textContent).includes(norm(want)));
if (!hit) return {state:'no',
                  labels: labels.map(l=>norm(l.textContent)).slice(0, 8)};
if (/is-checked/.test(hit.className||'')) return {state:'checked'};
hit.setAttribute('data-service-type','1');
return {state:'unchecked'};
""".replace("__V__", json.dumps(value))
        info = self.page.run_js(js)
        if isinstance(info, dict) and info.get("state") == "checked":
            self._record("filled", f"serviceType={value}(已勾选)")
            self.runtime.log("serviceType", f"服务类型「{value}」已勾选，跳过", "form")
            return
        if not (isinstance(info, dict) and info.get("state") == "unchecked"):
            raise FlowError("PAGE_ELEMENT_MISSING",
                            f"未找到服务类型选项「{value}」: {info}")
        try:
            ele = self.page.ele('css:[data-service-type="1"]', timeout=1)
        except Exception:  # noqa: BLE001
            ele = None
        if ele is None or not self._safe_click(ele, "serviceTypeCheckbox"):
            raise FlowError("PAGE_ELEMENT_UNCLICKABLE", f"服务类型「{value}」勾选失败")
        time.sleep(0.4)
        self._record("filled", f"serviceType={value}")
        self.runtime.log("serviceType", f"已勾选服务类型「{value}」", "form")

    def other_settings_and_save(self, do_save=True):
        """步骤12：商品服务页签 → 点开「其他设置」→ 滚到底 → 勾「不选择门店」→ 保存。

        踩坑记录：含「请选择服务类型」的「其他设置」在「商品服务」页签下（不是
        功能设置）；页面里还有别的「展开/收起」（如商品属性的其他属性），全局找
        「展开」会点错。展开动作限定在「其他设置」区块内，点开后滚到底再勾选。
        """
        self._click_tab("商品服务")
        expand = self.page.run_js("""
const norm = s => (s||'').replace(/\\s+/g,'');
const vis = () => true;  // 不依赖 rect 可见性：最小化下 rect 均为0会把目标过滤掉，而 JS click 对隐藏元素同样生效
const heads = [...document.querySelectorAll('div,span,section,dt')]
  .filter(vis).filter(n => norm(n.textContent) === '其他设置');
if (!heads.length) return {state:'no-head'};
const head = heads.sort((a,b)=>a.textContent.length-b.textContent.length)[0];
let box = head.parentElement;
for (let i = 0; i < 4 && box; i++) {
  const t = norm(box.textContent);
  if (t.includes('请选择服务类型') || t.includes('限制开专用发票')) break;
  box = box.parentElement;
}
const scope = box || head.parentElement;
if (/收起/.test(norm(scope.textContent))) return {state:'already'};
const tog = [...scope.querySelectorAll('*')].filter(vis)
  .filter(n => norm(n.textContent) === '展开');
if (!tog.length) return {state:'no-toggle'};
tog.sort((a,b)=>a.textContent.length-b.textContent.length)[0].click();
return {state:'ok'};
""")
        if isinstance(expand, dict) and expand.get("state") == "ok":
            self.runtime.log("form.other_expand", "已点开「其他设置」", "form")
            time.sleep(0.8)
        elif isinstance(expand, dict) and expand.get("state") == "already":
            self.runtime.log("form.other_expand", "「其他设置」已是展开状态", "form")
        else:
            self.runtime.log("form.other_expand", f"「其他设置」展开失败: {expand}",
                             "form", level="WARNING")
        # 服务类型在区块最底部：滚到「请选择服务类型」可见再勾选
        self._scroll_until_visible(
            'xpath://*[contains(text(),"请选择服务类型")]', tries=10)
        self._check_service_type("不选择门店")
        if not do_save:
            # publish 模式：仅完成「其他设置」勾选，不单独点「保存」。
            # 由随后 publish 的「提交并上架」统一保存+提交，避免弹「保存成功」模态框
            # 遮住「提交并上架」导致只存草稿。
            self.runtime.log("form.other_only", "仅完成其他设置（不单独保存），等待提交并上架", "form")
            return
        save = self.find("save")
        if save is None:
            raise FlowError("PAGE_ELEMENT_MISSING", "未找到「保存」按钮")
        save.click(by_js=True)
        self.runtime.log("form.filled", "已保存商品", "form")

    def _dismiss_save_success(self, timeout=3):
        """兜底：关掉可能残留的「保存成功」模态框（点「我知道了」），返回是否点掉。"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            btn = self.find("saveSuccessOk", timeout=0.4)
            if btn is not None:
                self._safe_click(btn, "saveSuccessOk")
                self.runtime.log("form.save_success_dismissed", "已关闭「保存成功」提示", "form")
                return True
            time.sleep(0.3)
        return False

    def publish(self, product, action="draft"):
        """提交动作：draft 保存草稿 / noList 提交暂不上架 / list 提交并上架。"""
        self._dismiss_save_success(timeout=1.5)  # 兜底：防「保存成功」框残留遮住提交按钮
        target = {"draft": "submitDraft", "noList": "submitNoList", "list": "submit"}.get(action, "submitDraft")
        btn = self.find(target)
        if btn is None:
            raise FlowError("PAGE_ELEMENT_MISSING", f"未找到提交按钮: {action}（target={target}）")

        # 提交前装错误监听，捕捉一闪而过的报错面板
        self._begin_error_watch(f"publish.{action}")
        try:
            btn.click(by_js=True)
            time.sleep(1.5)  # 给报错面板渲染时间
            # 两种来源：MutationObserver 抓的一闪而过 toast + 「报错反馈」持久面板
            errors = self._read_error_watch()
            panel_errors = self._read_publish_error_panel()
            if panel_errors:
                errors = errors + panel_errors
            if errors:
                detail = self._format_platform_errors(errors)
                self.runtime.log("platform.error_captured", f"提交被拦截: {detail}",
                                 "result", level="WARNING", productId=product["productId"])
                raise FlowError("PUBLISH_REJECTED", f"平台报错面板：{detail}")

            def _submitted():
                # 主判据：URL 跳到 publish-success 即视为提交成功（比文案更稳）
                try:
                    if "publish-success" in (self.page.url or ""):
                        return True
                except Exception:
                    pass
                # 兜底：页面出现成功标题文案
                return self.find("success") is not None

            self.wait(_submitted, "提交后未检测到成功提示", timeout=self.timeout)
            self.runtime.log("product.published", "商品已提交", "result",
                             productId=product["productId"], action=action)
        finally:
            # 兜底断开 observer，避免污染下一条商品
            self.page.run_js("if(window.__rpaErrorWatch&&window.__rpaErrorWatch.observer)"
                             "{try{window.__rpaErrorWatch.observer.disconnect()}catch(e){}}")

    def screenshot(self, product_id):
        """失败/核对时保存截图到工作目录。"""
        path = self.runtime.work / "screenshots" / f"{product_id}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.page.get_screenshot(str(path))
            return str(path.resolve())
        except Exception:
            return None

"""遍历非药类目，采集发布页空白基础字段；不调用发布/保存动作。"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlparse

PROCESS_ROOT = Path(__file__).resolve().parents[1]
# 直接运行 / IDE 启动时复用流程已安装的依赖，不要求调用者激活虚拟环境。
if __name__ == "__main__":
    process_python = PROCESS_ROOT / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    if process_python.is_file() and Path(sys.executable).resolve() != process_python.resolve():
        raise SystemExit(subprocess.call([str(process_python), str(Path(__file__).resolve())],
                                        env={**os.environ, "PYTHONUTF8": "1"}))

import requests
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from modules.catalog import FlowError, text
from workflows.pdd import PddPage


CATEGORY_URL = "https://mms.pinduoduo.com/goods/category"
VALIDATION_PRODUCTS = {"food": "906086", "device": "896138"}
# 修改默认值只需编辑这里；直接运行文件，无需传参数或准备输入 JSON。
CONFIG = {
    "outputPath": "field-collector-output/器械食品-空白基础字段.xlsx",
    "roots": [],
    "timeoutSeconds": 30,
    "loginTimeoutSeconds": 600,
    "settleSeconds": 1,
    "maxOptionScrolls": 200,
    "categoryDefaults": {},
    "selectors": {},
    "browser": {
        "type": "sincerely",
        "executablePath": "C:/Users/taohe/AppData/Local/Chromium/Application/chrome.exe",
        "profileDir": "D:/rpa-work/browser-profiles/pdd-shop-01",
        "headless": False,
        "keepOpen": False,
    },
}


DEFAULT_SELECTORS = {
    "categoryColumns": '.move-cate-container [class*="cate-list"], .move-cate-container [class*="cateList"], .move-cate-container [class*="category-list"]',
    "categoryItems": 'li, [role="option"], [class*="cate-item"], [class*="cateItem"], [class*="category-item"]',
    "basicRoot": "",
    "fieldRows": '.property-item, [data-testid="beast-core-form-item"], .ant-form-item, .form-item',
}

TREE_JS = r"""
const cfg=arguments[0], visible=e=>!!e&&getComputedStyle(e).display!=='none'&&getComputedStyle(e).visibility!=='hidden';
const panel=document.querySelector('.move-cate-container');
if(!panel) throw Error('类目树容器未出现');
let columns=[...document.querySelectorAll(cfg.categoryColumns)].filter(visible);
const items=col=>[...col.querySelectorAll(cfg.categoryItems)].filter(e=>visible(e)&&!e.querySelector(cfg.categoryItems));
if(!columns.length) {
  const candidates=items(panel);
  columns=[...new Set(candidates.map(e=>e.parentElement))].filter(p=>items(p).length);
}
columns=columns.filter(c=>!columns.some(other=>other!==c&&c.contains(other)));
return columns.map(col=>items(col).map((e,i)=>{
  const label=e.querySelector('[class*="name"], [class*="text"]')||e;
  return {name:(label.innerText||label.textContent).trim().replace(/[>＞›»]\s*$/,'' ).trim(), index:i,
    disabled:e.getAttribute('aria-disabled')==='true'||/disabled/i.test(e.className),
    token:(e.setAttribute('data-rpa-category',crypto.randomUUID()),e.getAttribute('data-rpa-category'))};
}).filter(e=>e.name));
"""

# Run inside the page to preserve React's current values (HTML snapshots can be stale).
FIELDS_JS = r"""
const cfg=arguments[0];
const visible=e=>!!e&&getComputedStyle(e).display!=='none'&&getComputedStyle(e).visibility!=='hidden'&&
  !e.closest('[hidden], [aria-hidden="true"]')&&!!e.getClientRects().length;
const text=e=>(e?.innerText||e?.textContent||'').trim();
let roots=cfg.basicRoot?[...document.querySelectorAll(cfg.basicRoot)]:[];
if(!cfg.basicRoot) {
  const heads=[...document.querySelectorAll('h1,h2,h3,h4,div,span')].filter(e=>visible(e)&&
    /^(?:\d+[、.．\s]*)?(基本信息|基础信息)$/.test(text(e))&&!e.children.length);
  for(const h of heads) {
    let p=h.parentElement;
    while(p&&p!==document.body) {
      if(p.querySelector('input,textarea,select,[role="combobox"],[role="radiogroup"]')) {roots.push(p);break;}
      p=p.parentElement;
    }
  }
}
roots=roots.filter(visible);
if(!roots.length) throw Error('未识别基本信息区域，请配置 selectors.basicRoot');
const result=[],seen=new Set();
for(const root of roots) {
 const rows=[...root.querySelectorAll(cfg.fieldRows)];
 // Unwrapped controls (e.g. title/upload) also belong to basic information.
 for(const control of root.querySelectorAll('input,textarea,select,[role="combobox"],[role="radiogroup"]')) {
   if(!rows.some(row=>row.contains(control))) {
     const label=control.id?root.querySelector('label[for="'+CSS.escape(control.id)+'"]'):null;
     rows.push(label?.parentElement||control.parentElement);
   }
 }
 for(const row of rows) {
   if(!visible(row)) continue;
   const controls=[...row.querySelectorAll('input:not([type="hidden"]),textarea,select,[role="combobox"],[role="radiogroup"]')].filter(c=>!c.querySelector('input,textarea,select,[role="combobox"]'));
   if(!controls.length||controls.every(c=>!visible(c)&&!['file','radio','checkbox'].includes(c.type))) continue;
   if(controls.some(c=>seen.has(c))) continue;
   controls.forEach(c=>seen.add(c));
   const label=row.querySelector('.property-item-label,label,.ant-form-item-label,[class*="label"]');
   const name=(text(label)||controls[0].getAttribute('aria-label')||controls[0].placeholder||'未命名字段').replace(/^[*＊\s]+|[：:]$/g,'').trim();
   const choice=controls.some(c=>['radio','checkbox'].includes(c.type));
   const inputs=controls.filter(c=>!['radio','checkbox'].includes(c.type));
   const selected=row.querySelector('[class*="selected-value"],[class*="selection-item"],[data-testid*="select-tag"]');
   const filled=choice?controls.some(c=>c.checked):!!text(selected)||inputs.every(c=>c.type==='file'?c.files?.length:String(c.value||'').trim());
   if(filled) continue;
   const c=controls[0];
   const isSelect=c.tagName==='SELECT'||controls.some(c=>c.getAttribute('role')==='combobox'||/select|autoComplete/i.test(c.getAttribute('data-testid')||'')||c.getAttribute('aria-haspopup')==='listbox')||
      !!row.querySelector('[data-testid="beast-core-select"],[role="combobox"]');
   const kind=choice?(controls.some(c=>c.type==='checkbox')?'checkbox':'radio'):isSelect?'select':c.type==='file'?'file':/datePicker/i.test(row.innerHTML)?'date':c.tagName==='TEXTAREA'?'textarea':c.type||'text';
   const token=crypto.randomUUID();row.setAttribute('data-rpa-field',token);
   const options=choice?controls.filter(c=>['radio','checkbox'].includes(c.type)).map(c=>({text:text(c.closest('label'))||c.value,value:c.value,disabled:c.disabled})):[];
   result.push({token,name,kind,required:controls.some(c=>c.required||c.getAttribute('aria-required')==='true')||
      !!row.querySelector('[class*="required"], [class*="Required"]')||/[*＊]/.test(text(label)),
      placeholder:c.placeholder||'',disabled:controls.every(c=>c.disabled),readOnly:!isSelect&&kind!=='date'&&controls.every(c=>c.readOnly),
      searchable:isSelect&&controls.some(c=>c.tagName==='INPUT'&&!c.readOnly),
      constraints:controls.map(c=>Object.fromEntries(['min','max','maxlength','pattern','accept','multiple'].filter(k=>c.hasAttribute(k)).map(k=>[k,c.getAttribute(k)]))),options});
 }
}
return result;
"""

OPTIONS_JS = r"""
const token=arguments[0],advance=arguments[1],row=document.querySelector('[data-rpa-field="'+token+'"]');
if(!row) throw Error('字段已变化');
const native=row.querySelector('select');
if(native) return {native:true,options:[...native.options].filter(o=>o.value!==''||!/^请选择/.test(o.text)).map(o=>({text:o.text,value:o.value,disabled:o.disabled})),end:true};
const visible=e=>!!e&&!!e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden';
const control=row.querySelector('[aria-controls],[aria-owns]');
const ids=(control?.getAttribute('aria-controls')||control?.getAttribute('aria-owns')||'').split(/\s+/).filter(Boolean);
let panels=ids.map(id=>document.getElementById(id)).filter(visible);
if(!panels.length) panels=[...document.querySelectorAll('[role="listbox"],[data-testid="beast-core-select-dropdown"],[data-testid="beast-core-input-autoComplete-dropdown"]')].filter(visible);
// Associate only the one active dropdown; never merge unrelated page options.
if(panels.length!==1) return {options:[],end:false,reason:panels.length?'多个浮层，未确认归属':'未发现选项浮层'};
const panel=panels[0];
const options=[...panel.querySelectorAll('[role="option"],li')].filter(visible).filter(e=>!e.querySelector('[role="option"],li')).map(e=>({text:(e.innerText||e.textContent).trim(),value:e.getAttribute('data-value')||'',disabled:e.getAttribute('aria-disabled')==='true'||/disabled/i.test(e.className),cascade:e.getAttribute('aria-haspopup')==='true'||!!e.querySelector('[class*="arrow"]')})).filter(o=>o.text);
const scroll=[panel,...panel.querySelectorAll('*')].filter(e=>e.scrollHeight>e.clientHeight+1&&e.clientHeight>0&&/auto|scroll/.test(getComputedStyle(e).overflowY)).sort((a,b)=>b.scrollHeight-a.scrollHeight)[0];
const end=!scroll||scroll.scrollTop+scroll.clientHeight>=scroll.scrollHeight-2;
if(advance&&scroll&&!end) {scroll.scrollTop=Math.min(scroll.scrollHeight,scroll.scrollTop+Math.max(1,scroll.clientHeight*.8));scroll.dispatchEvent(new Event('scroll',{bubbles:true}));}
return {options,end,reason:options.some(o=>o.cascade)?'级联选项，子级依赖父级选择':''};
"""


class ConsoleRuntime:
    def log(self, event, message, step, **fields):
        print(json.dumps({"event": event, "message": message, "step": step, **fields}, ensure_ascii=False), flush=True)


def fetch_validation_product(product_id, session=None):
    """读取与上架流程相同的商品信息，首页验证不需要图片。"""
    def read(client):
        response = client.get("http://app-gateway-v3.internal.jianke.com/details/api/app/mainData/" + product_id, timeout=(10, 30))
        response.raise_for_status()
        data = response.json()
        payload = data.get("mainData", data) if isinstance(data, dict) else None
        product = payload.get("product") if isinstance(payload, dict) else None
        if not isinstance(product, dict):
            raise FlowError("PRODUCT_DATA_INVALID", f"参考商品 {product_id} 接口缺少 product")
        if text(product.get("productCode")) != product_id:
            raise FlowError("PRODUCT_DATA_INVALID", f"参考商品 {product_id} 接口商品 ID 不匹配")
        if product.get("drug") or product.get("isRX") or product.get("isOTC"):
            raise FlowError("NON_DRUG_REQUIRED", f"参考商品 {product_id} 接口标记为药品")
        return product
    if session is not None:
        return read(session)
    with requests.Session() as client:
        return read(client)


class FieldCollector:
    def __init__(self, page, config):
        self.page, self.config = page, config
        self.selectors = {**DEFAULT_SELECTORS, **config.get("selectors", {})}
        self.flow = PddPage(page, ConsoleRuntime(), timeout=config.get("timeoutSeconds", 30),
                            selectors=config.get("selectors"), action_delay_min=1, action_delay_max=1)
        self.settle = float(config.get("settleSeconds", 1))
        self._selected_path = []
        self._validation_products = {}

    def pause(self):
        time.sleep(self.settle)

    def tree(self):
        return self.page.run_js(TREE_JS, self.selectors)

    def stable_tree(self):
        previous, since = None, time.monotonic()

        def ready():
            nonlocal previous, since
            try:
                tree = self.tree()
                key = [[(e["name"], e["disabled"]) for e in col] for col in tree]
                if not tree or not any(tree) or key != previous:
                    previous, since = key, time.monotonic()
                    return False
                return tree if time.monotonic() - since >= self.settle else False
            except Exception:
                return False
        return self.flow.wait(ready, "类目树未稳定加载，请检查登录和类目选择器")

    def open_path(self, path):
        # DFS visits one prefix at a time. Reopening here used to discard each
        # expansion (including the selected second level) and replay the root.
        if not self.flow.visible("categoryPanel"):
            self.page.run_js("window.onbeforeunload = null")
            self.page.get(CATEGORY_URL)
            self._selected_path = []
        tree = self.stable_tree()
        shared = 0
        for selected, wanted in zip(self._selected_path, path):
            if selected != wanted:
                break
            shared += 1
        for depth in range(shared, len(path)):
            name = path[depth]
            if depth >= len(tree):
                raise FlowError("PAGE_LAYOUT_CHANGED", f"类目层级缺失：{name}")
            matches = [e for e in tree[depth] if e["name"] == name]
            if len(matches) != 1 or matches[0]["disabled"]:
                raise FlowError("PAGE_LAYOUT_CHANGED", f"类目不唯一或不可用：{name}")
            token = matches[0]["token"]
            self.flow._click_element(self.page.ele(f'css:[data-rpa-category="{token}"]'), name)
            self._selected_path = self._selected_path[:depth] + [name]
            tree = self.stable_tree()
        return tree

    def categories(self):
        tree = self.open_path([])
        roots = self.config.get("roots", [])
        selected = [e for e in tree[0] if e["name"] in roots] if roots else [e for e in tree[0] if any(w in e["name"] for w in ("器械", "食品"))]
        if not selected or (roots and set(roots) != {e["name"] for e in selected}):
            raise FlowError("CATEGORY_NOT_FOUND", "未找到全部目标一级类目，请核对 roots 和店铺权限")
        pending = [[e["name"]] for e in reversed(selected)]
        while pending:
            path = pending.pop()
            tree = self.open_path(path)
            children = tree[len(path)] if len(tree) > len(path) else []
            if children:
                pending.extend(path + [e["name"]] for e in reversed(children))
            else:
                yield path

    def validation_defaults(self, path):
        root = path[0]
        family = "device" if "器械" in root else "food" if "食品" in root else None
        defaults = {}
        overrides = {key: text(value) for key, value in self.config.get("categoryDefaults", {}).get(" > ".join(path), {}).items() if text(value)}
        needs_reference = family and (not overrides.get("brand") or not overrides.get("approvalNumber"))
        if needs_reference:
            product_id = VALIDATION_PRODUCTS[family]
            if product_id not in self._validation_products:
                self._validation_products[product_id] = fetch_validation_product(product_id)
                self.flow.runtime.log("validation.product_loaded", "分类页参考商品信息已读取", "category", productId=product_id, family=family)
            product = self._validation_products[product_id]
            defaults = {"brand": text(product.get("brandName")),
                        "approvalNumber": text(product.get("approvalNumber")) or text(product.get("approverNumber"))}
        defaults.update(overrides)
        if family and not defaults.get("brand"):
            raise FlowError("PRODUCT_DATA_INVALID", f"参考商品 {VALIDATION_PRODUCTS[family]} 缺少品牌")
        if family == "device" and not defaults.get("approvalNumber"):
            raise FlowError("PRODUCT_DATA_INVALID", "器械参考商品 896138 缺少注册证号")
        return family, defaults

    def enter_form(self, path):
        self.open_path(path)
        family, defaults = self.validation_defaults(path)
        if family == "device" or (not family and defaults.get("approvalNumber")):
            self.flow.standard_product(defaults["approvalNumber"])
        if defaults.get("brand"):
            self.flow.brand(defaults["brand"])
        if defaults.get("nutritionType"):
            self.flow._select_property_option("营养食品类型", defaults["nutritionType"])
        elif self.flow._needs_nutrition_type(path[0]):
            self.flow.nutrition_type()
        def entry_ready():
            # Brand/nutrition changes can mount or replace the required field
            # after the first lookup. Reacquire it on every entry-readiness poll.
            if family == "food":
                self.flow.health_approval(defaults.get("approvalNumber"))
            return self.flow.ready("next")
        try:
            self.flow.wait(entry_ready, "参考品牌/标品及保健品批准文号处理后，详情入口仍不可用")
        except FlowError as exc:
            if exc.code != "PAGE_TIMEOUT" or str(exc) == "保健品批准文号输入回读失败":
                raise
            raise FlowError("CATEGORY_BLOCKED", str(exc)) from exc
        self.flow.click("next")
        self.flow.wait(lambda: self.page.ele(self.flow.selectors["title"], timeout=.1), "商品详情页未出现")
        self.pause()

    def options(self, field):
        if field["kind"] != "select":
            return field.get("options", []), "COMPLETE", ""
        token = field["token"]
        row = self.page.ele(f'css:[data-rpa-field="{token}"]')
        snapshot = self.page.run_js(OPTIONS_JS, token)
        if snapshot.get("native"):
            note = "控件禁用且没有选项，可能依赖其他字段" if field.get("disabled") and not snapshot["options"] else ""
            return snapshot["options"], "PARTIAL" if note else "COMPLETE", note
        if field.get("disabled"):
            return [], "PARTIAL", "控件禁用，可能依赖其他字段"
        control = row.ele('css:input, [role="combobox"]', timeout=.1)
        if not control:
            return [], "PARTIAL", "下拉入口未识别"
        self.flow._click_element(control, field["name"])
        options, seen, reason, ended = [], set(), "", False
        try:
            for attempt in range(int(self.config.get("maxOptionScrolls", 200))):
                self.pause()
                snapshot = self.page.run_js(OPTIONS_JS, token)
                current_reason = snapshot.get("reason", "")
                if current_reason and (snapshot["options"] or attempt >= 2):
                    reason = reason or current_reason
                if not snapshot["options"] and current_reason and attempt >= 2:
                    break
                for option in snapshot["options"]:
                    key = (option.get("value", ""), option["text"])
                    if key not in seen:
                        seen.add(key)
                        options.append(option)
                if snapshot["end"]:
                    # Re-read once to catch delayed virtual-list/pagination updates.
                    self.pause()
                    check = self.page.run_js(OPTIONS_JS, token)
                    if check == snapshot:
                        ended = True
                        break
                else:
                    self.page.run_js(OPTIONS_JS, token, True)
            if not ended:
                reason = reason or "滚动达到上限或选项尚未稳定"
            if not options:
                reason = reason or "列表为空或需要搜索关键词"
        finally:
            from DrissionPage.common import Keys
            self.page.actions.key_down(Keys.ESCAPE).key_up(Keys.ESCAPE)
        if field.get("searchable") or "搜索" in field.get("placeholder", ""):
            reason = reason or "搜索型下拉仅采集未输入关键词时可见选项"
        return options, "PARTIAL" if reason else "COMPLETE", reason

    def fields(self):
        fields = self.page.run_js(FIELDS_JS, self.selectors)
        if not fields:
            raise FlowError("PAGE_LAYOUT_CHANGED", "基本信息区域没有可识别空白字段，请人工核对")
        for index, field in enumerate(fields, 1):
            field["fieldId"] = index
            try:
                field["options"], field["optionsStatus"], field["optionsNote"] = self.options(field)
            except Exception as exc:
                field.update(optionsStatus="PARTIAL", optionsNote=f"选项采集失败：{exc}")
            field.pop("token", None)
        return fields


def save_json(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def export_excel(records, path, run_status=""):
    """应用运行时导出；每个选项单独一行，所有远端文本强制写成字符串。"""
    book = Workbook()
    book.remove(book.active)
    fields = book.create_sheet("空白基础字段")
    fields.append(["类目路径", "字段序号", "字段名", "必填", "控件类型", "提示", "可编辑", "限制", "选项数", "options状态", "说明", "页面地址", "采集时间"])
    options = book.create_sheet("下拉选项")
    options.append(["类目路径", "字段序号", "字段名", "选项序号", "选项文本", "选项值", "禁用"])
    status = book.create_sheet("采集状态")
    status.append(["类目路径", "状态", "空白字段数", "说明", "采集时间"])
    for record in records:
        category = " > ".join(record["path"])
        status.append([category, record["status"], len(record.get("fields", [])), record.get("message", ""), record["collectedAt"]])
        for f in record.get("fields", []):
            fields.append([category, f["fieldId"], f["name"], "是" if f["required"] else "否", f["kind"], f.get("placeholder", ""),
                           "否" if f.get("disabled") or f.get("readOnly") else "是", json.dumps(f.get("constraints", []), ensure_ascii=False), len(f["options"]),
                           f["optionsStatus"], f["optionsNote"], record.get("url", ""), record["collectedAt"]])
            for i, option in enumerate(f["options"], 1):
                options.append([category, f["fieldId"], f["name"], i, option["text"], option.get("value", ""), "是" if option.get("disabled") else "否"])
    if run_status:
        status.append(["全部目标类目", "INCOMPLETE", "", run_status, datetime.now(timezone.utc).isoformat()])
    for sheet in book:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        sheet.row_dimensions[1].height = 28
        for cell in sheet[1]:
            cell.fill = PatternFill("solid", fgColor="17365D")
            cell.font = Font(color="FFFFFF", bold=True)
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                if isinstance(cell.value, str):
                    if len(cell.value) > 32767:
                        raise ValueError("Excel 单元格文本超过上限，完整数据已保存在 JSON")
                    cell.data_type = "s"  # Preserve =,+,-,@ as literal site data.
                cell.alignment = Alignment(vertical="top", wrap_text=True)
        for col in sheet.columns:
            letter = col[0].column_letter
            sheet.column_dimensions[letter].width = 60 if letter == "A" else 24
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.stem + ".tmp.xlsx")
    book.save(temp)
    temp.replace(path)


def collect(page, config, output):
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    checkpoint = output.with_suffix(".json")
    scope = {key: config.get(key) for key in ("roots", "selectors", "categoryDefaults")}
    scope["profileDir"] = config.get("browser", {}).get("profileDir")
    previous = json.loads(checkpoint.read_text(encoding="utf-8")) if checkpoint.exists() else {}
    if previous and previous.get("scope") != scope:
        raise ValueError("检查点采集配置不同，请更换 outputPath")
    records = {tuple(r["path"]): r for r in previous.get("records", [])}
    collector = FieldCollector(page, config)
    complete, attempted, traversal_finished, stop_message = True, 0, False, ""

    def persist(message=None):
        nonlocal stop_message
        if message is not None:
            stop_message = message
        done = complete and traversal_finished
        save_json(checkpoint, {"scope": scope, "complete": done, "message": stop_message, "records": list(records.values())})
        export_excel(list(records.values()), output, "" if done else stop_message or "存在未完成类目或选项，详见逐类目状态")

    try:
        for path in collector.categories():
            key = tuple(path)
            if records.get(key, {}).get("status") == "SUCCEEDED":
                continue
            if config.get("limit") and attempted >= config["limit"]:
                complete = False
                persist("LIMIT_REACHED")
                break
            attempted += 1
            record = {"path": path, "collectedAt": datetime.now(timezone.utc).isoformat(), "fields": []}
            try:
                collector.enter_form(path)
                record["url"] = page.url
                record["fields"] = collector.fields()
                partial = any(f["optionsStatus"] == "PARTIAL" for f in record["fields"])
                record["status"] = "PARTIAL" if partial else "SUCCEEDED"
            except Exception as exc:
                record.update(status="BLOCKED" if getattr(exc, "code", "") == "CATEGORY_BLOCKED" else "FAILED", message=str(exc))
            records[key] = record
            print(json.dumps({"path": path, "status": record["status"], "fieldCount": len(record["fields"]),
                              "message": record.get("message", "")}, ensure_ascii=False), flush=True)
            persist()
        else:
            traversal_finished = True
    except BaseException as exc:
        complete = False
        persist(str(exc))
        raise
    complete = complete and traversal_finished and bool(records) and all(r["status"] == "SUCCEEDED" for r in records.values())
    persist()
    return 0 if complete else 1


def wait_for_login(page, timeout):
    """在本次浏览器会话内等待登录，回到分类页后自动继续。"""
    page.get(CATEGORY_URL)
    deadline = time.monotonic() + timeout
    forwarded = set()
    print("浏览器已打开；如需登录，请在浏览器完成，登录后自动开始采集。", flush=True)
    while time.monotonic() < deadline:
        try:
            panel = page.ele('css:.move-cate-container', timeout=.2)
            if panel and panel.states.is_displayed:
                return
            url = page.url
            parsed = urlparse(url)
            # 登录后可能停留商家首页，而不是自动返回原分类页。
            if (parsed.hostname == "mms.pinduoduo.com" and parsed.path != "/goods/category"
                    and not any(word in parsed.path.lower() for word in ("login", "passport", "verify", "captcha"))
                    and url not in forwarded):
                forwarded.add(url)
                page.get(CATEGORY_URL)
        except Exception:
            # 登录重定向会替换页面上下文，下次轮询重新获取。
            pass
        time.sleep(.5)
    raise FlowError("LOGIN_TIMEOUT", "等待登录或分类页面超时，请重新运行脚本")


def main():
    from rpa_sdk import browser, log
    log.configure(process_code="pdd-category-fields")
    config = deepcopy(CONFIG)
    validate_config(config)
    browser_config = dict(config.get("browser", {}))
    for key in ("profileDir", "executablePath"):
        if browser_config.get(key):
            browser_config[key] = str((PROCESS_ROOT / browser_config[key]).resolve())
    browser_config.setdefault("profileDir", str(PROCESS_ROOT / "field-collector-profile"))
    config["browser"] = browser_config
    output = (PROCESS_ROOT / config["outputPath"]).resolve()
    print(f"Excel 输出位置：{output}", flush=True)
    with browser.open(browser_config) as session:
        wait_for_login(session.page, config["loginTimeoutSeconds"])
        return collect(session.page, config, output)


def validate_config(config):
    if not isinstance(config, dict):
        raise ValueError("采集参数须为 JSON 对象")
    for key in ("limit", "maxOptionScrolls"):
        value = config.get(key)
        if value is not None and (type(value) is not int or value < 1):
            raise ValueError(f"{key} 须为正整数")
    for key, default in (("settleSeconds", 1), ("timeoutSeconds", 30), ("loginTimeoutSeconds", 600)):
        value = config.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{key} 须为正数")
    roots = config.get("roots", [])
    if not isinstance(roots, list) or any(not isinstance(r, str) or not r.strip() for r in roots):
        raise ValueError("roots 须为一级类目名称数组")
    for key in ("browser", "selectors", "categoryDefaults"):
        if not isinstance(config.get(key, {}), dict):
            raise ValueError(f"{key} 须为对象")


if __name__ == "__main__":
    raise SystemExit(main())

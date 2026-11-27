# -*- coding: utf-8 -*-
"""健康极致发品页面对象（DrissionPage 原生交互）。

与 Selenium 版（src/jd_health_create）行为一致，交互方式换成 DrissionPage：
  - 点击走 CDP 真实事件（JD 自研组件不认 JS 合成的 click/mousedown）；
  - 输入走逐字符 input()（受控组件能收到），失败再用原生 setter + 事件兜底；
  - 每次输入都回读 value，不生效就记警告并由调用方决定是否失败。

步骤划分沿用原流程：
  1-3 药品标品库查询 → 行内建品
  4   建品页填价/库存 → 提交建品
  5   回商品列表 → 切「已下架」→ 等 10 秒 + 刷新两次 → 第一行「修改商品」
  6   编辑页填 搜索关键词 + 货号
  7   销售属性规格 → SKU 详情 → 发货时效/运费模板 → 保存
"""
from __future__ import annotations

import base64
import json
import os
import random
import re
import time

import requests

from modules.selectors import (BOX_COUNT_JS, BUILD_JS, BUTTON_JS, CHECKBOX_JS,
                          CLEAR_MARKS, CLEAR_MARKS_JS, CLOSE_BUTTON_JS,
                          COL_FIELD_JS, DROPDOWN_JS,
                          DROPDOWN_OPEN_JS, DUMP_JS, ERRORS_JS, FIELD_JS,
                          ERROR_WATCH_READ_JS, ERROR_WATCH_START_JS,
                          HOME_URL, HUOHAO_JS, KEYWORD_JS, KIND_JS,
                          LIST_NAME_INPUT_JS, LIST_PICK_EMPTY_HUOHAO_JS,
                       PRODUCT_DATA_API_URL, PRODUCT_LIST_URL,
                       PRODUCT_TAG_API_URL, PUBLISH_ERRORS_JS, QUERY_JS, RESULT_ROW_JS, RX_LIMIT_JS,
                       SAVE_SUCCESS_JS, SCROLL_JS, SEARCH_ROWS_JS, PAGINATION_JS,
                          SELECT_OPTION_JS, SET_VALUE_JS, SHOP_NAME_LOC,
                          SNAPSHOT_JS, SPEC_DELETE_JS, SPEC_INPUT_JS, SPEC_STATE_JS,
                          STD_LIB_URL, STD_SEARCH_FIELD_JS, STD_SEARCH_CHECK_JS,
                          SKU_CELL_JS, SKU_INVENTORY_BTN_JS, AFTER_STOCK_JS,
                          TABLE_CELL_JS, TAB_JS, TITLE_JS,
                          ROW_JS, STD_RESULT_ROW_JS)

_CLEAR = CLEAR_MARKS_JS.replace("__MARKS__", json.dumps(list(CLEAR_MARKS)))

from modules.catalog import FlowError


def clean(value) -> str:
    """Excel 单元格 → 干净字符串（NaN/None 一律空串）。"""
    text = "" if value is None else str(value).strip()
    return "" if text.lower() in {"nan", "none", "null"} else text


def fetch_product_detail(product_id) -> dict:
    """从商品主数据接口读取处方属性、批准文号等信息。"""
    response = requests.get(PRODUCT_DATA_API_URL + str(product_id), timeout=15)
    response.raise_for_status()
    data = response.json()
    if isinstance(data, dict) and isinstance(data.get("mainData"), dict):
        return data["mainData"]
    return data if isinstance(data, dict) else {}


def product_tag_from_detail(detail) -> str:
    """兼容 productTag 在根级或 product 节点下的商品详情响应。"""
    data = detail or {}
    tag = data.get("productTag") or (data.get("product") or {}).get("productTag") or ""
    return str(tag).strip()


def fetch_product_tag(product_id) -> str:
    """取 service-gateway 商品接口的 productTag（空格分隔的搜索关键词）。"""
    username = os.getenv("BANNED_CHANNEL_USERNAME", "mall_app")
    password = os.getenv("BANNED_CHANNEL_PASSWORD", "JKapp.123")
    credential = base64.b64encode(f"{username}:{password}".encode()).decode()
    response = requests.get(PRODUCT_TAG_API_URL + str(product_id),
                            headers={"Authorization": f"Basic {credential}"},
                            timeout=15)
    response.raise_for_status()
    tag = (response.json() or {}).get("productTag")
    return str(tag).strip() if tag else ""


class HealthPage:
    def __init__(self, page, logger, timeout=40, max_spec_num=1):
        self.browser = page                 # ChromiumPage（浏览器级，用于切标签页）
        self.page = page                    # 当前操作的标签页
        self.log = logger
        self.timeout = timeout
        self.max_spec_num = max_spec_num    # Excel 里的最大规格组号
        self.search_results = []            # 最近一次标品库查询跨页采集的全部结果行
        self._product_details = {}          # 商品详情接口缓存：同一商品整行只请求一次
        self._error_watch_step = ""         # 当前错误监听所属步骤
        self._error_watch_logged = set()    # 已写日志的错误，避免轮询时重复打印
        self._dirty_page = False            # 上一条商品是否留下弹窗/页面污染
        self.rx_limit = None                # 当前商品标品设置的药品处方限量
        self._current_product_id = ""       # 当前行商品ID，用于复用商品详情缓存
        self._rx_query_approval = ""        # 建品阶段确认过的带处方后缀批准文号

    # ------------------------------------------------------------ 基础设施
    def reset_product_context(self, product_id):
        """每条商品开始时重置行级上下文，避免跨商品串用。"""
        self._current_product_id = str(product_id or "").strip()
        self._rx_query_approval = ""
        self.rx_limit = None

    def _query_approval(self, approval):
        """仅当建品阶段确认过处方后缀时，选择标品才使用该后缀。"""
        return self._rx_query_approval or str(approval or "").strip()

    def sleep(self, min_seconds=1, max_seconds=3):
        time.sleep(random.uniform(min_seconds, max_seconds))

    def _js(self, tpl, **kw):
        """执行定位 JS：先把上轮标记清掉，再取返回值（run_js 直接拿 dict）。"""
        script = tpl
        for key, value in kw.items():
            script = script.replace("__%s__" % key.upper(), json.dumps(value))
        try:
            self.page.run_js(_CLEAR)
            result = self.page.run_js(script)
        except Exception as exc:                       # DrissionPage 的 JS 运行时错误
            return {"state": "js-error", "err": str(exc)[:200]}
        return result if isinstance(result, dict) else {"state": "raw", "raw": str(result)[:200]}

    def _js_keep(self, tpl, **kw):
        """执行 JS 但**不清**标记：给依赖已有标记的脚本（如 SET_VALUE_JS）用。"""
        script = tpl
        for key, value in kw.items():
            script = script.replace("__%s__" % key.upper(), json.dumps(value))
        try:
            result = self.page.run_js(script)
        except Exception as exc:
            return {"state": "js-error", "err": str(exc)[:200]}
        return result if isinstance(result, dict) else {"state": "raw", "raw": str(result)[:200]}

    def _marked(self, attr, value):
        """按自定义标记取元素句柄（找不到返回 NoneElement，可直接判空）。"""
        return self.page.ele('css:[data-rpa-%s="%s"]' % (attr, value), timeout=2)

    def _click_mark(self, attr, value):
        """真实点击标记元素；被遮挡时降级 JS 点击，元素失效则交给调用方重试。

        页面一刷新，之前拿到的句柄就废了，DrissionPage 会抛 ElementLostError
        （Selenium 里叫 StaleElementReference）。这里统一吞掉并返回 False，
        让调用方重新定位再点——不能让它把整条商品流程打断。
        """
        element = self._marked(attr, value)
        if not element:
            return False
        try:
            if element.click() is False:
                return element.click(by_js=True) is not False
            return True
        except Exception as exc:                       # ElementLostError / ElementNotFoundError …
            self.log.warning("click.lost", f"点击标记[{attr}] 失败：{type(exc).__name__}")
            return False

    def _input_mark(self, label, value, exact=True):
        """向标记输入框写入并回读校验；吞输入时用原生 setter 兜底。"""
        element = self._marked("field", label)
        if not element:
            return False
        wanted = str(value)
        try:
            element.input(wanted, clear=True)
            element.run_js("this.blur()")
        except Exception:
            pass
        time.sleep(0.2)
        try:
            actual = str(element.value or "")
        except Exception:                              # 句柄失效：让调用方重新定位
            return False
        if wanted not in actual:
            self._js_keep(SET_VALUE_JS, value=wanted)
            time.sleep(0.2)
            actual = str(element.value or "")
        if exact:
            ok = wanted.replace(" ", "") in actual.replace(" ", "")
        else:
            ok = actual.strip() != ""
        if not ok:
            self.log.warning("form.fill_mismatch", f"{label} 写入未生效",
                             field=label, expected=wanted, actual=actual[:40])
        return ok

    def _locate(self, tpl, attempts=None, wait=0.5, **kw):
        """轮询定位（页面区块懒渲染/晚渲染）：拿到 ok 就返回。

        默认次数由 timeout 折算（40s → 20 次 × 0.5s ≈ 10s），
        避免单次定位卡满整个超时。
        """
        attempts = max(6, int(self.timeout / 2)) if attempts is None else attempts
        result = None
        for _ in range(attempts):
            result = self._js(tpl, **kw)
            if result.get("state") == "ok":
                return result
            time.sleep(wait)
        return result or {"state": "empty"}

    def _kind(self):
        return self._js(KIND_JS).get("kind", "none")

    def _snapshot(self):
        self.page.run_js(SNAPSHOT_JS)

    def _wait_dialog_closed(self, timeout=6):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._kind() in ("none", "other"):
                return True
            time.sleep(0.5)
        return False

    def _ensure_no_dialog(self, tag):
        """有残留弹框就点 取消/关闭 —— 残留弹框会遮住下一个规格的输入框。"""
        for attempt in range(3):
            if self._kind() in ("none", "other"):
                if attempt:
                    self.log.info("dialog.closed", f"[{tag}] 残留弹框已关闭")
                return True
            self.log.warning("dialog.stuck", f"[{tag}] 有残留弹框，尝试关闭")
            if not (self._click_button("取消") or self._click_button("关闭")):
                break
            self.sleep(1, 1.5)
        if self._kind() not in ("none", "other"):
            self.log.warning("dialog.stuck", f"[{tag}] 弹框未能关闭")
            return False
        return True

    def _close_std_setting_dialog(self, tag):
        """处方限量跳过时直接点抽屉底部「关闭」，不误点「修改」。"""
        if self._kind() in ("none", "other"):
            return True

        result = self._locate(CLOSE_BUTTON_JS, attempts=5, wait=0.4)
        if result.get("state") == "ok" and self._click_mark("btn", "关闭"):
            if self._wait_dialog_closed(4):
                return True

        if self._click_button("关闭", attempts=2) and self._wait_dialog_closed(3):
            return True

        return self._ensure_no_dialog(tag)

    def _check_rx_limit_rejection(self, guige, count_text, enforce, hint="", actual=""):
        """写入失败时确认是否处方限量导致；是则关闭弹框并返回跳过结果。"""
        limit = self._rx_limit(force=True)
        if limit is None:
            limit = self._rx_limit_from_text(hint)
        if (not enforce or limit is None or not count_text.isdigit()
                or int(count_text) <= limit):
            return None

        reason = f"药品处方限量最多{limit}盒装"
        self.log.warning(
            "rx.spec_skipped",
            "件数被处方限量拒绝，关闭弹框并跳过该规格",
            requested=count_text,
            actual=actual,
            limit=limit,
            hint=str(hint)[:100],
        )
        self._dump("标品设置-处方限量拒绝")
        self._close_std_setting_dialog(f"规格{guige}-处方限量跳过")
        return {"applied": False, "count": count_text,
                "limit": limit, "reason": reason}

    def _dump(self, tag):
        result = self._js(DUMP_JS)
        self.log.info("page.dump", f"[{tag}] {json.dumps(result, ensure_ascii=False)[:900]}")

    def _errors(self, tag="错误提示"):
        result = self._js(ERRORS_JS)
        if result.get("msgs"):
            self.log.info("page.errors", f"[{tag}] {json.dumps(result, ensure_ascii=False)[:600]}")

    def _rx_limit(self, force=False):
        """读取当前标品设置弹框的药品处方限量。

        京东是在件数写入被拒后才展示这条提示，所以失败时必须 force 重读。
        """
        if self.rx_limit is not None and not force:
            return self.rx_limit
        result = self._locate(RX_LIMIT_JS, attempts=2, wait=0.2)
        if result.get("state") != "ok":
            return None
        self.rx_limit = int(result["limit"])
        self.log.info("rx.limit", "读取到药品处方限量",
                      limit=self.rx_limit, hint=result.get("hint", ""))
        return self.rx_limit

    @staticmethod
    def _rx_limit_from_text(value):
        match = re.search(r"最多创建\s*(\d+)\s*(?:盒|瓶|袋|板)?装?商品?", str(value or ""))
        return int(match.group(1)) if match else None

    def _product_detail(self, product_id):
        product_id = str(product_id or "").strip()
        if product_id not in self._product_details:
            self._product_details[product_id] = fetch_product_detail(product_id)
        return self._product_details[product_id]

    @staticmethod
    def _truthy_flag(value):
        return value is True or str(value or "").strip().lower() in {"true", "1", "yes"}

    @classmethod
    def _approval_rx_marker(cls, detail):
        data = detail or {}
        product = (data.get("product")
                   or (data.get("data") or {}).get("product")
                   or data)
        content = " ".join(
            str(product.get(key) or "")
            for key in ("prescriptionTypeContent", "prescriptionTypeName")
        )
        if "非处方" in content or cls._truthy_flag(product.get("isOTC")):
            return "(非处方)"
        if "处方" in content or cls._truthy_flag(product.get("isRX")):
            return "(处方)"
        return ""

    @staticmethod
    def _approval_with_marker(approval, marker):
        approval = str(approval or "").strip()
        if not approval or marker not in ("(处方)", "(非处方)") or "(" in approval:
            return approval
        return approval + marker

    def _begin_error_watch(self, step):
        """点击前启动短提示监听，清空上一步缓存。"""
        self._error_watch_step = step
        self._error_watch_logged.clear()
        result = self._js(ERROR_WATCH_START_JS, step=step)
        if result.get("state") != "ok":
            self.log.warning("error_watch.start_failed",
                             f"[{step}] 错误提示监听未成功启动",
                             info=json.dumps(result, ensure_ascii=False)[:300])

    def _read_error_watch(self):
        """读取本次操作捕获到的平台错误；同一条只记一次日志。"""
        result = self._js(ERROR_WATCH_READ_JS)
        if result.get("state") != "ok":
            return []

        errors = result.get("errors") or []
        for item in errors:
            key = (
                str(item.get("step") or ""),
                str(item.get("errorPath") or ""),
                str(item.get("errorMsg") or item.get("raw") or ""),
            )
            if key in self._error_watch_logged:
                continue
            self._error_watch_logged.add(key)
            self.log.info(
                "platform.error_captured",
                f"[{item.get('step') or self._error_watch_step}] "
                f"{item.get('errorPath') or '-'}: "
                f"{item.get('errorMsg') or item.get('raw') or ''}",
            )
        return errors

    @staticmethod
    def _format_platform_errors(errors):
        parts = []
        for item in errors or []:
            msg = str(item.get("errorMsg") or item.get("raw") or "").strip()
            path = str(item.get("errorPath") or "").strip()
            if msg:
                parts.append(f"[{path}] {msg}" if path else msg)
        return "；".join(dict.fromkeys(parts))[:500]

    def _raise_platform_error(self, code, errors, prefix):
        detail = self._format_platform_errors(errors)
        if not detail:
            return
        step = ""
        if errors:
            step = str(errors[0].get("step") or self._error_watch_step or "")
        where = f"({step})" if step else ""
        raise FlowError(code, f"{prefix}{where}: {detail}")

    # ------------------------------------------------------------ 通用动作
    def _fill_field(self, label, value, exact=True):
        """按标签文字定位输入框并填写（弹框内优先，其次全页）。"""
        result = self._locate(FIELD_JS, label=label)
        if result.get("state") != "ok":
            # 字段可能在页面下方懒渲染：滚一屏再找一轮
            self._js(SCROLL_JS, text=label)
            time.sleep(0.8)
            result = self._locate(FIELD_JS, label=label)
        if result.get("state") != "ok":
            self.log.warning("field.miss", f"输入框[{label}] 定位失败",
                             info=json.dumps(result, ensure_ascii=False)[:300])
            return False
        if not self._input_mark(label, value, exact=exact):
            return False
        self.log.info("field.filled", f"已填 {label}", field=label,
                      value=str(value)[:40], via=result.get("via"))
        return True

    def _fill_std_search_field(self, label, value):
        """标品库按表单和固定 ID 定位，操作同一元素并严格回读。"""
        result = self._locate(STD_SEARCH_FIELD_JS, label=label)
        if result.get("state") != "ok":
            self.log.warning("std.field_miss", f"查询框[{label}] 定位失败", info=result)
            return False
        element = self._marked("field", label)
        if not element:
            return False
        wanted = str(value)
        try:
            element.run_js("this.scrollIntoView({block:'center',inline:'nearest'});")
            try:
                element.input(wanted, clear=True)
                element.run_js("this.blur()")
            except Exception:
                pass
            time.sleep(0.2)
            if str(element.value or "") != wanted:
                self._js_keep(SET_VALUE_JS, value=wanted)
                time.sleep(0.2)
            actual = str(element.value or "")
        except Exception as exc:
            self.log.warning("std.field_failed", f"查询框[{label}] 填写失败", error=str(exc)[:200])
            return False
        if actual != wanted:
            self.log.warning("std.field_mismatch", f"查询框[{label}] 写入未生效",
                             expected=wanted, actual=actual)
            return False
        self.log.info("std.field_filled", f"已填查询框 {label}", field=label,
                      id=result.get("id"), value=wanted)
        return True

    def _check_std_search_fields(self, expected):
        script = STD_SEARCH_CHECK_JS.replace("__EXPECTED__", json.dumps(expected, ensure_ascii=False))
        try:
            result = self.page.run_js(script)
        except Exception as exc:
            result = {"state": "js-error", "err": str(exc)[:200]}
        if not isinstance(result, dict):
            result = {"state": "raw", "raw": str(result)[:200]}
        if result.get("state") != "ok":
            self.log.warning("std.form_mismatch", "查询条件回读校验失败", info=result)
            raise FlowError("STD_FORM_MISMATCH", "查询条件回读不一致: "
                            + json.dumps(result, ensure_ascii=False)[:500])

    def _fill_col(self, label, value):
        """按「表格列头 → 同列数据行」定位输入框（件数这类没有 label 的字段）。"""
        result = self._locate(COL_FIELD_JS, label=label)
        if result.get("state") != "ok":
            self.log.warning("field.miss", f"列定位[{label}] 失败",
                             info=json.dumps(result, ensure_ascii=False)[:300])
            return False
        if not self._input_mark(label, value):
            return False
        self.log.info("field.filled", f"已填 {label}", field=label,
                      value=str(value)[:30], col=result.get("col"))
        return True

    def _click_button(self, text, attempts=4):
        """按文字点按钮（弹框内优先，其次全页）。"""
        result = self._locate(BUTTON_JS, attempts=attempts, text=text)
        if result.get("state") != "ok":
            self.log.warning("button.miss", f"按钮[{text}] 定位失败",
                             info=json.dumps(result, ensure_ascii=False)[:300])
            return False
        if not self._click_mark("btn", text):
            self.log.warning("button.click_failed", f"按钮[{text}] 点击失败")
            return False
        self.log.info("button.clicked", f"已点 {text}", button=text)
        return True

    def _click_button_scrolled(self, text, timeout=20):
        """边滚边点：按钮在长页面下方且懒渲染，不滚过去 DOM 里根本没有。

        编辑页的 SKU 表（含「其他信息」按钮）就在页面很下面，直接找会得到
        notfound（实测 dlgBtns 为空、全页也匹配不到）。
        """
        result = None
        scrolled = None
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = self._js(BUTTON_JS, text=text)
            if result.get("state") == "ok":
                if not self._click_mark("btn", text):
                    self.log.warning("button.click_failed", f"按钮[{text}] 点击失败")
                    return False
                self.log.info("button.clicked", f"已点 {text}", button=text)
                return True
            # 滚一屏，把懒渲染的区块逼出来（滚动信息留着，失败时打出来）
            scrolled = self._js(SCROLL_JS, text=text)
            # 滚动时按文字找到了目标：直接点它，不必再靠精确匹配找一遍
            if scrolled.get("state") == "found" and self._click_mark("doc", "1"):
                self.log.info("button.clicked", f"已点 {text}", button=text,
                              byScroll=scrolled.get("text"))
                return True
            time.sleep(0.6)
        self.log.warning("button.miss", f"按钮[{text}] 滚动后仍未找到",
                         info=json.dumps(result, ensure_ascii=False)[:400],
                         scroll=json.dumps(scrolled, ensure_ascii=False)[:300])
        return False

    def _click_tab(self, label):
        # 页面刷新后第一次点击常因句柄失效失败，重新定位再点
        for _ in range(3):
            result = self._locate(TAB_JS, label=label)
            if result.get("state") != "ok":
                continue
            # 标记值是 JS 里写死的 '1'，不是页签文字
            if self._click_mark("tab", "1"):
                self.log.info("tab.clicked", f"已点击页签「{label}」")
                return True
        self.log.warning("tab.miss", f"页签「{label}」未点到")
        return False

    @staticmethod
    def _is_edit_page(tab):
        """标签页是否已经是编辑页（既不是商品列表页，也不是刚开的空白页）。"""
        try:
            url = tab.url or ""
        except Exception:
            return False
        return bool(url) and "wareList" not in url and not url.startswith("about:")

    def _activate(self, tab):
        """把标签页切到前台。Chrome 的后台标签页不加载，URL 会一直停在 about:blank。"""
        try:
            tab.set.activate()
        except Exception:
            try:
                tab.bring_to_front()
            except Exception:
                pass

    def _scan_tabs(self):
        """遍历所有标签页，返回 (编辑页标签, 还空白的新标签页)。

        不能只盯 get_tab(-1)：它拿到的常常还是列表页。而且新开的标签页在后台，
        URL 是 about:blank，必须切到前台它才会真正加载。
        """
        edit = blank = None
        try:
            ids = list(self.browser.tab_ids)
        except Exception:
            return None, None
        for tid in ids:
            try:
                tab = self.browser.get_tab(tid)
            except Exception:
                continue
            try:
                url = tab.url or ""
            except Exception:
                url = ""
            if not url or url.startswith("about:"):
                blank = tab
                continue
            if "wareList" not in url:
                edit = tab
        return edit, blank

    def close_other_tabs(self):
        """关掉除当前标签页以外的标签页。

        每处理一条商品就会新开一个编辑页标签，13 条攒 13 个，既吃内存又容易
        让标签页遍历认错目标。处理完一条就清掉，只留当前这个继续导航。
        """
        keep_id = getattr(self.page, "tab_id", None)
        closed = 0
        try:
            for tid in list(self.browser.tab_ids):
                if tid == keep_id:
                    continue
                try:
                    self.browser.get_tab(tid).close()
                    closed += 1
                except Exception:
                    continue
        except Exception:
            pass
        if closed:
            self.log.info("tabs.closed", f"已关闭 {closed} 个遗留标签页")

    def _all_tab_urls(self):
        """诊断用：列出所有标签页的 URL。"""
        urls = []
        try:
            for tid in list(self.browser.tab_ids):
                try:
                    urls.append(f"{tid}={(self.browser.get_tab(tid).url or '')[:60]}")
                except Exception:
                    urls.append(f"{tid}=?")
        except Exception:
            pass
        return urls

    def _switch_to_latest_tab(self, timeout=25):
        """切到「修改商品」打开的编辑页标签页。

        实测：只靠 get_tab(-1) 拿回的还是列表页，结果后面所有步骤都打在列表页上
        （编辑页步骤却 dump 出商品列表内容）。而且京东的编辑页新标签是后台打开的，
        不激活就一直停在 about:blank。所以这里遍历全部标签页 + 强制激活。
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            # 也可能就在本页打开（没新开标签页）
            if self._is_edit_page(self.page):
                return True
            edit, blank = self._scan_tabs()
            if edit is not None:
                self.page = edit
                self._activate(edit)
                # auto_handle_alert 是标签级设置，新 tab 不继承登录页的开关：
                # 编辑页这种新标签必须重新开启，否则 beforeunload 原生弹框没人管
                self._enable_auto_alert(edit)
                self.log.info("tab.switched", f"已切到编辑页: {(edit.url or '')[:90]}")
                return True
            # 新标签页还是空白：激活它，Chrome 才会真正去加载
            if blank is not None:
                self._activate(blank)
            time.sleep(0.5)
        self.log.warning("tab.switch_miss", "未切到编辑页；所有标签页: "
                         + " | ".join(self._all_tab_urls()))
        return False

    def press_escape(self):
        """真实 Escape：关浮层/弹窗（JS 合成点击京东组件不认）。"""
        actions = self.page.actions
        actions.key_down("Escape")
        actions.key_up("Escape")

    # ------------------------------------------------------------ 登录
    def _enable_auto_alert(self, tab=None):
        """给指定标签页开启原生弹框自动处理（beforeunload 自动点「离开」）。

        beforeunload「离开此网站?」是浏览器级对话框，JS 点不到，只能走 CDP 的
        javascriptDialogOpening 事件。注意 DrissionPage 的 auto_handle_alert 是
        **标签级**设置：编辑页在新标签打开时不继承登录页的开关，所以每次切 tab
        后都要对本 tab 重新调用一遍。
        """
        tab = tab or self.page
        try:
            tab.set.auto_handle_alert(True, accept=True)
            self.log.info("navigation", "已开启原生弹框自动处理（beforeunload 自动点离开）",
                          tabId=getattr(tab, "tab_id", "?"))
        except Exception as exc:
            self.log.warning("navigation", f"开启原生弹框自动处理失败: {exc}")

    def login(self, timeout=600):
        """打开商家后台；未登录就等人工登录，登录后自动继续。"""
        self.page.get(HOME_URL)
        # 原生对话框兜底开关：守卫拦注册 + 各导航点 handle_alert 之外的最后防线，
        # 弹框一出现立即自动关，不会再卡流程。
        self._enable_auto_alert()
        # 早注入 beforeunload 守卫：在每个新文档（含之后打开的编辑标签页）脚本
        # 执行前就拦掉 beforeunload/unload 注册，避免「提交并上架→切下一条」时
        # 弹出原生「离开此页？更改可能未保存」确认框。须早于表单注册守卫。
        self.clear_beforeunload_guard()
        self.log.info("login.waiting", "请在浏览器完成店铺登录，登录后流程自动继续")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            name = self.shop_name()
            if name:
                self.log.info("login.detected", f"登录店铺已确认: {name}")
                return name
            time.sleep(2)
        raise FlowError("LOGIN_TIMEOUT", "等待店铺登录超时，请重新运行")

    def shop_name(self):
        element = self.page.ele(SHOP_NAME_LOC, timeout=1)
        if not element:
            return ""
        return (element.text or "").strip()

    def _std_lib_ready(self):
        """当前页是否已经在标品库，并且查询表单已渲染。"""
        url = (self.page.url or "").lower()
        if "hfcs/efficientproduct/index" not in url:
            return False

        # 不只看 URL：确认「批准文号」查询框已出现
        result = self._locate(
            STD_SEARCH_FIELD_JS,
            label="批准文号",
            attempts=2,
            wait=0.2,
        )
        return result.get("state") == "ok"

    def _wait_std_lib_ready(self, timeout=3):
        """等待标品库页面真正可用，期间顺手点掉离开确认。"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.dismiss_leave_modal()
            if self._std_lib_ready():
                return True
            time.sleep(0.3)
        return False

    def _ensure_std_lib_page(self):
        """确保进入药品标品库：已就绪就复用，没就绪才导航，失败才重试一次。"""
        self.close_other_tabs()
        self.dismiss_leave_modal()

        self.dismiss_fit_modal()
        dirty = getattr(self, "_dirty_page", False)
        if dirty:
            self._dirty_page = False
            self.log.info("std.renavigate", "上一条商品留下弹窗，重新导航标品库")
        # 只有干净页面才允许复用
        if not dirty and self._std_lib_ready():
            self.log.info("std.reuse", "当前已在标品库且查询表单就绪，跳过导航")
            return True

        self.log.info("std.open", "直达健康极致发品·药品标品库")
        self.page.get(STD_LIB_URL)

        if self._wait_std_lib_ready(3):
            return True

        # 只有第一次没进去/没渲染好，才重试第二次
        self.log.warning("std.retry", "首次导航未就绪，可能被离开确认拦截，重试一次")
        self.page.get(STD_LIB_URL)

        if self._wait_std_lib_ready(3):
            return True

        raise FlowError(
            "STD_NAV_FAIL",
            f"未能进入药品标品库或查询表单未就绪，当前URL: "
            f"{(self.page.url or '')[:120]}",
        )

    # ------------------------------------------------------------ 步骤 1-3
    def _open_and_query(self, row, navigate=True, approval_only=False):
        """填查询条件 → 点「查询」→ 等结果行；返回批准文号。

        navigate=True        清标签页并重新打开标品库（采集阶段）；
        navigate=False       复用当前页重填重查（建品阶段），避免重复导航；
        approval_only=True   采集阶段**只填批准文号（国药准字）**，品牌、通用名、
                             规格全部留空，把同批准文号下所有标品都查出来采集；
        approval_only=False  建品阶段填四字段，其中规格是归一化后的值。
        """
        approval = clean(row.get("批准文号"))
        if not approval:
            raise FlowError("APPROVAL_EMPTY", "批准文号为空")
        brand = clean(row.get("品牌"))
        generic = clean(row.get("通用名"))
        spec = clean(row.get("商品规格"))
        if navigate:
            self._ensure_std_lib_page()
            self.sleep(0.5, 1)
        if approval_only:
            fields = [("品牌", ""), ("药品通用名", ""),
                      ("批准文号", approval), ("规格", "")]
            self.log.info("std.query", f"采集阶段仅按批准文号查询: {approval}")
        else:
            fields = [("品牌", brand), ("药品通用名", generic),
                      ("批准文号", approval), ("规格", spec)]
            self.log.info("std.query", f"查询条件 品牌[{brand or '-'}] 通用名[{generic or '-'}] "
                                       f"批准文号[{approval}] 规格[{spec or '-'}]")
        for label, value in fields:
            if not self._fill_std_search_field(label, value):
                raise FlowError("STD_FORM_MISS", f"{label}查询框定位或填写校验失败")
            self.sleep(0.3, 0.8)
        expected = dict(fields)
        self._check_std_search_fields(expected)
        if not self._click_query(expected=expected):
            # 兜底（老工程同款）：按钮迟迟不渲染时，在批准文号框按回车提交表单。
            # 老工程用 JS 派发 KeyboardEvent，这里用 CDP 真实按键——
            # 京东自研组件只认真实事件。
            if self._enter_in_field("批准文号", approval, expected=expected):
                self.log.info("std.query_by_enter", "查询按钮未命中，已用回车提交表单")
            else:
                raise FlowError("STD_QUERY_MISS", "未定位到「查询」按钮")
        self.sleep(2, 4)
        # 查询成功但结果 0 条 = 标品库没有该商品
        if not self._wait_result_row(approval):
            raise FlowError("STD_NOT_FOUND", "标品库中无该批准文号的商品")
        return approval

    def collect_std_candidates(self, row):
        """**只填批准文号（国药准字）**查询，跨页采集全部结果行。

        品牌 / 药品通用名 / 规格全部留空，才能把同批准文号下所有标品都采回来，
        把这些完整文本送进归一化服务预热缓存；结果留在 self.search_results，
        不写表、不落盘、不参与选行。
        """
        self.search_results = []
        approval = self._open_and_query(row, navigate=True, approval_only=True)
        self.collect_search_results(approval)
        return self.search_results

    def create_by_approval(self, row):
        """药品标品库：用**归一化后**的规格重填四字段重查 → 行内「建品」。"""
        try:
            approval = self._open_and_query(row, navigate=False)
        except FlowError as exc:
            # 采集阶段已按纯批准文号查到过候选；建品阶段四字段查询却无结果，
            # 说明不是“标品库0条”，而是归一化后的品牌/通用名/规格条件不匹配。
            if exc.code == "STD_NOT_FOUND" and getattr(self, "search_results", None):
                criteria = {
                    "brand": clean(row.get("品牌")),
                    "commonName": clean(row.get("通用名")),
                    "approval": clean(row.get("批准文号")),
                    "spec": clean(row.get("商品规格")),
                }
                self.log.warning(
                    "std.query_mismatch",
                    "按批准文号可查到商品，但按当前四字段查询无结果",
                    approval=criteria["approval"],
                    criteria=criteria,
                    approvalOnlyCount=len(self.search_results),
                )
                raise FlowError(
                    "STD_QUERY_MISMATCH",
                    f"按批准文号可查到商品，但按当前条件查询无结果；"
                    f"品牌={criteria['brand'] or '-'}，"
                    f"通用名={criteria['commonName'] or '-'}，"
                    f"规格={criteria['spec'] or '-'}，"
                    f"批准文号={criteria['approval'] or '-'}"
                ) from exc
            raise

        criteria = {
            "brand": clean(row.get("品牌")),
            "commonName": clean(row.get("通用名")),
            "approval": approval,
            "spec": clean(row.get("商品规格")),
        }
        start_url = self.page.url or ""
        self._begin_error_watch("std_build")

        ok, result = self._try_click_build(criteria)
        last_criteria = criteria
        if not ok and result.get("hasRxMarker"):
            # 只有候选批准文号带「(处方)/(非处方)」时才查接口，普通商品不增加请求。
            try:
                detail = self._product_detail(clean(row.get("商品ID")))
                marker = self._approval_rx_marker(detail)
                product = (detail or {}).get("product") or {}
                self.log.info(
                    "std.detail_marker",
                    "商品详情处方属性",
                    productId=clean(row.get("商品ID")),
                    isRX=product.get("isRX"),
                    isOTC=product.get("isOTC"),
                    content=product.get("prescriptionTypeContent"),
                    marker=marker,
                )
            except Exception as exc:
                self.log.warning("product.detail_failed", "商品详情读取失败，无法二次识别标品",
                                 error=str(exc)[:200])
                marker = ""

            if marker:
                marked_approval = self._approval_with_marker(approval, marker)
                marked_criteria = {**criteria, "approval": marked_approval}
                self.log.info("std.build_second_pass",
                              "候选批准文号带处方标识，使用接口属性二次匹配",
                              approval=approval, matchApproval=marked_approval)
                ok, result = self._try_click_build(marked_criteria)
                last_criteria = marked_criteria
                if ok:
                    # 只有建品二次匹配成功，后续选择标品才拼同一个后缀
                    self._rx_query_approval = marked_approval

        if not ok:
            if result.get("state") in ("ambiguous", "no-exact-match"):
                self._raise_build_ambiguous(approval, result, criteria=last_criteria)
            raise FlowError("STD_BUILD_MISS", f"未定位到批准文号 {approval} 的「建品」按钮")
        # 标品库会因药品信息不全弹 fit-modal；明确报错就别再进建品页
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            errors = self._read_error_watch()
            if errors:
                self.dismiss_fit_modal()      # 先清弹窗，避免污染下一条商品
                self._raise_platform_error(
                    "STD_BUILD_REJECTED",
                    errors,
                    "京东标品建品失败",
                )
            if (self.page.url or "") != start_url:
                break
            time.sleep(0.3)
        self.sleep(2, 4)
        self.log.info("std.built", "已点击建品，进入建品流程")
        return True

    def _click_query(self, timeout=20, expected=None):
        """点「查询」。

        对齐老工程的 _click_query_button：查询按钮是**晚渲染**的（页面区块懒加载），
        老工程轮询 30 秒、每次都重新注入 JS 找按钮。这里同样轮询等到 timeout，
        中途遇到紧凑态（按钮还没渲染）就先点展开开关。
        """
        deadline = time.monotonic() + timeout
        while True:
            if expected is not None:
                self._check_std_search_fields(expected)
            result = self._js(QUERY_JS)
            if result.get("state") == "ok":
                if not self._click_mark("query", "1"):
                    self.log.warning("std.query_click_failed", "「查询」按钮点击失败")
                    return False
                self.log.info("std.query_clicked", "已点「查询」")
                return True
            if result.get("state") == "need-expand":
                self.log.info("std.expand", "查询区为紧凑态，先展开筛选")
                self._click_mark("expand", "1")
                self.sleep(1, 2)
            if time.monotonic() >= deadline:
                break
            time.sleep(0.5)
        self.log.warning("std.query_miss", "轮询后仍未定位到「查询」按钮")
        return False

    def _enter_in_field(self, label, value, expected=None):
        """在标品库指定查询框里按回车（提交表单的兜底手段）。"""
        if not self._fill_std_search_field(label, value):
            return False
        self._check_std_search_fields(expected or {label: str(value)})
        element = self._marked("field", label)
        if not element:
            return False
        try:
            element.click()
            actions = self.page.actions
            actions.key_down("Enter")
            actions.key_up("Enter")
            return True
        except Exception:
            return False

    def _wait_result_row(self, approval, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._js(RESULT_ROW_JS, approval=approval).get("found"):
                return True
            time.sleep(0.5)
        return False

    # ------------------------------------------------ 标品库结果采集（跨页）
    def _collect_current_page(self, approval, page_no):
        """只读采集当前页结果行；采集 JS 不点击、不打标记。"""
        result = self._js_keep(SEARCH_ROWS_JS, approval=approval or "")
        rows = []
        for position, item in enumerate(result.get("rows") or [], 1):
            if not isinstance(item, dict):
                continue
            line = clean(item.get("text"))
            if not line:
                continue
            fields = item.get("fields") or {}
            rows.append({
                "page": page_no,
                "rowInPage": position,
                "text": line,
                "dataText": clean(item.get("dataText")) or line,
                "cells": [clean(c) for c in (item.get("cells") or []) if clean(c)],
                "fields": {
                    "brand": clean(fields.get("brand")),
                    "commonName": clean(fields.get("commonName")),
                    "spec": clean(fields.get("spec")),
                },
                "hasBuild": bool(item.get("hasBuild")),
                "matchesApproval": bool(item.get("matchesApproval")),
            })
        return rows

    def _wait_page_changed(self, fingerprint, before_page, timeout=12):
        """点完「下一页」等表格真正换页：行指纹变化或当前页码变化。"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            time.sleep(0.5)
            state = self._js(PAGINATION_JS)
            rows = self._collect_current_page("", 0)
            current = "|".join(row["text"] for row in rows[:3])
            if (current and current != fingerprint) or (
                    state.get("page") and state.get("page") != before_page):
                return True
        return False

    def _reset_to_first_page(self, approval):
        """翻页采集后复位：重新点「查询」最稳（筛选条件还在，分页回第 1 页）。"""
        self._click_query()
        self.sleep(2, 4)
        return self._wait_result_row(approval, timeout=10)

    def collect_search_results(self, approval="", max_pages=100):
        """跨页采集本次查询的全部结果行，保存在 self.search_results 并返回。

        采集阶段只按批准文号查，结果可能很多页，默认上限放宽到 100 页；
        逐页点「下一页」直到不可用 / 页内容重复 / 达到 max_pages，最后复位到
        第 1 页，保证后续 create_by_approval 重查后能点到目标「建品」按钮。
        """
        collected, seen = [], set()
        for page_no in range(1, max_pages + 1):
            rows = self._collect_current_page(approval, page_no)
            fingerprint = "|".join(row["text"] for row in rows[:3])
            if fingerprint and fingerprint in seen:
                break
            if fingerprint:
                seen.add(fingerprint)
            collected.extend(rows)
            state = self._js(PAGINATION_JS)
            if not state.get("hasNext") or state.get("disabled"):
                break
            if not self._click_mark("pg", "next"):
                break
            if not self._wait_page_changed(fingerprint, state.get("page", "")):
                break
        for position, item in enumerate(collected, 1):
            item["index"] = position
        self.search_results = collected
        self._reset_to_first_page(approval)
        return collected

    def _try_click_build(self, criteria, attempts=16):
        """尝试定位并点击行内「建品」；失败时把候选结果交给调用方判断。"""
        result = self._locate(BUILD_JS, criteria=criteria, attempts=attempts)
        if result.get("state") != "ok":
            return False, result
        if not self._click_mark("build", "1"):
            return False, result
        return True, result

    @staticmethod
    def _format_std_candidates(rows, max_rows=5, text_limit=200):
        rows = rows or []
        lines = []
        for index, item in enumerate(rows[:max_rows], 1):
            if not isinstance(item, dict):
                continue
            line = clean(item.get("text"))[:text_limit]
            lines.append(
                f"{index}、品牌：{clean(item.get('brand')) or '-'}；"
                f"通用名：{clean(item.get('commonName')) or '-'}；"
                f"批准文号：{clean(item.get('approval')) or '-'}；"
                f"规格：{clean(item.get('spec')) or '-'}；"
                f"完全匹配：{'是' if item.get('matched') else '否'}；"
                f"行：{line}"
            )
        if len(rows) > max_rows:
            lines.append(f"……其余 {len(rows) - max_rows} 条候选未展示")
        return "\n".join(lines) or "无候选行"

    def _raise_build_ambiguous(self, approval, result, criteria=None):
        state = result.get("state")
        rows = result.get("rows") or []
        candidates = self._format_std_candidates(rows)

        if state == "ambiguous":
            reason = "精确匹配后仍有多条候选"
            code = "STD_BUILD_AMBIGUOUS"
            log_key = "std.build_ambiguous"
        else:
            reason = "候选结果中没有字段完全匹配的商品"
            code = "STD_BUILD_MATCH_MISMATCH"
            log_key = "std.build_match_mismatch"

        expected = ""
        if criteria:
            expected = (
                f"；查询条件 品牌={clean(criteria.get('brand')) or '-'}，"
                f"通用名={clean(criteria.get('commonName')) or '-'}，"
                f"规格={clean(criteria.get('spec')) or '-'}，"
                f"批准文号={clean(criteria.get('approval')) or '-'}"
            )

        self.log.warning(
            log_key,
            reason,
            approval=approval,
            criteria=criteria or {},
            count=result.get("count", 0),
            matchedCount=result.get("matchedCount", 0),
            rows=rows,
        )
        raise FlowError(
            code,
            f"{reason}（批准文号={approval}）{expected}；候选行：\n{candidates}",
        )

    def _click_build(self, approval, criteria=None):
        # 单条候选直接建品；多条候选时才按已填字段精确匹配。
        criteria = criteria or {"approval": approval}
        ok, result = self._try_click_build(criteria)
        if ok:
            return True
        if result.get("state") in ("ambiguous", "no-exact-match"):
            self._raise_build_ambiguous(approval, result, criteria=criteria)
        self.log.warning("std.build_miss", "行内「建品」定位失败",
                         info=json.dumps(result, ensure_ascii=False)[:800])
        self._dump("标品库-查询后")
        return False

    # ------------------------------------------------------------ 步骤 4
    def fill_create_price(self, row, specs):
        """建品页：顶层京东价/市场价 + 规格表第一行京东价/库存 → 提交建品。"""
        price = clean(row.get("京东价")) or clean(row.get("价格"))
        market = clean(row.get("市场价")) or price
        if not price:
            raise FlowError("PRICE_EMPTY", "缺少价格（京东价/价格列）")
        if self._locate(BUTTON_JS, attempts=8, text="提交建品").get("state") != "ok":
            raise FlowError("CREATE_FORM_MISS", "建品表单未打开（未见到「提交建品」）")
        self._fill_field("京东价", price, exact=False)
        self.sleep(0.5, 1)
        self._fill_field("市场价", market, exact=False)
        self.sleep(0.5, 1)
        if specs:
            first = specs[0]
            row_price = clean(first.get("价格")) or price
            row_stock = clean(first.get("库存"))
            if row_price:
                self._fill_table_cell("京东价", 1, row_price)
            if row_stock:
                self._fill_table_cell("库存", 1, row_stock)
            self.sleep(0.5, 1)
        self._begin_error_watch("create_submit")
        if not self._click_button("提交建品", attempts=4):
            raise FlowError("CREATE_SUBMIT_MISS", "未定位到「提交建品」按钮")
        # 京东校验失败会以短 toast 弹出后消失，点击后持续读几秒缓存
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            errors = self._read_error_watch()
            if errors:
                self.dismiss_fit_modal()      # 先清弹窗，避免污染下一条商品
                self._raise_platform_error(
                    "CREATE_REJECTED",
                    errors,
                    "京东建品校验失败",
                )
            time.sleep(0.3)
        self.log.info("create.submitted", "已提交建品")
        return True

    def _fill_table_cell(self, col, row_index, value):
        """表格单元格：按「列头文字 + 行号」定位 → 输入 → 回读。"""
        result = self._locate(TABLE_CELL_JS, attempts=5, col=col, row=row_index)
        if result.get("state") != "ok":
            # 表格可能在页面下方/懒渲染：滚一屏再试一轮
            self._js(SCROLL_JS, text=col)
            time.sleep(0.8)
            result = self._locate(TABLE_CELL_JS, attempts=5, col=col, row=row_index)
        if result.get("state") != "ok":
            self.log.warning("cell.miss", f"表格{row_index}行/{col} 定位失败",
                             info=json.dumps(result, ensure_ascii=False)[:1200])
            return False
        element = self._marked("cell", col)
        if not element:
            return False
        try:
            element.input(str(value), clear=True)
            element.run_js("this.blur()")
        except Exception:
            pass
        time.sleep(0.2)
        actual = self._read_value(element)
        if str(value) not in actual:
            self._js_keep(SET_VALUE_JS, value=str(value))
            time.sleep(0.2)
            actual = self._read_value(element)
        ok = str(value) in actual
        if not ok:
            self.log.warning("cell.fill_mismatch", f"表格{row_index}行/{col} 写入未生效",
                             expected=str(value), actual=actual[:30])
        return ok

    @staticmethod
    def _read_value(element):
        """读输入框的值；句柄失效时返回空串而不是抛异常。"""
        try:
            return str(element.value or "")
        except Exception:
            return ""

    # ------------------------------------------------------------ 步骤 5
    @staticmethod
    def _list_query(row):
        """商品列表「商品名称」搜索词：品牌 + 通用名。"""
        if row is None:
            return ""
        return (clean(row.get("品牌")) + clean(row.get("通用名"))).strip()

    def _fill_list_name(self, query):
        """填「商品名称」搜索框：先走专用 JS，退回通用字段定位。"""
        result = self._locate(LIST_NAME_INPUT_JS, attempts=6)
        if result.get("state") == "ok" and self._input_mark("商品名称", query):
            self.log.info("list.search", f"已填商品名称搜索词: {query}")
            return True
        return self._fill_field("商品名称", query)

    def _wait_new_product_row(self, query, timeout=20, interval=(3, 5)):
        """首次查询已发出；复查每 3~5 秒随机点一次「查询」让京东重新拉数据。
        超时前做最后一次刷新+重查兜底。
        """
        started = time.monotonic()
        deadline = started + timeout
        last_result = {"state": "no-row"}
        while True:
            result = self._js(LIST_PICK_EMPTY_HUOHAO_JS)
            last_result = result
            if result.get("state") == "ok":
                self.log.info("list.row_ready",
                              f"新商品行已出现，轮询等待 {time.monotonic() - started:.1f} 秒")
                return result
            if time.monotonic() >= deadline:
                break
            gap = random.uniform(*interval) if isinstance(interval, (tuple, list)) else interval
            time.sleep(min(gap, max(0, deadline - time.monotonic())))
            if time.monotonic() >= deadline:
                break
            if query and not self._click_button("查询"):
                raise FlowError("LIST_QUERY_MISS", "轮询时未定位到商品列表「查询」按钮")
            if query:
                # 等本次查询渲染完，下一轮再检查
                time.sleep(1.5)

        # 唯一一次兜底刷新：复查全程读不到才走这里
        self.log.info("list.final_refresh", "复查超时，刷新列表并重新查询一次")
        self.page.refresh()
        self.sleep(2, 4)
        if not self._click_tab("已下架"):
            self.log.warning("list.tab_miss", "刷新后未找到「已下架」页签")
        if query:
            if not self._fill_list_name(query):
                raise FlowError("LIST_SEARCH_MISS", "刷新后未定位到「商品名称」搜索框")
            if not self._click_button("查询"):
                raise FlowError("LIST_QUERY_MISS", "刷新后未定位到「查询」按钮")
            self.sleep(2, 3)
        result = self._js(LIST_PICK_EMPTY_HUOHAO_JS)
        if result.get("state") == "ok":
            self.log.info("list.row_ready",
                          f"刷新后命中，总等待 {time.monotonic() - started:.1f} 秒")
            return result
        raise FlowError("PRODUCT_LIST_TIMEOUT",
                        f"等待新建商品进入列表超时({timeout}s)，最后状态: {last_result.get('state', 'unknown')}")

    def back_and_edit(self, row=None):
        """回商品列表 → 切「已下架」→ 查询商品 → 轮询新商品行 → 点击「修改商品」。"""
        self.log.info("list.open", "打开商品列表")
        self.page.get(PRODUCT_LIST_URL)
        self.sleep(3, 5)
        if not self._click_tab("已下架"):
            self.log.warning("list.tab_miss", "未找到「已下架」页签，取当前页签第一行")
        self.sleep(2, 4)
        query = self._list_query(row)
        if query:
            # 建品后先随机等 5~8 秒再首次查询，查不到交给后面的复查。
            self.sleep(5, 8)
            if not self._fill_list_name(query):
                raise FlowError("LIST_SEARCH_MISS", "未定位到「商品名称」搜索框")
            self.sleep(0.4, 0.9)
            if not self._click_button("查询"):
                raise FlowError("LIST_QUERY_MISS", "未定位到商品列表「查询」按钮")
            self.sleep(2, 3)
        result = self._wait_new_product_row(query)
        if result.get("state") != "ok":
            raise FlowError("EDIT_BTN_MISS", "商品列表无货号为空的「修改商品」操作")

        # row_ready 到点击之间列表可能又渲染，旧 data-rpa-edit 会打在被替换的节点上。
        # 点击前重新执行一次选行 JS，确保标记打在当前 DOM 上。
        original_row = result.get("rowIndex")
        fresh = result
        for _ in range(3):
            fresh = self._js(LIST_PICK_EMPTY_HUOHAO_JS)
            if fresh.get("state") == "ok":
                break
            time.sleep(0.5)
        if fresh.get("state") != "ok":
            raise FlowError("EDIT_BTN_MISS", "点击「修改商品」前重新定位商品行失败")
        if fresh.get("rowIndex") != original_row:
            self.log.warning("list.remark_changed",
                             f"点击前选中行变化: {original_row} -> {fresh.get('rowIndex')}")
        result = fresh
        sel_rows = result.get("rows") or []
        i = (result.get("rowIndex") or 1) - 1
        picked = sel_rows[i] if 0 <= i < len(sel_rows) else {}
        self.log.info("list.picked",
                      f"选中第 {result.get('rowIndex')} 行 | 创建时间: {picked.get('created')} | 货号: {picked.get('huohao')}")
        if not self._click_mark("edit", "1"):
            raise FlowError("EDIT_CLICK_FAILED", "点击「修改商品」失败")
        self.sleep(3, 5)
        # 切不过去就直接报错，别让后面的步骤在列表页上空转
        if not self._switch_to_latest_tab():
            raise FlowError("EDIT_PAGE_MISS", "点击「修改商品」后未进入编辑页")
        # 兜底再注入一次 beforeunload 守卫：若 init script 未继承到新开标签，
        # 这里补装（对当前文档的已注册 handler 无效，但能覆盖其后续导航）。
        self.clear_beforeunload_guard()
        # 关掉「填写规则/填写助手」这类引导浮层：它罩在页面上，会让后面
        # 所有输入框的 topmost 判定失败（dump 里整列 input 都是"被遮挡"）
        self.press_escape()
        self.sleep(0.4, 0.8)
        self.log.info("list.edited", "已进入修改商品(编辑页)")
        return True

    # ------------------------------------------------------------ 步骤 6
    def fill_keyword_and_huohao(self, product_id, row=None):
        """编辑页基础信息：商品标题（OTC 页有）+ 搜索关键词（处方药页有）+ 货号。

        京东按商品分流两种编辑页：
        - 处方药页：有「搜索关键词」（接口 productTag），无「商品标题」；
        - OTC/普通发品页（popPublish）：有「商品标题」（[品牌]通用名，34 字上限），
          无「搜索关键词」。

        规则：搜索关键词仅处方药页存在（OTC 页没有，会白等一轮边滚边找才返回
        absent）；货号两种页面都有，先填货号、再找关键词，货号不被那轮滚动拖住。
        """
        # title = self._build_title(row)
        # if title:
        #     self._fill_title(title)
        huohao = clean(product_id)
        if not huohao:
            raise FlowError("HUOHAO_EMPTY", "货号为空（商品ID 列为空）")
        if not self._fill_huohao(huohao):
            raise FlowError("HUOHAO_MISS", "未定位到货号输入框")
        self.log.info("form.filled", f"已填货号: {huohao}")
        self._fill_search_keyword(product_id)
        return True

    @staticmethod
    def _build_title(row):
        """商品标题：[品牌]通用名，34 字上限（OTC 编辑页规则，见截图原标题格式）。

        row 来自 df.iterrows()，是 pandas Series（不是 dict），对它做 `if not row`
        会触发 Series.__bool__ 抛 "truth value ambiguous"。所以只判 None，
        row.get 拿到的是标量，再交给 clean() 转字符串。
        """
        if row is None:
            return ""
        brand = clean(row.get("品牌"))
        name = clean(row.get("通用名"))
        if not name:
            return ""
        title = f"[{brand}]{name}" if brand else name
        return title[:34]

    def _fill_title(self, title):
        """填「商品标题」。处方药页没有该字段，定位不到就跳过（属正常）。"""
        result = self._locate(TITLE_JS, attempts=4)
        if result.get("state") != "ok":
            self.log.info("title.absent", "页面无「商品标题」字段，跳过（处方药页属正常）")
            return False
        if not self._input_mark("商品标题", title):
            if not self._fill_field("商品标题", title):
                self.log.warning("title.fill_failed", f"商品标题写入未生效: {title}")
                return False
        self.log.info("field.filled", "已填 商品标题", value=title, via=result.get("cls"))
        return True

    def _fill_huohao(self, huohao):
        """货号：优先走老工程口径（定位「货号」字段后的输入框），
        不行再退回按标签/容器定位。"""
        result = self._locate(HUOHAO_JS, attempts=6)
        if result.get("state") == "ok" and self._input_mark("货号", huohao):
            self.log.info("field.filled", "已填 货号（按文字定位）",
                          value=huohao, via=result.get("cls"),
                          matched_label=result.get("label"))
            return True
        self.log.warning("huohao.primary_miss", "货号主定位/写入未成，转通用字段定位",
                         info=json.dumps(result, ensure_ascii=False)[:200])
        return self._fill_field("货号", huohao)

    # def _fill_search_keyword(self, product_id, timeout=20):
    #     """填「…搜索关键词」（仅处方药页存在此字段）。
    #
    #     返回：
    #       True    —— 已成功写入；
    #       "absent"—— 页面根本没有「搜索关键词」字段（OTC/普通发品页，属正常）；
    #       False   —— 字段存在但未写入成功（tag 获取失败 / 写入被吞等异常）。
    #
    #     这个字段在很长的编辑页里且**懒渲染**，不滚到那一屏 DOM 里就没有它，
    #     所以定位要「多候选 + 边滚边找」，不能只等 5 秒就放弃（老工程就是这么丢的）。
    #     """
    #     try:
    #         tag = fetch_product_tag(product_id)
    #     except Exception as exc:
    #         self.log.warning("keyword.fetch_failed", f"获取 productTag 失败: {exc}")
    #         return False
    #     if not tag:
    #         self.log.warning("keyword.empty", f"商品 {product_id} 无 productTag")
    #         return False
    #     element = None
    #     deadline = time.monotonic() + timeout
    #     while time.monotonic() < deadline:
    #         # 1) 老工程用的选择器：placeholder 含「完整标题」
    #         element = self.page.ele('css:input[placeholder*="完整标题"]', timeout=0.5)
    #         # 2) 按标签文字含「搜索关键词」定位（label/容器 → 其内 input）
    #         if not element:
    #             if self._js(KEYWORD_JS).get("state") == "ok":
    #                 element = self._marked("field", "搜索关键词")
    #         if element:
    #             break
    #         # 3) 还找不到：往下滚一屏，逼出懒渲染的区块
    #         self._js(SCROLL_JS, text="搜索关键词")
    #         time.sleep(0.8)
    #     if not element:
    #         self._dump("编辑页-搜索关键词")
    #         self.log.warning("keyword.skip", "页面无「搜索关键词」字段，跳过")
    #         return "absent"
    #     element.input(tag, clear=True)
    #     element.run_js("this.blur()")
    #     self.sleep(0.3, 0.6)
    #     actual = str(element.value or "")
    #     if tag not in actual:
    #         # 受控组件吞输入：打标记后走原生 setter 兜底
    #         element.run_js("this.setAttribute('data-rpa-field','keyword');")
    #         self._js_keep(SET_VALUE_JS, value=tag)
    #         time.sleep(0.2)
    #         actual = str(element.value or "")
    #     if tag not in actual:
    #         self.log.warning("keyword.fill_mismatch", "搜索关键词写入未生效", actual=actual[:40])
    #         return False
    #     self.log.info("keyword.filled", f"已填写搜索关键词: {tag}")
    #     return True

    def _fill_search_keyword(self, product_id, timeout=2):
        """有「搜索关键词」字段就填，没有就跳过。"""
        element = None
        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:
            # 1) 老工程选择器：placeholder 含「完整标题」
            element = self.page.ele('css:input[placeholder*="完整标题"]', timeout=0.2)
            if element:
                break

            # 2) 按标签文字含「搜索关键词」定位
            if self._js(KEYWORD_JS).get("state") == "ok":
                element = self._marked("field", "搜索关键词")
                if element:
                    break

            time.sleep(0.2)

        # 没有字段：直接跳过，不再滚动等 20 秒，也不请求接口
        if not element:
            self.log.info("keyword.skip", "页面无「搜索关键词」字段，跳过")
            return "absent"

        # 找到字段后，才请求 productTag
        try:
            tag = fetch_product_tag(product_id)
        except Exception as exc:
            self.log.warning("keyword.fetch_failed", f"获取 productTag 失败: {exc}")
            return False

        if not tag:
            self.log.warning("keyword.empty", f"商品 {product_id} 无 productTag")
            return False

        element.input(tag, clear=True)
        element.run_js("this.blur()")
        self.sleep(0.3, 0.6)

        actual = str(element.value or "")
        if tag not in actual:
            # 受控组件吞输入：原生 setter 兜底
            element.run_js("this.setAttribute('data-rpa-field','keyword');")
            self._js_keep(SET_VALUE_JS, value=tag)
            time.sleep(0.2)
            actual = str(element.value or "")

        if tag not in actual:
            self.log.warning("keyword.fill_mismatch", "搜索关键词写入未生效", actual=actual[:40])
            return False

        self.log.info("keyword.filled", f"已填写搜索关键词: {tag}")
        return True


    # ------------------------------------------------------------ 步骤 7
    def fill_package_size(self, length="1"):
        """填「包装长(mm)」等物流必填尺寸。

        OTC/popPublish 编辑页的包装长/宽/高/毛重都是必填，页面默认只给了
        宽/高/毛重=1，长为空（此前还曾被误填过货号）。这里兜底填包装长；
        处方药页没有该字段时静默跳过。物流区块懒渲染，找不到就滚一屏再试。
        """
        if self._fill_field("包装长", length):
            self.log.info("field.filled", "已填 包装长", value=length)
            return True
        self._js(SCROLL_JS, text="包装长")
        self.sleep(0.5, 1.0)
        if self._fill_field("包装长", length):
            self.log.info("field.filled", "已填 包装长（滚动后）", value=length)
            return True
        self.log.info("package.absent", "页面无「包装长」字段，跳过")
        return False

    def _spec_state(self):
        return self._js(SPEC_STATE_JS)

    @staticmethod
    def _norm(value):
        return "".join(str(value or "").split())

    @staticmethod
    def _spec_box_num(value):
        """取规格文本里件数的 N（如 '20ml*2瓶 1盒装'/'20mg*30粒 3瓶装' → '1'/'3'），取不到返回空串。

        单位无关：包装单位可能是 盒/瓶/板/袋…，按「数字 + 单位 + 装」提取件数，
        避免「瓶装」被当成「未匹配」而误判为不同规格。
        """
        m = re.search(r"(\d+)\s*[^\d\s]*装", str(value or ""))
        return m.group(1) if m else ""

    def _existing_spec_values(self):
        result = self._spec_state()
        return [str(v).strip() for v in (result.get("values") or []) if str(v).strip()]

    def _delete_extra_specs(self, keep_values, keep_pfx="", max_delete=30):
        """删除销售属性里 Excel 没有的规格：点规格输入框右侧的删除（垃圾桶）图标。

        一次只删一个（删完 DOM 重排，序号全变），删完重扫，直到页面没有多余规格。
        空的「请设置」输入框是「新增规格」入口（旁边没删除图标），不会被误删。
        """
        deleted = []
        last_value, same_runs = "", 0
        for _ in range(max_delete):
            result = self._js(SPEC_DELETE_JS, keep=keep_values, keep_pfx=keep_pfx)
            state = result.get("state")
            if state not in ("ok", "ok-fallback"):
                if deleted:
                    self.log.info("spec.extra_deleted",
                                  f"已删除多余规格 {len(deleted)} 个: {deleted}")
                elif state == "no-icon":
                    self.log.warning("spec.icon_miss",
                                     "找到多余规格但未定位到删除图标，跳过（见 html/diag 据真实 DOM 收紧）",
                                     delValue=result.get("delValue"),
                                     keepNums=result.get("keepNums"),
                                     html=result.get("html"),
                                     diag=result.get("diag"))
                else:
                    self.log.info("spec.extra_none", "页面无多余规格，跳过删除",
                                  info=json.dumps(result, ensure_ascii=False)[:200])
                return deleted
            if state == "ok-fallback":
                self.log.warning("spec.icon_fallback",
                                 "删除图标按兜底规则定位（非图标级判据），请核对是否点中垃圾桶",
                                 tag=result.get("tag"), cls=result.get("c"))
            value = str(result.get("delValue", ""))
            # 防死循环：同一规格连续删 3 次仍在，说明确认没提交（或删的是复制品），停止
            if value == last_value:
                same_runs += 1
                if same_runs >= 3:
                    self.log.error("spec.delete_stuck",
                                   f"规格[{value}] 连续删除 {same_runs} 次仍在，确认可能未生效，停止",
                                   cls=result.get("c"), via=result.get("via"))
                    return deleted
            else:
                same_runs = 0
            last_value = value
            if not self._click_mark("btn", "1"):
                self.log.warning("spec.delete_failed",
                                 f"规格[{value}] 删除图标点击失败，停止删除")
                return deleted
            self.sleep(0.8, 1.5)
            # 删除会弹「规格调整提醒」确认框（原SKU及信息将会清除…），确认按钮是
            # 「继续操作」（蓝色主按钮 jd-button-primary；另一个是「终止操作」，绝不能点）。
            # 注意：该弹框 kind=other（只有 继续操作/终止操作，无 确定/保存/查询），
            # 之前条件排除了 other 导致确认从未点击、同一规格反复"删除"（实测 14 次）。
            kind = self._kind()
            if kind != "none":
                self.log.info("spec.confirm", f"删除规格[{value}] 出现确认框(kind={kind})，点继续操作")
                if not self._click_button("继续操作", attempts=3):
                    self._click_button("确定", attempts=2)
                self._ensure_no_dialog("删除规格确认后")
            deleted.append(value)
            self.log.info("spec.deleted", f"已删除多余规格: {value}",
                          tag=result.get("tag"), cls=result.get("c"),
                          via=result.get("via"))
        self.log.warning("spec.delete_overflow",
                         f"删除次数达到上限 {max_delete}，停止（页面可能有异常）")
        return deleted

    @staticmethod
    def _alt_count(guige):
        """第一个规格先用的「别的件数」——只要和目标不同、能触发 SKU 图片渲染。

        目标 >=2 时减回来（目标-1）；目标为 1 时没法减，才 +1。
        """
        text = str(guige).strip()
        if text.isdigit():
            number = int(text)
            return str(number - 1) if number >= 2 else str(number + 1)
        return text + "1"

    def _click_spec_input(self, ordinal, prefer_empty):
        result = self._locate(SPEC_INPUT_JS, attempts=3, ord=ordinal, prefer=prefer_empty)
        if result.get("state") != "ok":
            self.log.warning("spec.miss", f"第{ordinal}个规格输入框定位失败",
                             info=json.dumps(result, ensure_ascii=False)[:300])
            return False
        if not self._click_mark("spec", "1"):
            self.log.warning("spec.click_failed", f"第{ordinal}个规格输入框点击失败")
            return False
        self.log.info("spec.clicked", f"已点规格输入框(第{ordinal}个)",
                      total=result.get("total"), empty=result.get("empty"))
        return True

    def _set_one_spec(self, approval, guige, count, manufacturer="", ordinal=1,
                      product_spec="", prefer_empty=True, spec_query=None,
                      enforce_rx_limit=False):
        """设置**一个**规格：点输入框 → 选标品/设件数 → 确定 → 确认弹框关闭。

        严格一个一个来：弹框没关就绝不动下一个规格（残留弹框会遮住后面的输入框）。
        enforce_rx_limit=True 时，最终件数超过药品处方限量则跳过该规格。
        """
        self._ensure_no_dialog(f"规格{guige}-开工前")
        self._snapshot()
        if not self._click_spec_input(ordinal, prefer_empty):
            raise FlowError("SPEC_INPUT_MISS", f"规格输入框定位失败（第{ordinal}个）")
        self.sleep(1.5, 3)
        kind = self._kind()
        self.log.info("spec.dialog", f"弹出框类型: {kind}")
        if kind == "select-std":
            self._dump("选择标品-初始")
            # 「规格」搜索框填商品规格（如 20mg*6粒）：Excel「规格」列是盒装数(1/3/5)，
            # 拿它查同一批准文号会返回多条产品规格，选不出唯一一行。
            # rework 时若已算出精确变体（如 20ml*2瓶）优先用它，避免 3 条里取最深一行选错。
            spec_query = spec_query or product_spec or guige
            query_approval = self._query_approval(approval)
            self.log.info("std.search", f"搜索条件: 批准文号={query_approval} "
                                        f"规格={spec_query} 生产厂家={manufacturer or '(空)'}")
            if not self._fill_field("批准文号", query_approval):
                raise FlowError("STD_SEARCH_MISS", "选择标品：批准文号搜索框未定位")
            self.sleep(0.4, 0.9)
            self._fill_field("规格", spec_query)
            self.sleep(0.4, 0.9)
            if manufacturer:
                self._fill_field("生产厂家", manufacturer)
                self.sleep(0.4, 0.9)
            if not self._click_button("查询"):
                raise FlowError("STD_SEARCH_MISS", "选择标品：未定位到「查询」按钮")
            self.sleep(2.5, 4)
            self._dump("选择标品-查询后")
            # 单条结果直接选中；多条结果才按已填写条件精确匹配并要求唯一命中。
            expected = {
                "brand": "", "commonName": "", "approval": query_approval,
                "spec": spec_query, "manufacturer": manufacturer or ""
            }
            row_result = self._locate(STD_RESULT_ROW_JS, attempts=8, wait=0.5,
                                      expected=expected)
            row_state = row_result.get("state")
            row_count = int(row_result.get("count", 0) or 0)
            matched_count = int(row_result.get("matchedCount", 0) or 0)
            if row_state != "ok":
                expected = row_result.get("expected") or {}
                candidates = "\n".join(
                    f"{index}、品牌：{item.get('brand', '')}；通用名：{item.get('commonName', '')}；"
                    f"批准文号：{item.get('approval', '')}；规格：{item.get('spec', '')}；"
                    f"厂家：{item.get('manufacturer', '')}；精确匹配：{'是' if item.get('matched') else '否'}"
                    for index, item in enumerate(row_result.get("rows") or [], 1)
                )
                condition = "；".join(f"{key}={value}" for key, value in expected.items() if value)
                if row_state == "no-table":
                    raise FlowError("STD_ROW_MISS", "选择标品：未读取到候选结果表")
                if row_count == 0:
                    raise FlowError("STD_ROW_NONE",
                                    f"选择标品：查询无结果（{condition}）——标品库无匹配数据，需人工核对")
                reason = ("精确匹配后仍有多条候选" if row_state == "ambiguous"
                          else "候选结果中没有字段完全匹配的商品")
                raise FlowError("STD_ROW_AMBIGUOUS",
                                f"选择标品：{reason}（{condition}）；候选行：\n{candidates}")
            if matched_count != 1 or not self._click_mark("row", "1"):
                raise FlowError("STD_ROW_MISS", "选择标品：唯一精确匹配行点击失败")
            self.log.info("row.clicked", f"已点中精确匹配标品行: {row_result.get('text', '')}",
                          expected=row_result.get("expected"), rows=row_result.get("rows"))
            self.sleep(0.8, 1.5)
            if not self._click_button("保存"):
                raise FlowError("STD_SAVE_MISS", "选择标品：未定位到「保存」按钮")
            self.sleep(1.5, 3)
            kind = self._kind()
            self.log.info("spec.dialog", f"保存后弹框类型: {kind}")
        if kind != "std-setting":
            self._dump("未进入标品设置")
            self._ensure_no_dialog(f"规格{guige}-异常收尾")
            raise FlowError("STD_SETTING_MISS", f"未进入标品设置弹框({kind})")
        self._dump("标品设置-初始")
        limit = self._rx_limit()
        count_text = str(count).strip()
        if (enforce_rx_limit and limit is not None and count_text.isdigit()
                and int(count_text) > limit):
            reason = f"药品处方限量最多{limit}盒装"
            self.log.warning("rx.spec_skipped", "最终件数超过处方限量，跳过该规格",
                             requested=count_text, limit=limit, guige=guige)
            self._close_std_setting_dialog(f"规格{guige}-处方限量跳过")
            return {"applied": False, "count": count_text,
                    "limit": limit, "reason": reason}

        # 件数：表格列头定位 → 直接填；不行再按标签填 → 再不行点「修改」后重试 → 最后改规格文本
        if not self._fill_col("件数", count):
            probe = self._locate(COL_FIELD_JS, label="件数", attempts=2, wait=0.2)
            skip = self._check_rx_limit_rejection(
                guige, count_text, enforce_rx_limit,
                hint=probe.get("cellText") or "",
                actual=probe.get("value") or "",
            )
            if skip:
                return skip

            if not self._fill_field("件数", count):
                probe = self._locate(COL_FIELD_JS, label="件数", attempts=2, wait=0.2)
                skip = self._check_rx_limit_rejection(
                    guige, count_text, enforce_rx_limit,
                    hint=probe.get("cellText") or "",
                    actual=probe.get("value") or "",
                )
                if skip:
                    return skip

                self._click_button("修改")
                self.sleep(0.8, 1.5)
                if not self._fill_col("件数", count):
                    self._js(BOX_COUNT_JS, count=count)
        self.sleep(0.3, 0.8)
        readback = self._locate(COL_FIELD_JS, label="件数", attempts=2, wait=0.2)
        actual = str(readback.get("value") or "").strip()
        if actual != count_text:
            hint = str(readback.get("cellText") or "")
            skip = self._check_rx_limit_rejection(
                guige, count_text, enforce_rx_limit,
                hint=hint, actual=actual,
            )
            if skip:
                return skip

            self._errors("标品设置-件数未生效")
            self._dump("标品设置-件数回读失败")
            self._ensure_no_dialog(f"规格{guige}-件数失败收尾")
            raise FlowError(
                "STD_COUNT_REJECTED",
                f"件数写入被拒绝：目标={count_text}，实际={actual or '(空)'}；"
                f"页面提示={hint[:100]}"
            )
        if not self._click_button("确定"):
            raise FlowError("STD_OK_MISS", "标品设置：未定位到「确定」按钮")
        if not self._wait_dialog_closed(6):
            self._errors("标品设置-错误提示")
            self._dump("标品设置-确定后未关闭")
            self._click_button("确定", attempts=2)
            if not self._wait_dialog_closed(4):
                self._dump("标品设置-兜底后仍未关闭")
                self._ensure_no_dialog(f"规格{guige}-失败收尾")
                raise FlowError("STD_DIALOG_STUCK", f"标品设置弹框未关闭（规格={count}）")
        self.log.info("spec.done", f"规格{guige} 件数={count} 已完成，弹框已关闭")
        self.sleep(1, 2)
        return {"applied": True, "count": count_text, "limit": limit, "reason": ""}

    def _click_row(self, *keys):
        """点唯一命中的结果行。严格唯一口径：0 条 / 多条都不点，由调用方报具体错误。

        返回 (ok, count, text)：count=最内层命中行数（ROW_JS 已滤掉容器行）；
        定位异常时 count=-1。
        """
        result = self._locate(ROW_JS, keys=[str(k) for k in keys])
        state = result.get("state")
        if state == "no-row":
            return False, 0, ""
        if state != "ok":
            self.log.warning("row.miss", "选结果行失败",
                             info=json.dumps(result, ensure_ascii=False)[:300])
            return False, -1, ""
        count = int(result.get("count", 1) or 1)
        text = result.get("text", "")
        if count > 1:
            return False, count, text
        if not self._click_mark("row", "1"):
            self.log.warning("row.click_failed", "行点击失败")
            return False, count, text
        self.log.info("row.clicked", f"已点中行: {text}")
        return True, count, text

    def _spec_input_ordinal(self, value):
        """按规格值找它在所有「请设置」输入框里的序号（1-based），找不到返回 None。"""
        values = [self._norm(v) for v in (self._spec_state().get("values") or [])]
        key = self._norm(value)
        for index, item in enumerate(values):
            if item and item == key:
                return index + 1
        return None

    def fill_specs(self, row, specs):
        """销售属性：逐个规格设置，并按处方限量跳过超限的最终规格。

        第一条规格仍要做「改值再改回」触发 SKU 图片渲染；这个临时件数不受
        处方限量约束，也不会进入最终上架规格。
        """
        approval = clean(row.get("批准文号"))
        manufacturer = clean(row.get("生产厂家"))
        product_spec = clean(row.get("商品规格"))
        multi = len(specs) > 1
        self.rx_limit = None
        # 先删掉页面上 Excel 没有的规格（如上一条商品留下的规格），
        # 之后再判断「已存在就跳过」才是干净状态
        # keep 只存 Excel 的盒装数字（1/3/5），匹配时按「数字 + 商品规格前缀」判定，
        # 不写死「盒装」——标品库包装单位可能是 瓶/板/袋…，页面实际是「X瓶装」而非「X盒装」。
        keep_nums = [clean(s.get("规格")) for s in specs if clean(s.get("规格"))]
        if keep_nums:
            self._delete_extra_specs(keep_nums, keep_pfx=product_spec)
        existing = [self._norm(v) for v in self._existing_spec_values()]
        self.log.info("spec.existing", f"页面已有规格值 {len(existing)} 个: "
                                       f"{[str(v) for v in self._existing_spec_values()]}")
        # 第一条规格即使页面已有也要设：它虽然存在，但 SKU 图片不会自动渲染，
        # 必须「件数改成别的值→确定→再改回」才能触发出来（与原 Selenium 版一致）
        need = []
        created_specs = []
        skipped_specs = []
        original_order = {id(spec): index for index, spec in enumerate(specs)}
        for index, spec in enumerate(specs):
            guige = clean(spec.get("规格"))
            if not guige:
                continue
            target = f"{product_spec} {guige}盒装" if product_spec else guige
            target_norm = self._norm(target)
            target_num = self._spec_box_num(target)
            exists = bool(target_norm) and any(
                target_norm == e or (len(target_norm) > 3 and target_norm in e)
                or (target_num and target_num == self._spec_box_num(e))
                for e in existing)
            workaround = (index == 0)
            if exists and not workaround:
                limit = self.rx_limit
                if limit is not None and guige.isdigit() and int(guige) > limit:
                    reason = f"药品处方限量最多{limit}盒装"
                    self.log.warning("rx.spec_skipped", "页面已有规格超过处方限量，跳过",
                                     requested=guige, limit=limit, spec=target)
                    skipped_specs.append({"spec": target, "reason": reason})
                else:
                    self.log.info("spec.skip", f"规格 {guige}（{target}）页面已有，跳过")
                    created_specs.append(spec)
                continue
            if exists:
                self.log.info("spec.rework", f"规格 {guige}（{target}）页面已有，需改值再改回触发图片")
            need.append((spec, guige, target, workaround, target_num))
        self.log.info("spec.plan", f"需设置规格 {len(need)} 个",
                      plan=[f"{t}{'[改值再改回]' if w else ''}" for _, _, t, w, _ in need])
        for position, (spec, guige, target, workaround, target_num) in enumerate(need, 1):
            self.log.info("spec.start", f"设置规格 {position}/{len(need)}: {guige} → {target}"
                                        f"{' [改值再改回]' if workaround else ''}")
            # 前一个规格被京东以处方限量拒绝后，限量已缓存；后续超限规格直接跳过，
            # 不再打开弹框、不再尝试写入件数。
            known_limit = self.rx_limit
            if (known_limit is not None and guige.isdigit()
                    and int(guige) > known_limit):
                reason = f"药品处方限量最多{known_limit}盒装"
                self.log.warning("rx.spec_skipped", "后续规格超过已知处方限量，直接跳过",
                                 requested=guige, limit=known_limit, spec=target)
                skipped_specs.append({"spec": target, "reason": reason})
                continue
            result = None
            if not multi:
                # 单规格：直接点第一个输入框，件数改值再改回
                alt = self._alt_count(guige)
                if alt:
                    self._set_one_spec(approval, guige, alt, manufacturer, ordinal=1,
                                       product_spec=product_spec, prefer_empty=False,
                                       enforce_rx_limit=False)
                    self.sleep(1.5, 3)
                result = self._set_one_spec(approval, guige, guige, manufacturer, ordinal=1,
                                            product_spec=product_spec, prefer_empty=False,
                                            enforce_rx_limit=True)
            elif workaround:
                # 改值再改回：件数先改成别的值 → 确定（SKU 图片这时才渲染）→ 再改回目标值
                alt = self._alt_count(guige)
                alt_target = f"{product_spec} {alt}盒装" if product_spec else alt
                # 已有规格反推精确产品变体：页面现有「20ml*2瓶 1盒装」→ 搜索条件用
                # 「20ml*2瓶」，避免 选择标品 里 2/3/6 瓶 3 条都用 20ml 搜出、取最深选错变体
                precise = ""
                for e in existing:
                    if target_num and target_num == self._spec_box_num(e):
                        precise = re.sub(r'\s*\d+\s*盒装\s*$', '', e).strip()
                        if precise:
                            break
                self.log.info("spec.rework", f"先设件数={alt} 触发 SKU 图片渲染，再改回 {guige}",
                              precise=precise or None)
                ordinal1 = self._spec_input_ordinal(target)
                prefer_empty = ordinal1 is None
                ordinal1 = ordinal1 or 1
                self._set_one_spec(approval, guige, alt, manufacturer, ordinal=ordinal1,
                                   product_spec=product_spec, prefer_empty=prefer_empty,
                                   spec_query=precise or None, enforce_rx_limit=False)
                self.sleep(1.5, 3)
                ordinal2 = self._spec_input_ordinal(alt_target) or ordinal1
                result = self._set_one_spec(approval, guige, guige, manufacturer, ordinal=ordinal2,
                                            product_spec=product_spec, prefer_empty=False,
                                            spec_query=precise or None, enforce_rx_limit=True)
            else:
                result = self._set_one_spec(approval, guige, guige, manufacturer, ordinal=position,
                                            product_spec=product_spec, enforce_rx_limit=True)
            if result and result.get("applied"):
                created_specs.append(spec)
            else:
                skipped_specs.append({
                    "spec": target,
                    "reason": (result or {}).get("reason") or "规格未成功设置",
                })
            self.log.info("spec.done", f"规格 {position}/{len(need)}({guige}) 已处理")

        if not created_specs and skipped_specs:
            limit_text = f"（最多{self.rx_limit}盒装）" if self.rx_limit is not None else ""
            specs_text = "、".join(item["spec"] for item in skipped_specs)
            raise FlowError(
                "RX_LIMIT_BLOCKED",
                f"所有规格超过药品处方限量{limit_text}；规格：{specs_text}"
            )
        if not need and not created_specs:
            return {"specsCreated": [], "specsSkipped": []}

        # 收尾再清一遍：第一条规格「改值再改回」会临时造出 Excel 没有的规格
        # （如 alt=2 盒装），以及被处方限量跳过的规格，这里统一删掉。
        created_specs.sort(key=lambda s: original_order.get(id(s), 0))
        created_nums = [clean(s.get("规格")) for s in created_specs if clean(s.get("规格"))]
        if created_nums:
            self._delete_extra_specs(created_nums, keep_pfx=product_spec)
        specs[:] = created_specs
        return {
            "specsCreated": [
                f"{product_spec} {clean(s.get('规格'))}盒装" if product_spec
                else clean(s.get("规格"))
                for s in created_specs
            ],
            "specsSkipped": skipped_specs,
        }

    def enable_merchant_sku(self):
        """SKU 详情：确保「商家SKU」列已显示。

        「其他信息」按钮和「商家SKU」勾选项都是**开关**：已开着/已勾选就别再点
        （实测：已经勾选上又点一下，列反而关了，后面 SKU 全填不上）。
        """
        result = self._js(CHECKBOX_JS, label="商家SKU")
        if result.get("state") != "ok":
            # SKU 表在页面下方且懒渲染，必须边滚边找（老工程是直接按 #skuTable 下的 XPath 点）
            if not self._click_button_scrolled("其他信息"):
                raise FlowError("OTHER_INFO_MISS", "未找到「其他信息」按钮")
            self.sleep(0.8, 1.5)
            result = self._js(CHECKBOX_JS, label="商家SKU")
        if result.get("state") != "ok":
            raise FlowError("MERCHANT_SKU_MISS", "「其他信息」浮层里找不到「商家SKU」勾选项")
        if result.get("checked"):
            self.log.info("sku.column_on", "「商家SKU」列已勾选，跳过")
        else:
            element = self._marked("cb", "商家SKU")
            if not element or element.click() is False:
                if not element or element.click(by_js=True) is False:
                    raise FlowError("MERCHANT_SKU_MISS", "「商家SKU」勾选项点击失败")
            self.sleep(0.6, 1.2)
            again = self._js(CHECKBOX_JS, label="商家SKU")
            if not again.get("checked"):
                self.log.warning("sku.column_off", "「商家SKU」点击后仍未勾选",
                                 info=json.dumps(again, ensure_ascii=False)[:300])
            else:
                self.log.info("sku.column_on", "「商家SKU」列已勾选")
        # 浮层会遮挡后续操作，必须收掉
        self.press_escape()
        self.sleep(0.5, 1)
        return True

    # SKU 表的列容器类名 → 列头文字（结构没命中时退回按列头定位）
    _SKU_COLUMNS = {
        "shop-jd-price": "京东价",
        "shop-inventory": "库存",
        "shop-sku": "商家SKU",
    }

    def _fill_sku_cell(self, cls, row_index, value):
        """按老工程的结构填 SKU 表单元格；结构没命中再退回按列头定位。"""
        # 勾过「商家SKU」列展示后，需要的列就都渲染出来了，直接定位即可——
        # 不再横向滚动（滚走反而会让别的列移出视口）
        result = self._locate(SKU_CELL_JS, attempts=6, row=row_index, cls=cls)
        if result.get("state") != "ok":
            # 这里刻意**不做**按列头兜底：SKU 表的行是按 div 网格排的，按列头算出的
            # 列序号不可靠，实测把库存写进了「规格名」输入框。宁可不填也不能写错列——
            # 与老工程一致（它的 XPath 不存在时直接跳过）。
            self.log.warning("sku.cell_miss", f"SKU 第{row_index}行 {cls} 未定位，跳过不填",
                             info=json.dumps(result, ensure_ascii=False)[:600])
            return False
        element = self._marked("cell", cls)
        if not element:
            return False
        try:
            element.input(str(value), clear=True)
            element.run_js("this.blur()")
        except Exception:
            pass
        time.sleep(0.2)
        actual = self._read_value(element)
        if str(value) not in actual:
            # 受控组件吞输入：走原生 setter 兜底
            self._js_keep(SET_VALUE_JS, value=str(value))
            time.sleep(0.2)
            actual = self._read_value(element)
        if str(value) not in actual:
            self.log.warning("sku.cell_mismatch", f"SKU 第{row_index}行 {cls} 写入未生效",
                             expected=str(value), actual=actual[:30])
            return False
        # 日志说中文列名：shop-sku 看着像 SKU 编码，其实是「商家SKU」列
        self.log.info("sku.cell_filled",
                      f"已填 SKU 第{row_index}行 {self._SKU_COLUMNS.get(cls, cls)} = {value}")
        return True

    def _fill_sku_inventory(self, row_index, value):
        """库存：直接填「改后库存」列的输入框（最终值，非增量）。

        shop-inventory 容器里只有「增减」按钮和文本、没有 input（实测），
        点「增减」弹出的增量输入也不是我们要的口径；「改后库存」列直接写
        Excel 的库存值最直接。
        """
        result = self._locate(AFTER_STOCK_JS, attempts=6, row=row_index)
        if result.get("state") != "ok":
            self.log.warning("sku.cell_miss",
                             f"SKU 第{row_index}行 改后库存 未定位，跳过不填",
                             info=json.dumps(result, ensure_ascii=False)[:600])
            return False
        element = self._marked("cell", "改后库存")
        if not element:
            return False
        try:
            element.input(str(value), clear=True)
            element.run_js("this.blur()")
        except Exception:                                  # noqa: BLE001
            pass
        time.sleep(0.2)
        actual = self._read_value(element)
        if str(value) not in actual:
            self._js_keep(SET_VALUE_JS, value=str(value))
            time.sleep(0.2)
            actual = self._read_value(element)
        if str(value) not in actual:
            self.log.warning("sku.cell_mismatch",
                             f"SKU 第{row_index}行 改后库存 写入未生效",
                             expected=str(value), actual=actual[:30])
            return False
        self.log.info("sku.cell_filled",
                      f"已填 SKU 第{row_index}行 改后库存 = {value}")
        return True

    def fill_sku_rows(self, specs):
        """SKU 详情逐行填 京东价 / 库存 / 商家SKU（老工程 fill_sku_detail 同口径）。

        每行取该规格自己的数据；老工程三个字段都填，之前只填了京东价和商家SKU，
        漏了库存。
        """
        base_sku = clean(specs[0].get("商家sku")) if specs else ""
        for index, spec in enumerate(specs, 1):
            guige = clean(spec.get("规格"))
            price = clean(spec.get("价格"))
            stock = clean(spec.get("库存"))
            # 该行没有商家sku 时用首行 base 拼盒装数（如 901493-3）
            sku_value = (clean(spec.get("商家sku"))
                         or (f"{base_sku}-{guige}" if base_sku and guige else base_sku))
            self.log.info("sku.row", f"SKU行 规格={guige} 京东价={price} 库存={stock} "
                                     f"商家SKU={sku_value}")
            if price:
                self._fill_sku_cell("shop-jd-price", index, price)
            if stock:
                self._fill_sku_inventory(index, stock)
            if sku_value:
                self._fill_sku_cell("shop-sku", index, sku_value)
            self.sleep(0.3, 0.6)
        return True

    @staticmethod
    def _option_hints(option):
        """选项文字的备用匹配词：精确/全称不中时用更短的关键词再试。"""
        text = str(option).strip()
        hints = []
        for suffix in ("发货", "模板", "配送", "快递"):
            if text.endswith(suffix) and len(text) > len(suffix) + 1:
                hints.append(text[:-len(suffix)])
        if len(text) > 4:
            hints.append(text[:4])
        return hints

    def select_dropdown(self, label, option, scope=None):
        """下拉框：按标签点开 → 选 option（已是目标值就跳过）。"""
        result = None
        for attempt in range(8):
            result = self._js(DROPDOWN_JS, label=label, scope=scope or "")
            if result.get("state") == "ok":
                break
            # 区块懒渲染（商品物流在页面很下面），往下滚一屏再试
            scroll = self._js(SCROLL_JS, text=label)
            self.log.warning("dropdown.miss", f"下拉[{label}] 第{attempt + 1}次未定位",
                             state=result.get("state"), scroll=scroll.get("state"))
            if scroll.get("bottom") and scroll.get("state") != "found":
                break
            self.sleep(0.6, 1.2)
        if not result or result.get("state") != "ok":
            self.log.warning("dropdown.miss", f"下拉[{label}] 定位失败",
                             info=json.dumps(result, ensure_ascii=False)[:400])
            return False
        self.log.info("dropdown.found", f"下拉[{label}] 已定位",
                      cls=result.get("cls"), scopeUsed=result.get("scopeUsed"))
        if option in (result.get("trigText") or ""):
            self.log.info("dropdown.skip", f"下拉[{label}] 已是 {option}，跳过")
            return True
        if not self._click_mark("dd", label):
            self.log.warning("dropdown.open_failed", f"下拉[{label}] 点开失败")
            return False
        wants = [option]
        for hint in self._option_hints(option):
            if hint not in wants:
                wants.append(hint)
        found = None
        for attempt in range(3):
            self.sleep(0.8, 1.2)
            found = self._js(SELECT_OPTION_JS, texts=wants)
            if found.get("state") == "ok":
                break
            self.log.warning("dropdown.option_miss", f"选项[{option}] 第{attempt + 1}次未找到",
                             info=json.dumps(found, ensure_ascii=False)[:400])
            if attempt < 2:
                # 面板可能没被点开：查 aria-expanded 后用 JS 派发鼠标事件补点开
                opened = self._js(DROPDOWN_OPEN_JS, label=label)
                self.log.info("dropdown.reopen", f"下拉[{label}] 补点开",
                              state=opened.get("state"))
        if not found or found.get("state") != "ok":
            return False
        if not self._click_mark("opt", found.get("via")):
            self.log.warning("dropdown.option_click_failed", f"选项[{option}] 点击失败")
            return False
        self.log.info("dropdown.selected", f"已选 下拉[{label}] = {found.get('via')}")
        self.sleep(0.4, 0.9)
        return True

    def _verify_publish(self, publish):
        """点击保存/提交并上架后，**必须进入成功页才算成功**。

        成功判据（唯一）：
          1) 跳到发布成功页（URL 含 publish-success，页面「商品提交成功」）；或
          2) 页面出现成功提示（商品提交成功/发布成功/上架成功/保存成功…）。
        其余一律不算成功：
          - 数据不合格弹错误提示（必填/不能为空/失败/违规…）→ 失败；
          - 跳到其它页（如 popPublish）但仍未到成功页 → 失败（未确认成功）；
          - 超时无明确成功也无错误 → 失败。
        """
        deadline = time.monotonic() + 12
        panel_pending = False
        while time.monotonic() < deadline:
            feedback = self._js(PUBLISH_ERRORS_JS)
            details = feedback.get("errors") or []
            if details:
                messages = list(dict.fromkeys(
                    f"{item['field']}：{item['message']}" if item.get("field") else item["message"]
                    for item in details
                ))
                return False, {"reason": "京东报错反馈: " + "；".join(messages),
                               "errors": details}
            panel_pending = bool(feedback.get("panelFound"))
            # 面板详情异步加载时，不以通用标题提前结束。
            if not panel_pending:
                errs = self._js(ERRORS_JS).get("msgs") or []
                if errs:
                    return False, {"reason": "京东拦截: " + "；".join(errs[:5]),
                                   "errors": errs[:5]}
            url = (self.page.url or "")
            # 2) 成功页 URL（DevTools 实测：wares.jdmjd.com/ware/publish-success?wareId=…）
            if publish and "publish-success" in url:
                return True, self._pub_evidence(url, "发布成功页(确证)")
            # 3) 成功提示文字（商品提交成功/发布成功/上架成功/保存成功…）
            oks = self._js(SAVE_SUCCESS_JS).get("msgs") or []
            if oks:
                return True, {"toast": oks[0], "url": url[:80]}
            time.sleep(0.6)
        self._errors("提交后错误提示")
        if panel_pending:
            return False, {"reason": "报错反馈面板已出现，但未读取到具体原因"}
        return False, {"reason": "提交后未见成功页(publish-success)或成功提示，未确认上架成功"}

    def _pub_evidence(self, url, kind):
        """抓取页面标题与主标题作为成功判据证据（写进日志便于核对是否真上架）。"""
        try:
            title = (self.page.title or "")[:60]
        except Exception:
            title = ""
        heading = self._js(r"""(function(){
          const c = [...document.querySelectorAll('h1,h2,h3,.title,.success-title')]
            .filter(n => { const r = n.getBoundingClientRect();
              return r.width > 0 && r.height > 0; })
            .map(n => (n.innerText || n.textContent || '').replace(/\s+/g, ' ').trim())
            .filter(t => t && t.length <= 40);
          return {h: c[0] || ''};
        })()""").get("h") or ""
        return {"kind": kind, "url": url[:80], "title": title, "heading": heading}

    def save(self, publish: bool = False):
        """点底部按钮：publish=True 点「提交并上架」直接上架；默认只点「保存」存草稿。

        点完会校验是否真的成功：京东若因数据不合格弹错误提示（仍停在编辑页），
        则抛 FlowError，由 main 记成「上传失败」，而不是误记成功往下走。
        """
        target = "提交并上架" if publish else "保存"
        self.log.info("form.saving", f"点击「{target}」")
        # 按钮在页面最底部，同样要边滚边找
        if not self._click_button_scrolled(target):
            raise FlowError("SAVE_MISS", f"未找到「{target}」按钮")
        self.sleep(2, 4)
        # 「提交并上架」可能再弹一次确认框，点掉「确定」
        if publish and self._locate(BUTTON_JS, attempts=4, text="确定").get("state") == "ok":
            self._click_button("确定")
        ok, info = self._verify_publish(publish)
        if not ok:
            raise FlowError("PUBLISH_FAILED", info.get("reason", "提交未确认成功"))
        self.log.info("form.saved", f"已{target}",
                      **{k: str(v)[:80] for k, v in info.items()})
        return True


    def dismiss_fit_modal(self) -> bool:
        """关闭京东 fit-modal「知道了」提示弹窗；关过就标记下一条必须重新导航。"""
        closed = self.page.run_js(r"""
          (() => {
            const body = document.querySelector('.fit-modal-confirm-body');
            if (!body) return false;
            const btn = [...document.querySelectorAll('.fit-modal-confirm-btns button')]
              .find(b => (b.innerText || '').indexOf('知道了') >= 0);
            if (!btn) return false;
            btn.click();
            return true;
          })()
        """)
        if closed:
            self._dirty_page = True
            self.log.info("dialog.fit_dismissed", "已关闭 fit-modal 提示弹窗")
            self.sleep(0.3, 0.6)
        return bool(closed)

    def dismiss_leave_modal(self):
        """尽力点掉可能存在的原生离开确认框（beforeunload 弹出的浏览器对话框）。

        正常情况 clear_beforeunload_guard 已在登录时阻止守卫注册，这里只是兜底：
        handle_alert 默认 timeout=None 不等待，无弹框时直接返回不报错。
        """
        try:
            self.page.handle_alert(accept=True)
        except Exception:
            pass


    def clear_beforeunload_guard(self):
        """Clear JD's form navigation guard before returning to categories.

        JD 用 addEventListener('beforeunload'/'unload')（React useBeforeUnload /
        Prompt）挂「离开此页」确认，window.onbeforeunload=null 清不掉它。这里覆盖
        window.addEventListener 让这类监听器根本注册不进去，并注入到每个新文档
        （含新开标签页），须在表单注册守卫【之前】调用才有效。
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
            # 当前文档：直接覆盖（属性式 handler 立刻失效；已用 addEventListener
            # 注册的旧 handler 不在本次范围，靠下面的注入防未来的）
            self.page.run_js(override)
        except Exception as exc:
            self.log.warning('navigation', f'clear beforeunload failed, continuing: {exc}')
        # 注入到之后加载的每个新文档/新标签页，在京东脚本执行前就拦掉注册。
        # 用 DrissionPage 的 add_init_js（内部走 Page.addScriptToEvaluateOnNewDocument，
        # 参数名为 source），避免手写 scriptSource 触发 CDP 参数校验报错。
        try:
            self.page.add_init_js(override)
        except Exception as exc:
            self.log.warning('navigation', f'inject beforeunload guard failed: {exc}')


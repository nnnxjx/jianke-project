"""从 jd-health-create-dpage 复用的标品库查询、采集与打开建品页逻辑。"""
from __future__ import annotations

import json
import random
import time
import requests

from modules.catalog import FlowError
from modules.selectors import (
    BUILD_JS,
    CLEAR_MARKS,
    CLEAR_MARKS_JS,
    ERROR_WATCH_READ_JS,
    ERROR_WATCH_START_JS,
    PAGINATION_JS,
    PRODUCT_DATA_API_URL,
    QUERY_JS,
    RESULT_ROW_JS,
    SEARCH_ROWS_JS,
    SET_VALUE_JS,
    SHOP_NAME_LOC,
    STD_LIB_URL,
    STD_SEARCH_CHECK_JS,
    STD_SEARCH_FIELD_JS,
)

_CLEAR = CLEAR_MARKS_JS.replace("__MARKS__", json.dumps(list(CLEAR_MARKS)))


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


class HealthPage:
    def __init__(self, page, logger, timeout=40):
        self.browser = page                 # ChromiumPage（浏览器级，用于切标签页）
        self.page = page                    # 当前操作的标签页
        self.log = logger
        self.timeout = timeout
        self.search_results = []            # 最近一次标品库查询跨页采集的全部结果行
        self._product_details = {}          # 商品详情接口缓存：同一商品整行只请求一次
        self._error_watch_step = ""         # 当前错误监听所属步骤
        self._error_watch_logged = set()    # 已写日志的错误，避免轮询时重复打印
        self._dirty_page = False            # 上一条商品是否留下弹窗/页面污染
        self._current_product_id = ""       # 当前行商品ID，用于复用商品详情缓存

    def reset_product_context(self, product_id):
        """每条商品开始时重置行级上下文，避免跨商品串用。"""
        self._current_product_id = str(product_id or "").strip()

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

    def _product_detail(self, product_id):
        product_id = str(product_id or "").strip()
        if product_id not in self._product_details:
            self._product_details[product_id] = fetch_product_detail(product_id)
        return self._product_details[product_id]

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

    def _navigate_to_std_lib(self):
        # 在导航发出前接管可能阻塞 page.get 的浏览器离开确认。
        self.page.set.auto_handle_alert(True, accept=True)
        try:
            self.page.get(STD_LIB_URL)
        finally:
            self.page.set.auto_handle_alert(None)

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
        self._navigate_to_std_lib()

        if self._wait_std_lib_ready(3):
            return True

        # 只有第一次没进去/没渲染好，才重试第二次
        self.log.warning("std.retry", "首次导航未就绪，可能被离开确认拦截，重试一次")
        self._navigate_to_std_lib()

        if self._wait_std_lib_ready(3):
            return True

        raise FlowError(
            "STD_NAV_FAIL",
            f"未能进入药品标品库或查询表单未就绪，当前URL: "
            f"{(self.page.url or '')[:120]}",
        )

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
        return last_criteria["approval"]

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
        """短暂检查当前标签页是否已有原生离开确认框。"""
        try:
            self.page.handle_alert(accept=True, timeout=0)
        except Exception:
            pass

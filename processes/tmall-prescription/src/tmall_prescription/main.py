"""Tmall prescription review, callback, and pending prescription submission."""

from __future__ import annotations

import json
import multiprocessing
import os
import random
import re
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from common.service import service  # noqa: E402
from common.utils.driver import Driver, undriver_detection  # noqa: E402
from douyin_prescription.main import (  # noqa: E402
    DEFAULT_SERVICE_URL,
    ApprovedOrder,
    PrescriptionApiClient,
    _browser_session_alive,
    _int_value,
    build_submit_payload,
)


PAGE_URL = "https://alihealth.taobao.com/b2c_sellercenter/citybuy/citybutlistnew"
WORKBENCH_HOME_URL = "https://myseller.taobao.com/home.htm/QnworkbenchHome/"
LOGIN_REDIRECT_HOME_MARKER = "myseller.taobao.com/home.htm/qnworkbenchhome"
PLATFORM = "tmall"
ROW_SELECTOR = "tr.next-table-row"


def _clean(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() in {"none", "null", "nan"} else text


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _without_empty_fields(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Omit values that were not collected while preserving valid zero values."""
    return {
        key: value
        for key, value in payload.items()
        if value is not None
        and (not isinstance(value, str) or bool(_clean(value)))
        and (not isinstance(value, (list, tuple, dict)) or bool(value))
    }


def _field_snapshot(
    detail: Mapping[str, Any], payload: Mapping[str, Any]
) -> dict[str, Any]:
    prescription = detail.get("prescription", {})
    if not isinstance(prescription, Mapping):
        prescription = {}
    return {
        "thirdOrderCode": payload.get("thirdOrderCode"),
        "prescriptionCode": payload.get("prescriptionCode"),
        "patientName": payload.get("patientName"),
        "gender": payload.get("gender"),
        "age": payload.get("age"),
        "diagnosis": payload.get("diagnosis"),
        "prescriptionFile": payload.get("prescriptionFile"),
        "productCount": len(payload.get("productList", []))
        if isinstance(payload.get("productList"), list)
        else 0,
        "listStatus": prescription.get("auditStatus"),
        "shopName": payload.get("shopName"),
        "platform": payload.get("platform"),
    }


class TmallPrescription:
    """Drive one Tmall merchant account through audit and collection phases."""

    def __init__(
        self,
        account: Mapping[str, Any],
        *,
        api_client: PrescriptionApiClient | None = None,
        browser: Any | None = None,
        page_url: str = PAGE_URL,
    ) -> None:
        self.account = dict(account)
        self.platform = PLATFORM
        self.shop_name = _clean(self.account.get("shopName"))
        self.shop_name_source = "配置" if self.shop_name else ""
        self.page_shop_name = ""
        self.shop_id = _clean(self.account.get("shopId"))
        self._stage = "初始化"
        self.profile_name = self._safe_profile_name(self.account)
        self.page_url = page_url
        self.api = api_client or PrescriptionApiClient(
            self.account.get("serviceUrl", DEFAULT_SERVICE_URL)
        )
        self.browser = browser
        self.driver = Driver(browser) if browser is not None else None

    @staticmethod
    def _safe_profile_name(account: Mapping[str, Any]) -> str:
        value = _clean(
            account.get("profileName")
            or account.get("username")
            or account.get("shopName")
        ) or "default"
        value = re.sub(r"[<>:\"/\\|?*\s]+", "_", value)
        return re.sub(r"_+", "_", value).strip("_") or "default"

    @staticmethod
    def _random_wait() -> None:
        time.sleep(random.uniform(1.0, 3.0))

    @staticmethod
    def _exception_text(exc: BaseException) -> str:
        text = _clean(str(exc))
        if not text or text.lower() in {"message:", "message: none", "none"}:
            return "<空异常信息>"
        return text

    def _browser_diagnostics(self) -> dict[str, Any]:
        diagnostics: dict[str, Any] = {
            "url": "",
            "orderInputExists": False,
            "auditStatusExists": False,
            "rowCount": 0,
        }
        if self.browser is None:
            return diagnostics
        try:
            diagnostics["url"] = str(getattr(self.browser, "current_url", ""))
        except Exception:
            pass
        try:
            diagnostics["orderInputExists"] = bool(
                self.browser.find_elements(By.ID, "orderId")
            )
            diagnostics["auditStatusExists"] = bool(
                self.browser.find_elements(By.ID, "auditStatus")
            )
            diagnostics["rowCount"] = len(
                self.browser.find_elements(By.CSS_SELECTOR, ROW_SELECTOR)
            )
        except Exception as exc:
            diagnostics["probeError"] = self._exception_text(exc)
        return diagnostics

    def _log_failure(self, prefix: str, exc: BaseException) -> None:
        print(
            f"{prefix}: 阶段={self._stage}; 异常类型={type(exc).__name__}; "
            f"异常信息={self._exception_text(exc)}; "
            f"页面诊断={_json(self._browser_diagnostics())}"
        )
        print(traceback.format_exc().rstrip())

    def _ensure_browser(self) -> None:
        if self.browser is None:
            profile_dir_name = f"tmall_prescription_{self.profile_name}"
            local_appdata = os.environ.get("LOCALAPPDATA") or ""
            profile_path = os.path.join(local_appdata, "Chromium", profile_dir_name)
            print(
                f"[天猫处方] 使用持久化浏览器凭证目录: {profile_path}; "
                f"profileName={self.profile_name}"
            )
            self.browser = undriver_detection(
                profile_dir_name,
                allow_third_party_cookies=True,
                restore_session=True,
            )
            self.driver = Driver(self.browser)
        print(f"[天猫处方] 打开天猫工作台首页获取店铺名称: {WORKBENCH_HOME_URL}")
        self.browser.get(WORKBENCH_HOME_URL)
        WebDriverWait(self.browser, 300).until(self._workbench_shop_ready)
        page_shop_name = self._read_page_shop_name()
        if not page_shop_name:
            raise RuntimeError("天猫工作台首页未获取到店铺名称")
        self.page_shop_name = page_shop_name
        self.shop_name = page_shop_name
        self.shop_name_source = "工作台首页"
        print(f"[天猫处方] 工作台首页店铺名称: {self.page_shop_name}")
        print(f"[天猫处方] 跳转天猫处方页面: {self.page_url}")
        self.browser.get(self.page_url)
        WebDriverWait(self.browser, 300).until(self._prescription_page_ready)
        self._random_wait()

    @staticmethod
    def _prescription_page_ready(browser: Any) -> bool:
        current_url = str(getattr(browser, "current_url", "")).lower()
        return (
            "login" not in current_url
            and bool(browser.find_elements(By.ID, "orderId"))
            and bool(
                browser.find_elements(
                    By.XPATH,
                    '//button[normalize-space()="搜索" or .//*[normalize-space()="搜索"]]',
                )
            )
        )

    def _workbench_shop_ready(self, browser: Any) -> bool:
        current_url = str(getattr(browser, "current_url", "")).lower()
        if "login" in current_url:
            return False
        if LOGIN_REDIRECT_HOME_MARKER not in current_url:
            return False
        if self._read_page_shop_name():
            return True
        return False

    def _read_page_shop_name(self) -> str:
        selectors = (
            "[class*='ShopInfo_name__']",
            ".drone-b2c-pc-shell-header__user-name-txt",
            "[class*='shop-name']",
            "[class*='shopName']",
            "[class*='seller-name']",
            "[class*='sellerName']",
        )
        for selector in selectors:
            for element in self.browser.find_elements(By.CSS_SELECTOR, selector):
                try:
                    value = _clean(element.text)
                    if value:
                        return value
                except StaleElementReferenceException:
                    continue
        for element in self.browser.find_elements(
            By.CSS_SELECTOR, ".drone-b2c-pc-shell-header__user-faceimg[title]"
        ):
            try:
                value = _clean(element.get_attribute("title"))
                if value:
                    return value
            except StaleElementReferenceException:
                continue
        return ""

    def start(self) -> dict[str, int]:
        self._stage = "打开天猫处方列表页"
        self._ensure_browser()
        if not self.page_shop_name:
            raise RuntimeError("当前页面未获取到店铺名称，已中止流程以防止误审核")
        print(
            f"[天猫处方] 当前店铺名称: {self.shop_name}; 来源={self.shop_name_source}"
        )
        print(
            "[天猫处方] 列表页已确认字段: "
            "订单号、订单创建时间、商品名称、数量、SKU、买家昵称、订单来源、审核状态"
        )
        print("[天猫处方] 图片弹窗确认字段: 处方图片、通过、拒绝、取消")
        summary = {
            "approved": 0,
            "rejected": 0,
            "callbacks": 0,
            "submitted": 0,
            "failed": 0,
        }

        self._stage = "拉取已审核待回调订单"
        print(
            "[天猫处方] approvedOrders 请求参数: "
            f"baseUrl={getattr(self.api, 'base_url', '<injected>')}, "
            f"platform={self.platform}, "
            f"shopName={self.shop_name}, limit=1000"
        )
        approved_orders = self.api.approved_orders(self.platform, self.shop_name)
        print(f"[天猫处方] approvedOrders 拉取数量: {len(approved_orders)}")
        for order in approved_orders:
            if not order.third_order_code:
                continue
            try:
                self._stage = f"审核订单 {order.third_order_code}"
                detail = self.search_and_review_order(order)
                if detail is not None:
                    status = _int_value(order.audit_status)
                    if status == 2:
                        summary["approved"] += 1
                    elif status == 6:
                        summary["rejected"] += 1
                callback_payload = {
                    "platform": self.platform,
                    "thirdOrderCode": order.third_order_code,
                }
                self._stage = f"上报审核回调 {order.third_order_code}"
                print(f"[天猫处方] consumeCallback 上报数据: {_json(callback_payload)}")
                self.api.consume_callback(order.third_order_code, self.platform)
                summary["callbacks"] += 1
            except Exception as exc:
                summary["failed"] += 1
                self._log_failure(
                    f"[天猫处方] 订单 {order.third_order_code} 审核/回调失败", exc
                )
            finally:
                self._close_detail()

        print("[天猫处方] 审核及回调阶段完成，开始拉取待审核处方")
        self._stage = "初始化待审核处方流程"
        pending_details = iter(self.iter_pending_details())
        while True:
            try:
                detail = next(pending_details)
            except StopIteration:
                break
            except Exception as exc:
                summary["failed"] += 1
                self._log_failure("[天猫处方] 待审核流程失败", exc)
                break
            try:
                self._stage = "组装并上报待审核处方"
                payload = self._build_submit_payload(detail)
                print(
                    f"[天猫处方] 处方采集数据: {_json(_field_snapshot(detail, payload))}"
                )
                print(f"[天猫处方] submit 候选上报数据: {_json(payload)}")
                print(f"[天猫处方] submit 正式上报数据: {_json(payload)}")
                self.api.submit(payload)
                summary["submitted"] += 1
            except Exception as exc:
                summary["failed"] += 1
                self._log_failure("[天猫处方] 待审核处方提交失败", exc)
            finally:
                self._close_detail()
        print(f"[天猫处方] 流程完成: {_json(summary)}")
        return summary

    def search_and_review_order(self, order: ApprovedOrder) -> Mapping[str, Any] | None:
        self.search_order(order.third_order_code)
        row_data = self._find_order_row(order.third_order_code)
        if row_data is None:
            print(f"[天猫处方] 未找到订单 {order.third_order_code} 对应处方")
            return None
        if _clean(row_data.get("orderId")) != order.third_order_code:
            raise RuntimeError(
                f"搜索结果订单号不匹配: expected={order.third_order_code}, "
                f"actual={row_data.get('orderId')!r}"
            )
        self._open_prescription(order.third_order_code)
        detail = self.collect_detail(row_data)
        audit_status = _int_value(order.audit_status)
        action = {2: ("审核通过", "通过"), 6: ("驳回", "拒绝")}.get(audit_status)
        if action is None:
            raise ValueError(f"不支持的 auditStatus: {order.audit_status!r}")
        if not self._has_visible_button(action):
            completed_statuses = {
                2: ("审核通过", "已通过", "审核完成"),
                6: ("驳回", "已驳回", "拒绝"),
            }[audit_status]
            if any(
                status in _clean(row_data.get("auditStatus"))
                for status in completed_statuses
            ):
                return detail
            raise RuntimeError(f"审核抽屉中不存在可操作按钮: {'/'.join(action)}")
        self._click_dialog_button(action)
        self._wait_audit_completed()
        return detail

    def _build_submit_payload(
        self, detail: Mapping[str, Any]
    ) -> dict[str, Any]:
        payload = build_submit_payload(
            detail,
            shop_name=self.shop_name,
            platform=self.platform,
            shop_id=self.shop_id,
        )
        if not payload.get("prescriptionCode") and payload.get("thirdOrderCode"):
            payload["prescriptionCode"] = payload["thirdOrderCode"]
        return _without_empty_fields(payload)

    def search_order(self, order_id: str) -> None:
        input_el = WebDriverWait(self.browser, 20).until(
            EC.presence_of_element_located((By.ID, "orderId"))
        )
        input_el.click()
        input_el.send_keys(Keys.CONTROL, "a")
        input_el.send_keys(str(order_id))
        self._random_wait()
        self._click_search()
        WebDriverWait(self.browser, 30).until(
            lambda browser: bool(self._row_snapshots(order_id))
            or "暂无" in browser.find_element(By.TAG_NAME, "body").text
        )
        self._random_wait()

    def _click_search(self) -> None:
        buttons = self.browser.find_elements(
            By.XPATH,
            '//button[normalize-space()="搜索" or .//*[normalize-space()="搜索"]]',
        )
        if not buttons:
            raise RuntimeError("搜索按钮不存在")
        buttons[-1].click()
        self._random_wait()

    def _row_snapshots(self, order_id: str = "") -> list[dict[str, str]]:
        return self.browser.execute_script(
            """
            const orderId = arguments[0];
            const grouped = [];
            let current = null;
            for (const row of document.querySelectorAll('tr.next-table-row')) {
                const cells = {};
                row.querySelectorAll(':scope > td[data-next-table-col]').forEach(td => {
                    cells[td.getAttribute('data-next-table-col')] = td.innerText.trim();
                });
                const rowOrderId = cells['0'] || '';
                if (rowOrderId) {
                    current = {
                        orderId: rowOrderId,
                        productName: cells['2'] || '',
                        quantity: cells['3'] || '',
                        sku: cells['4'] || '',
                        auditStatus: cells['7'] || '',
                        products: [],
                    };
                    grouped.push(current);
                }
                if (!current) continue;
                if (cells['2']) {
                    current.products.push({
                        productName: cells['2'],
                        quantity: cells['3'] || '',
                        sku: cells['4'] || '',
                    });
                }
            }
            return grouped
                .filter(row => !orderId || row.orderId === orderId)
                .map(row => ({
                    ...row,
                    products: JSON.stringify(row.products),
                }));
            """,
            str(order_id),
        )

    def _find_order_row(self, order_id: str) -> dict[str, str] | None:
        rows = self._row_snapshots(order_id)
        return rows[0] if rows else None

    def _open_prescription(self, order_id: str) -> None:
        clicked = self.browser.execute_script(
            """
            const orderId = arguments[0];
            const rows = Array.from(document.querySelectorAll('tr.next-table-row'));
            const row = rows.find(item =>
                item.querySelector('td[data-next-table-col="0"]')?.innerText.trim() === orderId
            );
            const button = Array.from(row?.querySelectorAll('button') || [])
                .find(item => item.innerText.includes('查看处方'));
            if (!button) return false;
            button.click();
            return true;
            """,
            str(order_id),
        )
        if not clicked:
            raise RuntimeError(f"订单 {order_id} 的查看处方按钮不存在")
        self._detail_container()
        self._random_wait()

    def _detail_container(self) -> Any:
        return WebDriverWait(self.browser, 30).until(
            EC.visibility_of_element_located(
                (
                    By.XPATH,
                    '//*[@role="dialog" or contains(@class,"next-dialog") or '
                    'contains(@class,"next-drawer")][.//img]',
                )
            )
        )

    @staticmethod
    def _read_label_value(container: Any, labels: Sequence[str]) -> str:
        for label in labels:
            elements = container.find_elements(
                By.XPATH,
                f'.//*[normalize-space()="{label}" or normalize-space()="{label}：" '
                f'or normalize-space()="{label}:"]',
            )
            for element in elements:
                siblings = element.find_elements(By.XPATH, "./following-sibling::*[1]")
                if siblings and _clean(siblings[0].text):
                    return _clean(siblings[0].text)
        text = _clean(container.text)
        for label in labels:
            match = re.search(rf"{re.escape(label)}\s*[：:]\s*([^\s]+)", text)
            if match:
                return _clean(match.group(1))
        return ""

    def collect_detail(self, row_data: Mapping[str, str]) -> dict[str, Any]:
        container = self._detail_container()
        order_id = _clean(row_data.get("orderId"))
        prescription_code = self._read_label_value(
            container, ("处方编号", "处方单编号", "处方号")
        )
        patient = {
            "name": self._read_label_value(
                container, ("用药人姓名", "患者姓名", "姓名")
            ),
            "gender": self._read_label_value(
                container, ("用药人性别", "患者性别", "性别")
            ),
            "age": self._read_label_value(
                container, ("用药人年龄", "患者年龄", "年龄")
            ),
        }
        diagnosis = self._read_label_value(
            container, ("主诉", "诊断结果", "临床诊断", "诊断")
        )
        images: list[str] = []
        for image in container.find_elements(By.CSS_SELECTOR, "img"):
            for attr in ("currentSrc", "src", "data-src", "data-original"):
                src = _clean(image.get_attribute(attr))
                if src.startswith(("http://", "https://")) and src not in images:
                    images.append(src)

        products = self._collect_products(container)
        if not products:
            products = self._row_products_fallback(row_data)
        return {
            "prescription": {
                "prescriptionNo": prescription_code,
                "orderId": order_id,
                "prescriptionPic": images,
                "drugInfos": products,
                "auditStatus": _clean(row_data.get("auditStatus")),
            },
            "consultationInfo": {
                "PatientInfo": {"PatientData": patient},
                "ConsultationInfo": {"DiseaseDetail": diagnosis},
            },
        }

    @staticmethod
    def _row_products_fallback(row_data: Mapping[str, Any]) -> list[dict[str, Any]]:
        raw_products = row_data.get("products")
        if isinstance(raw_products, str):
            try:
                raw_products = json.loads(raw_products)
            except (TypeError, ValueError):
                raw_products = []
        if not isinstance(raw_products, list):
            raw_products = []
        if not raw_products and _clean(row_data.get("productName")):
            raw_products = [row_data]
        return [
            {
                "productName": _clean(item.get("productName")),
                "skuDetail": [{"value": _clean(item.get("sku"))}],
                "skuNum": _clean(item.get("quantity")),
                "useInfo": "",
            }
            for item in raw_products
            if isinstance(item, Mapping) and _clean(item.get("productName"))
        ]

    @staticmethod
    def _collect_products(container: Any) -> list[dict[str, Any]]:
        for table in container.find_elements(By.CSS_SELECTOR, "table"):
            headers = [
                _clean(item.text)
                for item in table.find_elements(By.CSS_SELECTOR, "thead th")
            ]
            if not any(label in headers for label in ("药品名称", "商品名称", "宝贝")):
                continue
            indexes = {header: pos for pos, header in enumerate(headers)}
            products = []
            for row in table.find_elements(By.CSS_SELECTOR, "tbody tr"):
                cells = row.find_elements(By.CSS_SELECTOR, "td")

                def value(*labels: str) -> str:
                    for label in labels:
                        pos = indexes.get(label)
                        if pos is not None and pos < len(cells):
                            return _clean(cells[pos].text)
                    return ""

                name = value("药品名称", "商品名称", "宝贝")
                if name:
                    products.append(
                        {
                            "productName": name,
                            "skuDetail": [{"value": value("规格", "sku", "SKU")}],
                            "skuNum": value("数量"),
                            "useInfo": value("用法用量", "用药建议"),
                        }
                    )
            if products:
                return products
        return []

    def _has_visible_button(self, labels: Sequence[str]) -> bool:
        return any(
            element.is_displayed()
            for label in labels
            for element in self.browser.find_elements(
                By.XPATH,
                f'//button[normalize-space()="{label}" or .//*[normalize-space()="{label}"]]',
            )
        )

    def _click_button(self, labels: Sequence[str]) -> None:
        for label in labels:
            buttons = self.browser.find_elements(
                By.XPATH,
                f'//button[normalize-space()="{label}" or .//*[normalize-space()="{label}"]]',
            )
            if buttons:
                buttons[-1].click()
                self._random_wait()
                return
        raise RuntimeError(f"按钮不存在: {'/'.join(labels)}")

    def _click_dialog_button(self, labels: Sequence[str]) -> None:
        container = self._detail_container()
        for label in labels:
            buttons = container.find_elements(
                By.XPATH,
                f'.//button[normalize-space()="{label}" or '
                f'.//*[normalize-space()="{label}"]]',
            )
            if buttons:
                buttons[-1].click()
                self._random_wait()
                return
        raise RuntimeError(f"弹窗按钮不存在: {'/'.join(labels)}")

    def _detail_contains(self, labels: Sequence[str]) -> bool:
        try:
            text = self._detail_container().text
            return any(label in text for label in labels)
        except TimeoutException:
            return False

    def _wait_audit_completed(self) -> None:
        WebDriverWait(self.browser, 30).until(
            lambda browser: not any(
                dialog.is_displayed()
                for dialog in browser.find_elements(
                    By.CSS_SELECTOR, '.next-dialog[role="dialog"]'
                )
            )
            or any(
                text in browser.find_element(By.TAG_NAME, "body").text
                for text in ("审核成功", "操作成功")
            )
        )
        self._random_wait()

    def _close_detail(self) -> None:
        if self.browser is None:
            return
        dialogs = self.browser.find_elements(
            By.CSS_SELECTOR, '.next-dialog[role="dialog"]'
        )
        try:
            visible_dialogs = [dialog for dialog in dialogs if dialog.is_displayed()]
        except StaleElementReferenceException:
            visible_dialogs = []
        if not visible_dialogs:
            return
        buttons = visible_dialogs[-1].find_elements(
            By.XPATH,
            './/*[@role="button" or self::button]['
            '@aria-label="Close" or @aria-label="关闭" or contains(@class,"close")]',
        )
        if buttons:
            try:
                buttons[-1].click()
                self._random_wait()
                return
            except Exception:
                pass
        try:
            self.browser.switch_to.active_element.send_keys(Keys.ESCAPE)
            self._random_wait()
        except Exception:
            pass

    def _select_pending_status(self) -> None:
        self._stage = "定位审核状态筛选框"
        selector = WebDriverWait(self.browser, 20).until(
            EC.presence_of_element_located((By.ID, "auditStatus"))
        )
        state_script = """
            const input = arguments[0];
            const trigger = input.closest('.next-select');
            const selected = trigger?.querySelector('.next-select-values em');
            return {
                selectedText: (
                    selected?.getAttribute('title') ||
                    selected?.textContent ||
                    ''
                ).trim(),
                expanded: input.getAttribute('aria-expanded') === 'true',
            };
        """
        state = self.browser.execute_script(state_script, selector) or {}
        if "待审核" in _clean(state.get("selectedText")):
            self._stage = "审核状态已是待审核"
            print("[天猫处方] 审核状态筛选框已是待审核，直接执行搜索")
            return

        self._stage = "打开审核状态筛选框"
        opened = self.browser.execute_script(
            """
            const input = arguments[0];
            const trigger = input.closest('.next-select');
            if (!trigger) return false;
            trigger.click();
            return true;
            """,
            selector,
        )
        if not opened:
            raise RuntimeError("未找到审核状态可点击容器 .next-select")
        self._random_wait()
        self._stage = "等待并选择待审核选项"
        option = WebDriverWait(self.browser, 10).until(
            lambda browser: next(
                (
                    item
                    for item in reversed(
                        browser.find_elements(
                            By.XPATH,
                            '//*[contains(@class,"next-menu-item") or '
                            'contains(@class,"next-select-menu-item")]['
                            'normalize-space()="待审核" or '
                            './/*[normalize-space()="待审核"]]',
                        )
                    )
                    if item.is_displayed()
                ),
                False,
            )
        )
        self.browser.execute_script("arguments[0].click();", option)
        self._random_wait()
        self._stage = "确认审核状态为待审核"
        WebDriverWait(self.browser, 10).until(
            lambda browser: "待审核"
            in _clean(
                (
                    browser.execute_script(state_script, selector) or {}
                ).get("selectedText")
            )
        )
        self._stage = "审核状态已是待审核"

    def _reset_pending_search(self) -> None:
        self._stage = "清空订单号筛选条件"
        order_input = self.browser.find_elements(By.ID, "orderId")
        if order_input:
            order_input[0].click()
            order_input[0].send_keys(Keys.CONTROL, "a")
            order_input[0].send_keys(Keys.BACKSPACE)
        self._select_pending_status()
        self._stage = "点击待审核搜索按钮"
        self._click_search()
        self._stage = "等待待审核列表刷新"
        WebDriverWait(self.browser, 30).until(
            lambda _browser: bool(self._row_snapshots())
            or "暂无" in self.browser.find_element(By.TAG_NAME, "body").text
        )
        self._random_wait()

    def _pagination_state(self) -> dict[str, Any]:
        return self.browser.execute_script(
            """
            const root = document.querySelector('.next-pagination');
            const current = root?.querySelector('.next-current');
            const next = root?.querySelector('button.next-next');
            return {
                page: current?.innerText.trim() || '',
                hasNext: Boolean(next),
                disabled: Boolean(
                    !next ||
                    next.disabled ||
                    next.classList.contains('disabled') ||
                    next.classList.contains('next-disabled')
                ),
            };
            """
        )

    def _advance_page(self, current_page: str) -> bool:
        state = self._pagination_state()
        if not state.get("hasNext") or state.get("disabled"):
            return False
        clicked = self.browser.execute_script(
            """
            const next = document.querySelector('.next-pagination button.next-next');
            if (
                !next ||
                next.disabled ||
                next.classList.contains('disabled') ||
                next.classList.contains('next-disabled')
            ) return false;
            next.click();
            return true;
            """
        )
        if not clicked:
            return False
        WebDriverWait(self.browser, 30).until(
            lambda _browser: self._pagination_state().get("page") != current_page
        )
        self._random_wait()
        return True

    def iter_pending_details(self) -> Iterable[dict[str, Any]]:
        self._stage = "初始化待审核筛选"
        self._reset_pending_search()
        seen: set[str] = set()
        while True:
            rows = [
                row
                for row in self._row_snapshots()
                if row.get("orderId") not in seen
                and "待审核" in row.get("auditStatus", "")
            ]
            for row_data in rows:
                order_id = row_data["orderId"]
                seen.add(order_id)
                try:
                    self._stage = f"打开待审核处方 {order_id}"
                    self._open_prescription(order_id)
                    self._stage = f"采集待审核处方 {order_id}"
                    yield self.collect_detail(row_data)
                except Exception as exc:
                    self._log_failure(f"[天猫处方] 订单 {order_id} 信息采集失败", exc)
                finally:
                    self._close_detail()
            current_page = self._pagination_state().get("page", "")
            self._stage = f"待审核列表翻页，当前页={current_page or '未知'}"
            if not self._advance_page(current_page):
                break

    def stop(self) -> None:
        if self.browser is not None:
            self.browser.quit()


def read_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    if path:
        config_path = Path(path)
    elif getattr(sys, "frozen", False):
        config_path = Path(sys.executable).with_name("config.json")
    else:
        config_path = Path(__file__).with_name("config.json")
    with config_path.open("r", encoding="utf-8") as file:
        return json.load(file)


def run_accounts(config: Mapping[str, Any]) -> list[dict[str, Any]]:
    results = []
    for account in config.get("accounts", []):
        account_config = dict(account)
        account_config.setdefault(
            "serviceUrl", config.get("serviceUrl", DEFAULT_SERVICE_URL)
        )
        flow = TmallPrescription(account_config)
        try:
            results.append({"shopName": account.get("shopName", ""), **flow.start()})
            if not _browser_session_alive(flow.browser):
                break
        except Exception as exc:
            flow._log_failure(
                f"[天猫处方] 店铺 {account.get('shopName', '') or flow.shop_name} 处理失败",
                exc,
            )
            service.rpawxwebhook("天猫", account.get("shopName", ""))
            results.append({"shopName": account.get("shopName", ""), "error": str(exc)})
            if not _browser_session_alive(flow.browser):
                break
        finally:
            flow.stop()
    return results


def main() -> None:
    run_accounts(read_config(sys.argv[1] if len(sys.argv) > 1 else None))


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()

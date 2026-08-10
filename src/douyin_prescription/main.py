"""Douyin prescription review, callback, and prescription submission flow.

The Douyin page is intentionally driven through Selenium because the shop
session and review actions are only available in the merchant UI.  The RPA
service calls are kept in :class:`PrescriptionApiClient` so they can be
tested independently of a browser.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import requests
from requests import Session
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from common.service import service  # noqa: E402
from common.utils.driver import Driver, detection  # noqa: E402


PAGE_URL = (
    "https://fxg.jinritemai.com/ffa/instant-retail-industry/medicine/"
    "prescription/list"
)
DEFAULT_SERVICE_URL = "http://open-platform-service.tst.jianke.com"
APPROVED_ORDERS_PATH = "/svc/rpa/prescription/approvedOrders"
CONSUME_CALLBACK_PATH = "/svc/rpa/prescription/consumeCallback"
SUBMIT_PATH = "/svc/rpa/prescription/submit"


class PrescriptionApiError(RuntimeError):
    """Raised when an RPA prescription service call is unsuccessful."""


def _clean(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() in {"none", "null", "nan"} else text


def _int_value(value: Any, *, default: int | None = None) -> int | None:
    if isinstance(value, bool):
        return int(value)
    try:
        text = _clean(value)
        if not text:
            return default
        return int(float(text))
    except (TypeError, ValueError):
        return default


def _unwrap_data(payload: Any) -> Any:
    if isinstance(payload, Mapping) and "data" in payload:
        return payload["data"]
    return payload


def _as_list(value: Any) -> list[Any]:
    value = _unwrap_data(value)
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def _first_value(mapping: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value is not None and _clean(value):
            return value
    return None


def _gender_code(value: Any) -> int:
    """Normalize Douyin's gender text to the service contract (0 male, 1 female)."""
    if isinstance(value, str):
        value = value.strip().lower()
        if value in {"女", "female", "f", "woman", "1"}:
            return 1
        if value in {"男", "male", "m", "man", "0"}:
            return 0
    return 1 if _int_value(value, default=0) == 1 else 0


def _prescription_image(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return next(
            (image for item in value if (image := _prescription_image(item))),
            "",
        )
    if isinstance(value, Mapping):
        return _prescription_image(
            _first_value(value, "url", "src", "originUrl", "prescriptionPic")
        )
    return _clean(value)


def _product_spec_name(product: Mapping[str, Any]) -> str:
    name = _clean(_first_value(product, "productSpecName", "productName", "name"))
    specs = product.get("skuDetail") or product.get("specs") or product.get("spec")
    if isinstance(specs, Mapping):
        specs = [specs]
    if isinstance(specs, (list, tuple)):
        spec_values = []
        for item in specs:
            if isinstance(item, Mapping):
                item = _first_value(item, "DisplayName", "displayName", "value", "name")
            if _clean(item):
                spec_values.append(_clean(item))
        if spec_values:
            name = f"{name} {';'.join(spec_values)}".strip()
    return name


def _dosage_text(value: Any) -> str:
    if isinstance(value, Mapping):
        has_frequency = bool(value.get("frequencyUnit") or value.get("frequencyAmount"))
        has_each_dose = bool(value.get("eachDose") or value.get("perdoseUnit"))
        frequency = "".join(
            (
                "每" if has_frequency else "",
                _clean(value.get("frequencyUnit")),
                _clean(value.get("frequencyAmount")),
                "次" if has_frequency else "",
            )
        )
        each_dose = "".join(
            (
                "每次" if has_each_dose else "",
                _clean(value.get("eachDose")),
                _clean(value.get("perdoseUnit")),
            )
        )
        return " ".join(
            part
            for part in (_clean(value.get("useMethod")), frequency, each_dose)
            if part
        )
    return _clean(value)


def build_submit_payload(
    detail: Mapping[str, Any],
    *,
    shop_name: str,
    platform: str = "douyin",
    shop_id: str = "",
    fallback_order_id: str = "",
) -> dict[str, Any]:
    """Convert the detail response/UI model to ``submitUsingPOST`` payload."""
    prescription = (
        detail.get("prescription")
        if isinstance(detail.get("prescription"), Mapping)
        else detail
    )
    consultation = (
        detail.get("consultationInfo")
        if isinstance(detail.get("consultationInfo"), Mapping)
        else {}
    )
    patient_info = (
        consultation.get("PatientInfo")
        if isinstance(consultation.get("PatientInfo"), Mapping)
        else {}
    )
    patient = (
        patient_info.get("PatientData")
        if isinstance(patient_info.get("PatientData"), Mapping)
        else patient_info
    )
    consultation_data = (
        consultation.get("ConsultationInfo")
        if isinstance(consultation.get("ConsultationInfo"), Mapping)
        else {}
    )

    raw_products = (
        prescription.get("drugInfos")
        or detail.get("drugInfos")
        or detail.get("productList")
        or []
    )
    products: list[dict[str, Any]] = []
    dosage_values: list[str] = []
    for product in _as_list(raw_products):
        if not isinstance(product, Mapping):
            continue
        product_name = _product_spec_name(product)
        quantity = _int_value(_first_value(product, "quantity", "skuNum", "count"))
        if product_name and quantity is not None:
            products.append({"productSpecName": product_name, "quantity": quantity})
        dosage = _dosage_text(
            _first_value(product, "useInfo", "dosageAdvice", "dosage")
        )
        if dosage and dosage not in dosage_values:
            dosage_values.append(dosage)

    order_id = _clean(
        _first_value(prescription, "orderId", "thirdOrderCode")
    ) or _clean(fallback_order_id)
    patient_name = _clean(_first_value(patient, "name", "patientName"))
    diagnosis = _clean(
        _first_value(consultation_data, "DiseaseDetail", "diagnosis", "diseaseDetail")
    )
    age = _int_value(_first_value(patient, "age", "patientAge"), default=0)
    payload: dict[str, Any] = {
        "age": age if age is not None else 0,
        "diagnosis": diagnosis,
        "gender": _gender_code(_first_value(patient, "gender", "sex")),
        "patientName": patient_name,
        "platform": platform,
        "prescriptionFile": _prescription_image(
            _first_value(prescription, "prescriptionPic", "prescriptionFile", "picUrl")
        ),
        "productList": products,
        "shopName": shop_name,
        "thirdOrderCode": order_id,
    }
    prescription_code = _clean(
        _first_value(
            prescription, "prescriptionNo", "prescriptionCode", "presriptionCode"
        )
    )
    if prescription_code:
        payload["prescriptionCode"] = prescription_code
    if dosage_values:
        payload["dosageAdvice"] = "；".join(dosage_values)
    if shop_id:
        payload["shopId"] = shop_id
    return payload


@dataclass(frozen=True)
class ApprovedOrder:
    third_order_code: str
    platform: str
    shop_name: str = ""
    prescription_code: str = ""
    audit_status: Any = None

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "ApprovedOrder":
        return cls(
            third_order_code=_clean(_first_value(value, "thirdOrderCode", "orderId")),
            platform=_clean(value.get("platform")),
            shop_name=_clean(value.get("shopName")),
            prescription_code=_clean(
                _first_value(value, "prescriptionCode", "prescriptionNo")
            ),
            audit_status=value.get("auditStatus"),
        )


class PrescriptionApiClient:
    """Small, injectable client for the three RPA prescription endpoints."""

    def __init__(
        self,
        base_url: str = DEFAULT_SERVICE_URL,
        *,
        session: Session | None = None,
        timeout: float = 30,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.timeout = timeout

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        kwargs.setdefault("timeout", self.timeout)
        response = self.session.request(method, f"{self.base_url}{path}", **kwargs)
        if not 200 <= response.status_code < 300:
            raise PrescriptionApiError(
                f"{method} {path} failed ({response.status_code}): {response.text[:300]}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise PrescriptionApiError(
                f"{method} {path} returned invalid JSON"
            ) from exc
        if isinstance(payload, Mapping) and payload.get("success") is False:
            raise PrescriptionApiError(
                f"{method} {path} failed: {payload.get('message') or payload.get('code')}"
            )
        return payload

    def approved_orders(
        self, platform: str, shop_name: str = "", limit: int = 1000
    ) -> list[ApprovedOrder]:
        params: dict[str, Any] = {"platform": platform, "limit": limit}
        if shop_name:
            params["shopName"] = shop_name
        payload = _unwrap_data(
            self._request("GET", APPROVED_ORDERS_PATH, params=params)
        )
        return [
            ApprovedOrder.from_mapping(item)
            for item in _as_list(payload)
            if isinstance(item, Mapping)
        ]

    def consume_callback(self, third_order_code: str, platform: str) -> Any:
        return self._request(
            "POST",
            CONSUME_CALLBACK_PATH,
            json={"platform": platform, "thirdOrderCode": third_order_code},
            headers={"Content-Type": "application/json"},
        )

    def submit(self, payload: Mapping[str, Any]) -> Any:
        return self._request(
            "POST",
            SUBMIT_PATH,
            json=dict(payload),
            headers={"Content-Type": "application/json"},
        )


class DouyinPrescription:
    """Drive the Douyin prescription page for one merchant account."""

    def __init__(
        self,
        account: Mapping[str, Any],
        *,
        api_client: PrescriptionApiClient | None = None,
        browser: Any | None = None,
        page_url: str = PAGE_URL,
    ) -> None:
        self.account = dict(account)
        self.platform = _clean(self.account.get("platform")) or "douyin"
        self.shop_name = _clean(self.account.get("shopName"))
        self.shop_id = _clean(self.account.get("shopId"))
        self.page_url = page_url
        self.api = api_client or PrescriptionApiClient(
            self.account.get("serviceUrl", DEFAULT_SERVICE_URL)
        )
        self.browser = browser
        self.driver = Driver(browser) if browser is not None else None

    @staticmethod
    def _safe_profile_name(account: Mapping[str, Any]) -> str:
        value = _clean(account.get("username") or account.get("shopName")) or "default"
        value = re.sub(r"[<>:\"/\\|?*\s]+", "_", value)
        return re.sub(r"_+", "_", value).strip("_") or "default"

    def _ensure_browser(self) -> None:
        if self.browser is None:
            self.browser = detection(
                f"douyin_prescription_{self._safe_profile_name(self.account)}"
            )
            self.driver = Driver(self.browser)
        self.browser.get(self.page_url)
        WebDriverWait(self.browser, 120).until(
            lambda browser: "login" not in str(browser.current_url).lower()
            and (
                browser.find_elements(By.ID, "app_subContainer")
                or browser.find_elements(By.CSS_SELECTOR, "tr.auxo-table-row")
            )
        )

    def start(self) -> dict[str, int]:
        self._ensure_browser()
        summary = {"approved": 0, "callbacks": 0, "submitted": 0, "failed": 0}
        approved_orders = self.api.approved_orders(self.platform, self.shop_name)
        for order in approved_orders:
            if not order.third_order_code:
                continue
            try:
                detail = self.search_and_review_order(order)
                if detail is None:
                    summary["failed"] += 1
                    continue
                summary["approved"] += 1
                self.api.consume_callback(order.third_order_code, self.platform)
                summary["callbacks"] += 1
            except Exception as exc:
                summary["failed"] += 1
                print(f"[抖音处方] 订单 {order.third_order_code} 处理失败: {exc}")
            finally:
                self._close_detail()

        for detail in self.iter_pending_details():
            try:
                payload = build_submit_payload(
                    detail,
                    shop_name=self.shop_name,
                    platform=self.platform,
                    shop_id=self.shop_id,
                )
                required = (
                    "thirdOrderCode",
                    "patientName",
                    "diagnosis",
                    "prescriptionFile",
                )
                if (
                    not all(_clean(payload.get(key)) for key in required)
                    or not payload["productList"]
                ):
                    raise ValueError("处方信息不完整，跳过提交")
                self.api.submit(payload)
                summary["submitted"] += 1
            except Exception as exc:
                summary["failed"] += 1
                print(f"[抖音处方] 待审核处方提交失败: {exc}")
            finally:
                self._close_detail()
        return summary

    def search_and_review_order(self, order: ApprovedOrder) -> Mapping[str, Any] | None:
        self.search_order(order.third_order_code)
        row = self._find_order_row(order.third_order_code)
        if row is None:
            print(f"[抖音处方] 未找到订单 {order.third_order_code} 对应处方")
            return None
        self._click_view(row)
        detail = self.collect_detail(order_id=order.third_order_code)
        if self._has_visible_button("审核通过"):
            self._click_text("审核通过")
            self._wait_detail_status("审核通过")
        elif not self._detail_contains("审核通过"):
            raise RuntimeError("处方详情未处于可确认的审核状态")
        return detail

    def search_order(self, order_id: str) -> None:
        input_el = WebDriverWait(self.browser, 20).until(
            EC.presence_of_element_located((By.ID, "orderId"))
        )
        input_el.click()
        input_el.send_keys(Keys.CONTROL, "a")
        input_el.send_keys(str(order_id))
        self._click_query()
        WebDriverWait(self.browser, 30).until(
            lambda browser: any(
                str(order_id) in row.text
                for row in browser.find_elements(By.CSS_SELECTOR, "tr.auxo-table-row")
            )
            or "暂无" in browser.find_element(By.TAG_NAME, "body").text
        )

    def _click_query(self) -> None:
        buttons = self.browser.find_elements(
            By.XPATH, '//button[normalize-space()="查询"]'
        )
        if not buttons:
            raise RuntimeError("处方查询按钮不存在")
        buttons[-1].click()

    def _find_order_row(self, order_id: str) -> Any | None:
        rows = self.browser.find_elements(
            By.CSS_SELECTOR, "tr.auxo-table-row[data-row-key]"
        )
        for row in rows:
            cells = row.find_elements(By.CSS_SELECTOR, "td")
            if len(cells) > 3 and _clean(cells[3].text) == str(order_id):
                return row
        return None

    @staticmethod
    def _click_view(row: Any) -> None:
        buttons = row.find_elements(By.XPATH, './/button[normalize-space()="查看"]')
        if not buttons:
            raise RuntimeError("处方查看按钮不存在")
        buttons[0].click()

    def _close_detail(self) -> None:
        if self.browser is None:
            return
        buttons = self.browser.find_elements(
            By.XPATH,
            '//div[contains(@class,"drawer") or @role="dialog"]//button['
            'contains(@class,"close") or @aria-label="关闭"]',
        )
        if buttons:
            try:
                buttons[-1].click()
                return
            except Exception:
                pass
        try:
            self.browser.switch_to.active_element.send_keys(Keys.ESCAPE)
        except Exception:
            pass

    def _detail_container(self) -> Any:
        return WebDriverWait(self.browser, 30).until(
            EC.visibility_of_element_located(
                (
                    By.XPATH,
                    '//div[@role="dialog" or contains(@class,"drawer")][.//*[contains(normalize-space(),"处方单详情")]]',
                )
            )
        )

    @staticmethod
    def _read_label_value(container: Any, labels: Sequence[str]) -> str:
        for label in labels:
            elements = container.find_elements(
                By.XPATH, f'.//*[normalize-space()="{label}"]'
            )
            for element in elements:
                siblings = element.find_elements(By.XPATH, "./following-sibling::*[1]")
                if (
                    siblings
                    and _clean(siblings[0].text)
                    and _clean(siblings[0].text) != label
                ):
                    return _clean(siblings[0].text)
                try:
                    lines = [
                        _clean(line)
                        for line in element.find_element(
                            By.XPATH, ".."
                        ).text.splitlines()
                    ]
                    lines = [line for line in lines if line and line != label]
                    if lines:
                        return lines[0]
                except Exception:
                    continue
        return ""

    def collect_detail(self, *, order_id: str = "") -> dict[str, Any]:
        container = self._detail_container()
        prescription_no = self._read_label_value(container, ("处方单编号", "处方编号"))
        patient = {
            "name": self._read_label_value(container, ("用药人姓名", "患者姓名")),
            "gender": self._read_label_value(container, ("用药人性别", "患者性别")),
            "age": self._read_label_value(container, ("用药人年龄", "患者年龄")),
        }
        diagnosis = self._read_label_value(container, ("主诉", "诊断结果", "诊断"))
        images = []
        for image in container.find_elements(By.CSS_SELECTOR, "img"):
            src = _clean(image.get_attribute("src"))
            if src.startswith(("http://", "https://")) and not src.lower().endswith(
                ".svg"
            ):
                images.append(src)

        products: list[dict[str, Any]] = []
        tables = container.find_elements(
            By.XPATH, './/table[.//*[normalize-space()="药品名称"]]'
        )
        if tables:
            headers = [
                _clean(item.text)
                for item in tables[0].find_elements(By.XPATH, ".//thead//th")
            ]
            index = {header: pos for pos, header in enumerate(headers)}
            for row in tables[0].find_elements(By.XPATH, ".//tbody/tr"):
                cells = row.find_elements(By.XPATH, "./td")
                if not cells:
                    continue

                def cell(label: str) -> str:
                    pos = index.get(label)
                    return (
                        _clean(cells[pos].text)
                        if pos is not None and pos < len(cells)
                        else ""
                    )

                products.append(
                    {
                        "productName": cell("药品名称"),
                        "skuDetail": [{"value": cell("规格")}],
                        "skuNum": cell("数量"),
                        "useInfo": cell("用法用量"),
                    }
                )

        return {
            "prescription": {
                "prescriptionNo": prescription_no,
                "orderId": order_id,
                "prescriptionPic": images,
                "drugInfos": products,
            },
            "consultationInfo": {
                "PatientInfo": {"PatientData": patient},
                "ConsultationInfo": {"DiseaseDetail": diagnosis},
            },
        }

    def _detail_contains(self, text: str) -> bool:
        try:
            return text in self._detail_container().text
        except TimeoutException:
            return False

    def _has_visible_button(self, text: str) -> bool:
        try:
            return any(
                button.is_displayed()
                for button in self.browser.find_elements(
                    By.XPATH, f'//button[normalize-space()="{text}"]'
                )
            )
        except Exception:
            return False

    def _click_text(self, text: str) -> None:
        buttons = self.browser.find_elements(
            By.XPATH, f'//button[normalize-space()="{text}"]'
        )
        if not buttons:
            raise RuntimeError(f"按钮不存在: {text}")
        buttons[-1].click()

    def _wait_detail_status(self, text: str) -> None:
        def completed(browser: Any) -> bool:
            containers = browser.find_elements(
                By.XPATH,
                '//div[@role="dialog" or contains(@class,"drawer")]['
                './/*[contains(normalize-space(),"处方单详情")]]',
            )
            if any(text in container.text for container in containers):
                return True
            body_text = _clean(browser.find_element(By.TAG_NAME, "body").text)
            return "处理成功" in body_text or "审核成功" in body_text

        WebDriverWait(self.browser, 30).until(completed)

    def _select_pending_status(self) -> None:
        selector = self.browser.find_elements(
            By.XPATH,
            '//*[@id="reviewStatus"]/ancestor::div[contains(@class,"auxo-select")][1]',
        )
        if not selector:
            raise RuntimeError("审核状态筛选不存在")
        selector[0].click()
        option = WebDriverWait(self.browser, 10).until(
            EC.element_to_be_clickable(
                (
                    By.XPATH,
                    '//*[contains(@class,"auxo-select-item-option")]['
                    'normalize-space()="待审核" or .//*[normalize-space()="待审核"]]',
                )
            )
        )
        option.click()

    def iter_pending_details(self) -> Iterable[dict[str, Any]]:
        self._select_pending_status()
        order_input = self.browser.find_elements(By.ID, "orderId")
        if order_input:
            order_input[0].click()
            order_input[0].send_keys(Keys.CONTROL, "a")
            order_input[0].send_keys(Keys.BACKSPACE)
        self._click_query()
        WebDriverWait(self.browser, 30).until(
            lambda browser: (
                bool(
                    browser.find_elements(
                        By.CSS_SELECTOR, "tr.auxo-table-row[data-row-key]"
                    )
                )
                and all(
                    "待审核" in row.text
                    for row in browser.find_elements(
                        By.CSS_SELECTOR, "tr.auxo-table-row[data-row-key]"
                    )
                )
            )
            or "暂无" in browser.find_element(By.TAG_NAME, "body").text
        )
        seen: set[str] = set()
        while True:
            rows = self.browser.find_elements(
                By.CSS_SELECTOR, "tr.auxo-table-row[data-row-key]"
            )
            row_keys = [
                row.get_attribute("data-row-key")
                for row in rows
                if row.get_attribute("data-row-key") not in seen
            ]
            for row_key in row_keys:
                seen.add(row_key)
                try:
                    fresh_rows = self.browser.find_elements(
                        By.CSS_SELECTOR,
                        f'tr.auxo-table-row[data-row-key="{row_key}"]',
                    )
                    if not fresh_rows:
                        continue
                    row = fresh_rows[0]
                    cells = row.find_elements(By.CSS_SELECTOR, "td")
                    order_id = _clean(cells[3].text) if len(cells) > 3 else ""
                    if not order_id:
                        continue
                    self._click_view(row)
                    yield self.collect_detail(order_id=order_id)
                except Exception as exc:
                    print(f"[抖音处方] 处方 {row_key} 信息采集失败: {exc}")
                finally:
                    self._close_detail()

            active = self.browser.find_elements(
                By.CSS_SELECTOR, "li.auxo-pagination-item-active"
            )
            current_page = _clean(active[0].text) if active else ""
            next_items = self.browser.find_elements(
                By.CSS_SELECTOR, "li.auxo-pagination-next"
            )
            if not next_items:
                break
            classes = _clean(next_items[0].get_attribute("class"))
            if "auxo-pagination-disabled" in classes:
                break
            buttons = next_items[0].find_elements(By.TAG_NAME, "button")
            if not buttons:
                break
            buttons[0].click()
            WebDriverWait(self.browser, 30).until(
                lambda browser: any(
                    _clean(item.text) != current_page
                    for item in browser.find_elements(
                        By.CSS_SELECTOR, "li.auxo-pagination-item-active"
                    )
                )
            )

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
        account_config.setdefault("platform", config.get("platform", "douyin"))
        account_config.setdefault(
            "serviceUrl", config.get("serviceUrl", DEFAULT_SERVICE_URL)
        )
        flow = DouyinPrescription(account_config)
        try:
            results.append({"shopName": account.get("shopName", ""), **flow.start()})
        except Exception as exc:
            print(f"[抖音处方] 店铺 {account.get('shopName', '')} 处理失败: {exc}")
            service.rpawxwebhook("抖音", account.get("shopName", ""))
            results.append({"shopName": account.get("shopName", ""), "error": str(exc)})
        finally:
            flow.stop()
    return results


if __name__ == "__main__":
    run_accounts(read_config())

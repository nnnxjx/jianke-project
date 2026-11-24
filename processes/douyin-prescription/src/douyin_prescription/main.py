"""Douyin prescription review, callback, and prescription submission flow.

The Douyin page is intentionally driven through Selenium because the shop
session and review actions are only available in the merchant UI.  The RPA
service calls are kept in :class:`PrescriptionApiClient` so they can be
tested independently of a browser.
"""

from __future__ import annotations

import json
import logging
import multiprocessing
import os
import random
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import requests
from requests import Session
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
RPA_SDK_SRC = ROOT / "apps" / "rpa-sdk" / "src"
if RPA_SDK_SRC.exists() and str(RPA_SDK_SRC) not in sys.path:
    sys.path.insert(0, str(RPA_SDK_SRC))

from common.service import service  # noqa: E402
from common.utils.driver import Driver, undriver_detection  # noqa: E402


PAGE_URL = (
    "https://fxg.jinritemai.com/ffa/instant-retail-industry/medicine/"
    "prescription/list"
)
LOGIN_URL = (
    "https://fxg.jinritemai.com/login/common?extra=%7B%22target_url%22%3A%22"
    "https%3A%2F%2Ffxg.jinritemai.com%2Fffa%2Fmshop%2Fhomepage%2Findex%22%7D"
)
DEFAULT_SERVICE_URL = "http://open-platform-service.tst.jianke.com"
PLATFORM = "douyin"
APPROVED_ORDERS_PATH = "/svc/rpa/prescription/approvedOrders"
CONSUME_CALLBACK_PATH = "/svc/rpa/prescription/consumeCallback"
SUBMIT_PATH = "/svc/rpa/prescription/submit"


def _configure_logging() -> logging.Logger:
    """Configure a visible console and persistent file log for packaged runs."""
    logger = logging.getLogger("douyin_prescription")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s [%(process)d] %(name)s: %(message)s"
    )
    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    logger.addHandler(stream)
    candidates = []
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        candidates.append(Path(local_appdata) / "JiankeRPA" / "logs")
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "logs")
    candidates.extend((Path.cwd() / "logs", Path(os.environ.get("TEMP", ".")) / "JiankeRPA" / "logs"))
    for directory in candidates:
        try:
            directory.mkdir(parents=True, exist_ok=True)
            file_handler = logging.FileHandler(
                directory / "douyin_prescription.log", encoding="utf-8"
            )
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
            logger.info("logging initialized; executable=%s cwd=%s", sys.executable, os.getcwd())
            break
        except OSError:
            continue
    else:
        logger.warning("could not create a persistent log directory; console only")
    return logger


LOGGER = _configure_logging()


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


def _gender_code(value: Any) -> int | None:
    """Normalize Douyin's gender text to the service contract (0 male, 1 female)."""
    if not _clean(value):
        return None
    if isinstance(value, str):
        value = value.strip().lower()
        if value in {"女", "female", "f", "woman", "1"}:
            return 1
        if value in {"男", "male", "m", "man", "0"}:
            return 0
    code = _int_value(value)
    return code if code in {0, 1} else None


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
    age = _int_value(_first_value(patient, "age", "patientAge"))
    payload: dict[str, Any] = {
        "age": age,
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


REQUIRED_SUBMIT_FIELDS = (
    ("age", "年龄(age)"),
    ("diagnosis", "诊断/主诉(diagnosis)"),
    ("gender", "性别(gender)"),
    ("patientName", "用药人姓名(patientName)"),
    ("platform", "平台(platform)"),
    ("prescriptionCode", "处方编号(prescriptionCode)"),
    ("prescriptionFile", "处方图片(prescriptionFile)"),
    ("productList", "药品明细(productList)"),
    ("shopName", "店铺名称(shopName)"),
    ("thirdOrderCode", "订单ID(thirdOrderCode)"),
)


def missing_submit_fields(payload: Mapping[str, Any]) -> list[str]:
    missing = []
    for key, label in REQUIRED_SUBMIT_FIELDS:
        value = payload.get(key)
        if key == "gender":
            is_missing = value not in {0, 1}
        elif key == "age":
            is_missing = value is None
        elif key == "productList":
            is_missing = not isinstance(value, list) or not value
        else:
            is_missing = not _clean(value)
        if is_missing:
            missing.append(label)
    return missing


def _incomplete_payload_message(
    detail: Mapping[str, Any], payload: Mapping[str, Any], missing: Sequence[str]
) -> str:
    prescription = (
        detail.get("prescription")
        if isinstance(detail.get("prescription"), Mapping)
        else {}
    )
    prescription_code = (
        _clean(
            _first_value(
                prescription, "prescriptionNo", "prescriptionCode", "presriptionCode"
            )
        )
        or "未知"
    )
    order_id = _clean(payload.get("thirdOrderCode")) or "未知"
    image_count = 1 if _clean(payload.get("prescriptionFile")) else 0
    product_count = (
        len(payload.get("productList", []))
        if isinstance(payload.get("productList"), list)
        else 0
    )
    snapshot = (
        f"age={payload.get('age')!r}, gender={payload.get('gender')!r}, "
        f"patientName={payload.get('patientName')!r}, "
        f"diagnosis={payload.get('diagnosis')!r}, 图片数={image_count}, "
        f"药品数={product_count}, "
        f"prescriptionCode={payload.get('prescriptionCode')!r}, "
        f"shopName={payload.get('shopName')!r}"
    )
    return (
        f"处方={prescription_code}, 订单={order_id}, "
        f"缺失字段: {', '.join(missing)}; 当前采集: {snapshot}"
    )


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
        retry_attempts: int = 3,
        retry_backoff: float = 1.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.timeout = timeout
        self.retry_attempts = max(1, int(retry_attempts))
        self.retry_backoff = max(0.0, float(retry_backoff))

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        kwargs.setdefault("timeout", self.timeout)
        url = f"{self.base_url}{path}"
        method_upper = method.upper()
        retryable_statuses = {502, 503, 504}
        response = None
        for attempt in range(1, self.retry_attempts + 1):
            try:
                response = self.session.request(method, url, **kwargs)
            except (requests.ConnectionError, requests.Timeout) as exc:
                if method_upper != "GET" or attempt >= self.retry_attempts:
                    raise PrescriptionApiError(
                        f"{method} {path} request failed after {attempt} attempt(s): {exc}"
                    ) from exc
                delay = self.retry_backoff * (2 ** (attempt - 1))
                print(
                    f"[处方API] {method} {path} connection error, "
                    f"retry {attempt}/{self.retry_attempts - 1} after {delay:g}s"
                )
                time.sleep(delay)
                continue
            if (
                method_upper == "GET"
                and response.status_code in retryable_statuses
                and attempt < self.retry_attempts
            ):
                delay = self.retry_backoff * (2 ** (attempt - 1))
                print(
                    f"[处方API] {method} {path} returned HTTP {response.status_code}, "
                    f"retry {attempt}/{self.retry_attempts - 1} after {delay:g}s"
                )
                time.sleep(delay)
                continue
            break
        assert response is not None
        if not 200 <= response.status_code < 300:
            raise PrescriptionApiError(
                f"{method} {path} failed after {attempt} attempt(s) "
                f"({response.status_code}): {response.text[:300]}"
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
        otp_client: Any | None = None,
    ) -> None:
        self.account = dict(account)
        self.platform = PLATFORM
        self.shop_name = _clean(self.account.get("shopName"))
        self.page_shop_name = ""
        self.shop_id = _clean(self.account.get("shopId"))
        self.page_url = page_url
        self.api = api_client or PrescriptionApiClient(
            self.account.get("serviceUrl", DEFAULT_SERVICE_URL)
        )
        self.browser = browser
        self.driver = Driver(browser) if browser is not None else None
        self.profile_name = self._safe_profile_name(self.account)

    @staticmethod
    def _safe_profile_name(account: Mapping[str, Any]) -> str:
        value = _clean(
            account.get("profileName")
            or account.get("email")
            or account.get("shopName")
        ) or "default"
        value = re.sub(r"[<>:\"/\\|?*\s]+", "_", value)
        return re.sub(r"_+", "_", value).strip("_") or "default"

    @staticmethod
    def _random_wait() -> None:
        time.sleep(random.uniform(1.0, 3.0))

    @classmethod
    def _pause_before_action(cls, action: str) -> None:
        """Pause 1-3 seconds before visible browser actions."""
        delay = random.uniform(1.0, 3.0)
        LOGGER.info("%s前随机暂停 %.1f 秒", action, delay)
        time.sleep(delay)

    def _login_page_ready(self, browser: Any | None = None) -> bool:
        """登录页已就绪：邮箱/手机号任一模式，或已登录/店铺选择。"""
        browser = browser or self.browser
        if browser is None:
            return False
        if (self._authenticated_surface_present(browser)
                or self._shop_selection_present(browser)):
            return True
        for selector in (
            "input[fieldname='item_label_email']",
            "input[type='email']",
            "input[fieldname='item_label_pwd']",
            "input[type='password']",
            "input[type='tel']",
            "input[placeholder*='手机号']",
            "input[placeholder*='邮箱']",
            "input[name*='phone']",
            "[class*='switch-type-switch']",
        ):
            try:
                for element in browser.find_elements(By.CSS_SELECTOR, selector):
                    if getattr(element, "is_displayed", lambda: True)():
                        return True
            except Exception:
                continue
        return False

    def _ensure_browser(self) -> None:
        if self.browser is None:
            self.browser = undriver_detection(
                f"douyin_prescription_{self.profile_name}"
            )
            self.driver = Driver(self.browser)
        # 先直接访问业务页：profile 有登录态时抖音会直接进入业务页，
        # 登录态失效时才会跳转到 /login。这样登录态可复用，且不需要猜登录页状态。
        self._pause_before_action("打开抖店处方页")
        self.browser.get(self.page_url)
        time.sleep(3)

        current_url = str(getattr(self.browser, "current_url", "")).lower()
        needs_login = "/login" in current_url or self._login_surface_present()
        if needs_login:
            LOGGER.info("需要邮箱登录: shop=%s profile=%s",
                        self.account.get("shopName"), self.profile_name)
            self.browser.get(LOGIN_URL)
            WebDriverWait(self.browser, 30).until(
                self._login_page_ready,
                "登录页未加载出任何登录控件",
            )
            self._complete_email_login()
            self._wait_for_login_result(timeout=180)
            # 登录完成后回到业务页，和京东流程一致
            self.browser.get(self.page_url)
            self._wait_for_login_result(timeout=120)
        if self._shop_selection_present(self.browser):
            WebDriverWait(self.browser, 120).until(
                lambda browser: self._select_shop_from_dialog(browser)
            )
            WebDriverWait(self.browser, 120).until(
                self._authenticated_surface_present
            )
        self._switch_profile()
        if self.page_url and self.page_url not in str(getattr(self.browser, "current_url", "")):
            self._pause_before_action("打开抖店处方页面")
            self.browser.get(self.page_url)
            self._wait_for_login_result(timeout=120)
            if self._shop_selection_present(self.browser):
                WebDriverWait(self.browser, 120).until(
                    lambda browser: self._select_shop_from_dialog(browser)
                )
            WebDriverWait(self.browser, 120).until(self._authenticated_surface_present)
        self._random_wait()
        shop_selector = (
            ".headerShopName, [class*='headerShopName'], "
            ".header-shop-name, [class*='header-shop-name']"
        )
        try:
            self.page_shop_name = WebDriverWait(self.browser, 20).until(
                lambda browser: next(
                    (
                        _clean(element.text).splitlines()[0].strip()
                        for element in browser.find_elements(
                            By.CSS_SELECTOR, shop_selector
                        )
                        if _clean(element.text).splitlines()
                    ),
                    "",
                )
            )
        except TimeoutException:
            self.page_shop_name = ""
        if self.page_shop_name:
            self.shop_name = self.page_shop_name
        configured_shop = _clean(self.account.get("shopName"))
        if configured_shop and self.page_shop_name and self.page_shop_name != configured_shop:
            raise RuntimeError(
                f"店铺不匹配，已中止防止误审核: "
                f"配置={configured_shop}, 页面实际={self.page_shop_name}, "
                f"email={self.account.get('email')}"
            )

    def _switch_profile(self) -> None:
        """Select the configured shop/profile from the merchant account menu.

        Email credentials can own multiple shops.  The common login endpoint
        restores the last-used shop, so click the shop switcher only when a
        different ``shopName``/``profileName`` is configured.
        """
        target = _clean(self.account.get("shopName"))
        if not target or self.browser is None:
            return
        selectors = (
            ".headerShopName, [class*='headerShopName'], [class*='shop-name'], [class*='shopName']",
            "[aria-label*='店铺'], [title*='店铺']",
        )
        controls = []
        for selector in selectors:
            try:
                controls.extend(self.browser.find_elements(By.CSS_SELECTOR, selector))
            except Exception:
                continue
        current = next((_clean(getattr(item, "text", "")) for item in controls if _clean(getattr(item, "text", ""))), "")
        if current == target:
            return
        # Open a likely shop selector and choose the exact configured name.
        for control in controls:
            try:
                if getattr(control, "is_displayed", lambda: True)():
                    self._pause_before_action("打开店铺切换菜单")
                    control.click()
                    break
            except Exception:
                continue
        try:
            option = self._wait_login_element(
                (
                    (By.XPATH, f"//*[normalize-space(.)={json.dumps(target, ensure_ascii=False)}]"),
                    (By.XPATH, f"//*[contains(normalize-space(.), {json.dumps(target, ensure_ascii=False)})]"),
                ),
                clickable=True,
            )
            option.click()
            WebDriverWait(self.browser, 30).until(
                lambda browser: any(
                    _clean(getattr(item, "text", "")) == target
                    for selector in selectors
                    for item in browser.find_elements(By.CSS_SELECTOR, selector)
                )
            )
        except TimeoutException:
            # A single-shop account has no switcher; leave the restored profile.
            return

    def _shop_selection_present(self, browser: Any | None = None) -> bool:
        """Return whether the post-login shop selection page is visible."""
        browser = browser or self.browser
        if browser is None:
            return False
        try:
            return bool(
                browser.find_elements(
                    By.XPATH,
                    "//*[contains(@class,'cardTitle') and normalize-space(.)='请选择店铺']",
                )
                or browser.find_elements(By.CSS_SELECTOR, "[class*='roleList'] [class*='roleItem']")
            )
        except Exception:
            return False

    def _captcha_present(self, browser: Any | None = None) -> bool:
        """Return whether Douyin is showing an interactive captcha overlay."""
        browser = browser or self.browser
        if browser is None:
            return False
        selectors = (
            "#captcha_container",
            "[id*='captcha']",
            "[class*='captcha']",
            "[id*='verify']",
            "[class*='verify']",
            "iframe[src*='captcha']",
            "iframe[src*='verify']",
            "iframe[title*='验证']",
        )
        for selector in selectors:
            try:
                for element in browser.find_elements(By.CSS_SELECTOR, selector):
                    if selector == "#captcha_container":
                        style = str(element.get_attribute("style") or "").lower()
                        if (
                            "display: none" in style
                            or "display:none" in style
                            or "visibility: hidden" in style
                            or "visibility:hidden" in style
                        ):
                            continue
                    is_displayed = getattr(element, "is_displayed", lambda: True)
                    if is_displayed():
                        return True
            except Exception:
                # A stale iframe/overlay must not abort the login wait probe.
                continue
        return False

    def _wait_for_login_result(self, *, timeout: int = 120) -> None:
        """Keep the browser open through manual captcha completion."""
        captcha_logged = False

        def state_ready(browser: Any) -> bool:
            nonlocal captcha_logged
            if self._authenticated_surface_present(browser) or self._shop_selection_present(browser):
                return True
            if self._captcha_present(browser):
                if not captcha_logged:
                    LOGGER.info("检测到抖店验证码弹窗，等待人工完成验证，最长等待 %s 秒", timeout)
                    captcha_logged = True
                # A captcha is an expected intermediate state. Keep polling
                # the same browser instead of treating it as login failure.
                return False
            return False

        WebDriverWait(self.browser, timeout).until(state_ready)

    def _select_shop_from_dialog(self, browser: Any | None = None) -> bool:
        """Click the exact configured shop in Douyin's multi-shop dialog.

        The dialog markup uses generated class names such as
        ``index_roleItem__vKGup`` and ``index_introName__3LLip``; matching the
        stable class fragments keeps the selector resilient to build hashes.
        Returns ``True`` when a shop was selected or no dialog is present.
        """
        browser = browser or self.browser
        target = _clean(self.account.get("shopName"))
        if browser is None or not target:
            return True
        try:
            items = browser.find_elements(
                By.CSS_SELECTOR,
                "[class*='roleList'] [class*='roleItem']",
            )
        except Exception:
            return False
        if not items:
            # The picker shell is often rendered before its asynchronous role
            # list. Returning False makes WebDriverWait keep polling instead
            # of treating an empty list as a completed selection.
            return False
        found_name = False
        for item in items:
            try:
                names = item.find_elements(
                    By.CSS_SELECTOR,
                    "[class*='introName']",
                )
                name = next((_clean(getattr(node, "text", "")) for node in names if _clean(getattr(node, "text", ""))), "")
                found_name = found_name or bool(name)
                if name != target:
                    continue
                if getattr(item, "is_displayed", lambda: True)():
                    self._pause_before_action(f"选择店铺 {target}")
                    item.click()
                    WebDriverWait(browser, 60).until(
                        lambda current: not self._shop_selection_present(current)
                    )
                    return True
            except TimeoutException:
                return False
            except Exception:
                continue
        if not found_name:
            # Role cards can exist before their names are filled by the API.
            # Keep polling until the card content is available.
            return False
        raise RuntimeError(f"登录后店铺选择对话框中未找到配置店铺: {target}")

    def _login_surface_present(self, browser: Any | None = None) -> bool:
        browser = browser or self.browser
        if browser is None:
            return False
        for selector in (
            "input[fieldname='item_label_email']",
            "input[type='email']",
            "input[fieldname='item_label_pwd']",
            "input[type='password']",
        ):
            try:
                elements = browser.find_elements(By.CSS_SELECTOR, selector)
            except Exception:
                continue
            for element in elements:
                is_displayed = getattr(element, "is_displayed", lambda: True)
                if is_displayed():
                    return True
        return False

    def _authenticated_surface_present(self, browser: Any | None = None) -> bool:
        browser = browser or self.browser
        if browser is None or self._login_surface_present(browser):
            return False
        try:
            current_url = str(getattr(browser, "current_url", "")).lower()
            return bool(
                browser.find_elements(By.ID, "app_subContainer")
                or browser.find_elements(By.CSS_SELECTOR, "tr.auxo-table-row")
                or (
                    "/login" not in current_url
                    and ("/ffa/" in current_url or "/mshop/" in current_url)
                    and not self._shop_selection_present(browser)
                )
            )
        except Exception:
            return False

    def _complete_email_login(self) -> None:
        """Complete Douyin email/password login on the common login page."""
        # 已在业务页或店铺选择页时不要再登录（profile 登录态复用）
        if (self._authenticated_surface_present()
                or self._shop_selection_present()):
            LOGGER.info("复用已有登录态，跳过邮箱登录: shop=%s",
                        self.account.get("shopName"))
            return
        email = _clean(self.account.get("email"))
        password = _clean(self.account.get("password"))
        if not email or not password:
            raise ValueError(
                "邮箱登录需要在输入 JSON 配置 email，并填写账号 password 或设置 DOUYIN_PRESCRIPTION_PASSWORD 环境变量"
            )
        # 登录页默认是手机号模式时，先切到邮箱登录
        if not self._login_surface_present():
            try:
                switch = self._wait_login_element(
                    (
                        (By.CSS_SELECTOR, ".switch-type-switch .email"),
                        (By.XPATH,
                         '//*[contains(@class,"switch-type-switch")]'
                         '//*[contains(normalize-space(.),"邮箱") or '
                         'contains(normalize-space(.),"账号密码") or '
                         'contains(normalize-space(.),"密码登录")]'),
                        (By.XPATH, '//*[normalize-space()="邮箱登录"]'),
                    ),
                    clickable=True,
                )
                LOGGER.info("切换到邮箱登录方式: shop=%s",
                            self.account.get("shopName"))
                switch.click()
                self._random_wait()
            except TimeoutException:
                body = self.browser.execute_script(
                    "return (document.body.innerText||'').slice(0,600)"
                )
                raise RuntimeError(
                    f"未找到邮箱登录切换按钮: shop={self.account.get('shopName')} "
                    f"url={self.browser.current_url} body={body!r}"
                )
        email_input = self._wait_login_element((
            (By.CSS_SELECTOR, "input[fieldname='item_label_email']"),
            (By.CSS_SELECTOR, "input[type='email']"),
            (By.CSS_SELECTOR, "input[placeholder*='邮箱']"),
            (By.CSS_SELECTOR, "input[name='email']"),
        ))
        password_input = self._wait_login_element((
            (By.CSS_SELECTOR, "input[fieldname='item_label_pwd']"),
            (By.CSS_SELECTOR, "input[type='password']"),
            (By.CSS_SELECTOR, "input[placeholder*='密码']"),
            (By.CSS_SELECTOR, "input[name='password']"),
        ))
        self._pause_before_action("点击邮箱输入框")
        email_input.click()
        self._pause_before_action("清空并填写邮箱")
        email_input.clear()
        email_input.send_keys(email)
        self._pause_before_action("点击密码输入框")
        password_input.click()
        self._pause_before_action("清空并填写密码")
        password_input.clear()
        password_input.send_keys(password)
        # Douyin's common login page submits automatically when the agreement
        # checkbox is selected. Do not wait for or click a second 登录 button:
        # the form can already have been replaced by the shop picker/captcha.
        self._accept_login_agreement()

    def _accept_login_agreement(self) -> None:
        """Select the visible agreement label before submitting login.

        The policy checkbox input is visually hidden in the login widget, so
        waiting for a displayed ``input[type=checkbox]`` can never find it.
        The surrounding label remains clickable and is tied to the input by
        the browser's native checkbox behavior.
        """
        browser = self.browser
        if browser is None:
            return
        selectors = (
            (By.CSS_SELECTOR, "[class*='policyWrapper'] label.auxo-checkbox-wrapper"),
            (By.XPATH, "//*[contains(@class,'policyWrapper')]//label[.//input[@type='checkbox']]"),
            (By.XPATH, "//*[contains(normalize-space(.),'登录即代表同意')]//preceding::input[@type='checkbox'][1]"),
        )
        def locate() -> tuple[Any, Any] | None:
            for by, value in selectors:
                try:
                    candidates = browser.find_elements(by, value)
                    if not candidates:
                        continue
                    candidate = candidates[0]
                    input_element = candidate
                    nested = candidate.find_elements(
                        By.CSS_SELECTOR, "input[type='checkbox']"
                    )
                    if nested:
                        input_element = nested[0]
                    return candidate, input_element
                except Exception:
                    continue
            return None

        for attempt in range(3):
            located = locate()
            if located is None:
                # Older login builds may omit the policy block when already agreed.
                return
            candidate, input_element = located
            try:
                is_selected = getattr(input_element, "is_selected", None)
                selected = bool(is_selected()) if callable(is_selected) else str(
                    input_element.get_attribute("checked") or ""
                ).lower() in {"true", "checked"}
                if selected:
                    return
                self._pause_before_action("勾选登录协议")
                try:
                    candidate.click()
                except Exception:
                    if hasattr(browser, "execute_script"):
                        # Re-locate after the policy component re-rendered.
                        refreshed = locate()
                        if refreshed is None:
                            continue
                        candidate, input_element = refreshed
                        browser.execute_script("arguments[0].click();", candidate)
                    else:
                        raise
                self._random_wait()
                try:
                    is_selected = getattr(input_element, "is_selected", None)
                    if callable(is_selected) and is_selected():
                        return
                except StaleElementReferenceException:
                    # React may replace the checkbox immediately after click;
                    # re-read the current DOM on the next attempt.
                    continue
                refreshed = locate()
                if refreshed is None:
                    return
                _, current_input = refreshed
                current_selected = getattr(current_input, "is_selected", None)
                if callable(current_selected) and current_selected():
                    return
            except StaleElementReferenceException:
                if attempt == 2:
                    raise
                continue
        raise RuntimeError("登录协议复选框在页面重绘期间无法稳定勾选")

    # Compatibility name for callers that still invoke the former login hook.
    # The implementation is email login only; no phone or OTP step remains.
    _complete_otp_login = _complete_email_login

    def _wait_login_element(
        self,
        locators: Sequence[tuple[str, str]],
        *,
        clickable: bool = False,
    ) -> Any:
        def find(browser: Any) -> Any:
            for by, value in locators:
                elements = browser.find_elements(by, value)
                for element in elements:
                    is_displayed = getattr(element, "is_displayed", lambda: True)
                    if not is_displayed():
                        continue
                    if clickable:
                        is_enabled = getattr(element, "is_enabled", lambda: True)
                        get_attribute = getattr(element, "get_attribute", lambda _: None)
                        class_names = str(get_attribute("class") or "").split()
                        if (
                            not is_enabled()
                            or "disable" in class_names
                            or get_attribute("disabled") is not None
                        ):
                            continue
                    return element
            return False

        return WebDriverWait(self.browser, 20).until(find)

    def start(self) -> dict[str, int]:
        self._ensure_browser()
        if not self.page_shop_name:
            raise RuntimeError("当前页面未获取到店铺名称，已中止流程以防止误审核")
        print(f"[抖音处方] 当前店铺名称: {self.page_shop_name}")
        self._select_all_tab()
        summary = {
            "approved": 0,
            "rejected": 0,
            "callbacks": 0,
            "submitted": 0,
            "failed": 0,
        }
        approved_orders = self.api.approved_orders(self.platform, self.shop_name)
        for order in approved_orders:
            if not order.third_order_code:
                continue
            try:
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
                print(
                    "[抖音处方] consumeCallback 上报数据: "
                    f"{json.dumps(callback_payload, ensure_ascii=False)}"
                )
                self.api.consume_callback(order.third_order_code, self.platform)
                summary["callbacks"] += 1
            except Exception as exc:
                summary["failed"] += 1
                LOGGER.exception(
                    "订单处理失败: order=%s type=%s msg=%r url=%s",
                    order.third_order_code, type(exc).__name__,
                    getattr(exc, "msg", None),
                    getattr(self.browser, "current_url", ""),
                )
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
                missing = missing_submit_fields(payload)
                if missing:
                    raise ValueError(
                        _incomplete_payload_message(detail, payload, missing)
                    )
                print(
                    "[抖音处方] submit 上报数据: "
                    f"{json.dumps(payload, ensure_ascii=False, default=str)}"
                )
                self.api.submit(payload)
                summary["submitted"] += 1
            except Exception as exc:
                summary["failed"] += 1
                print(f"[抖音处方] 待审核处方提交失败: {exc}")
            finally:
                self._close_detail()
        return summary

    def _select_all_tab(self) -> None:
        locator = (By.XPATH, '//*[@role="tab" and normalize-space()="全部"]')
        tab = WebDriverWait(self.browser, 20).until(
            EC.presence_of_element_located(locator)
        )
        if _clean(tab.get_attribute("aria-selected")).lower() != "true":
            tab.click()
            WebDriverWait(self.browser, 20).until(
                lambda browser: any(
                    _clean(item.get_attribute("aria-selected")).lower() == "true"
                    for item in browser.find_elements(*locator)
                )
            )
            self._random_wait()

    def search_and_review_order(self, order: ApprovedOrder) -> Mapping[str, Any] | None:
        self.search_order(order.third_order_code)
        results = self._order_results()
        if not results:
            print(f"[抖音处方] 未找到订单 {order.third_order_code} 对应处方")
            return None
        first_order_id = results[0][1]
        if first_order_id != order.third_order_code:
            print(
                f"[抖音处方] 搜索订单 {order.third_order_code} 后首行订单ID为 "
                f"{first_order_id or '空'}，跳过平台审核并直接回调"
            )
            return None
        action = {2: "审核通过", 6: "驳回"}.get(_int_value(order.audit_status))
        if action is None:
            raise ValueError(f"不支持的 auditStatus: {order.audit_status!r}")
        matching_rows = [
            (row, _clean(row.get_attribute("data-row-key")))
            for row, order_id in results
            if order_id == order.third_order_code
        ]
        if matching_rows and all(
            self._row_has_status(row, "审核通过") for row, _ in matching_rows
        ):
            print(
                f"[抖音处方] 订单 {order.third_order_code} 列表状态为审核通过，"
                "跳过重复审核并直接回调"
            )
            return None
        detail: Mapping[str, Any] | None = None
        for index, (initial_row, row_key) in enumerate(matching_rows, start=1):
            row = (
                initial_row
                if index == 1
                else self._find_order_row_by_key(row_key)
            )
            if row is None:
                raise RuntimeError(
                    f"订单 {order.third_order_code} 第 {index}/{len(matching_rows)} 行已无法重新定位"
                )
            if self._row_has_status(row, "审核通过"):
                detail = detail or {}
                continue
            self._click_audit(row)
            try:
                detail = self.collect_detail(order_id=order.third_order_code)
                if not self._has_visible_button(action):
                    raise RuntimeError(f"审核抽屉中不存在可操作的“{action}”按钮")
                self._click_text(action)
                self._wait_detail_status(action, order_id=order.third_order_code)
            finally:
                self._close_detail()
        if detail is None:
            raise RuntimeError(f"订单 {order.third_order_code} 没有可审核的列表行")
        return detail

    @staticmethod
    def _row_has_status(row: Any, expected_status: str) -> bool:
        """Return whether a prescription list row contains the given status td."""
        find_elements = getattr(row, "find_elements", None)
        if not callable(find_elements):
            return False
        try:
            cells = find_elements(By.XPATH, "./td")
        except Exception:
            return False
        return any(_clean(getattr(cell, "text", "")) == expected_status for cell in cells)

    def search_order(self, order_id: str) -> None:
        previous_result = self._first_order_result()
        input_el = WebDriverWait(self.browser, 20).until(
            EC.presence_of_element_located((By.ID, "orderId"))
        )
        input_el.click()
        input_el.send_keys(Keys.CONTROL, "a")
        input_el.send_keys(str(order_id))
        self._random_wait()
        self._click_query()

        def refreshed(browser: Any) -> bool:
            result = self._first_order_result()
            if result is None:
                return "暂无" in browser.find_element(By.TAG_NAME, "body").text
            row, first_order_id = result
            if first_order_id == str(order_id) or previous_result is None:
                return True
            previous_row, previous_order_id = previous_result
            return row != previous_row or first_order_id != previous_order_id

        WebDriverWait(self.browser, 30).until(
            refreshed
        )
        self._random_wait()

    def _click_query(self) -> None:
        buttons = self.browser.find_elements(
            By.XPATH, '//button[normalize-space()="查询"]'
        )
        if not buttons:
            raise RuntimeError("处方查询按钮不存在")
        buttons[-1].click()
        self._random_wait()

    def _order_results(self) -> list[tuple[Any, str]]:
        tables = self.browser.find_elements(
            By.XPATH,
            '//table[.//thead/tr[1]/th[normalize-space()="订单ID"]]',
        )
        if not tables:
            return []
        table = tables[0]
        rows = table.find_elements(
            By.CSS_SELECTOR,
            "tbody tr.aurora-table-row[data-row-key], tbody tr.auxo-table-row[data-row-key]",
        )
        if not rows:
            return []
        headers = [
            _clean(header.text)
            for header in table.find_elements(By.XPATH, ".//thead/tr[1]/th")
        ]
        try:
            order_id_index = headers.index("订单ID")
        except ValueError as exc:
            raise RuntimeError("处方列表未找到“订单ID”表头") from exc
        results: list[tuple[Any, str]] = []
        for row in rows:
            cells = row.find_elements(By.XPATH, "./td")
            if order_id_index >= len(cells):
                continue
            results.append((row, _clean(cells[order_id_index].text)))
        return results

    def _first_order_result(self) -> tuple[Any, str] | None:
        results = self._order_results()
        return results[0] if results else None

    def _find_order_row_by_key(self, row_key: str) -> Any | None:
        if not row_key:
            return None
        rows = self.browser.find_elements(
            By.CSS_SELECTOR,
            "tr.aurora-table-row[data-row-key], tr.auxo-table-row[data-row-key]",
        )
        return next(
            (
                row
                for row in rows
                if _clean(row.get_attribute("data-row-key")) == row_key
            ),
            None,
        )

    def _click_audit(self, row: Any) -> None:
        buttons = row.find_elements(By.XPATH, './/button[normalize-space()="审核"]')
        if not buttons:
            raise RuntimeError("处方审核按钮不存在")
        buttons[0].click()
        self._random_wait()

    def _click_view(self, row: Any) -> None:
        """Open a pending prescription for detail collection."""
        buttons = row.find_elements(By.XPATH, './/button[normalize-space()="查看"]')
        if not buttons:
            raise RuntimeError("处方查看按钮不存在")
        button = buttons[0]
        self.browser.execute_script(
            "arguments[0].scrollIntoView({block: 'center', inline: 'center'});",
            button,
        )
        try:
            WebDriverWait(self.browser, 10).until(
                lambda _browser: button.is_displayed() and button.is_enabled()
            )
            button.click()
        except Exception:
            self.browser.execute_script("arguments[0].click();", button)
        self._random_wait()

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
                self._random_wait()
                return
            except Exception:
                pass
        try:
            self.browser.switch_to.active_element.send_keys(Keys.ESCAPE)
            self._random_wait()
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
                By.XPATH,
                f'.//*[normalize-space()="{label}" or '
                f'normalize-space()="{label}：" or normalize-space()="{label}:"]',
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
                    parent_text = _clean(element.find_element(By.XPATH, "..").text)
                    for prefix in (label, f"{label}：", f"{label}:"):
                        if parent_text.startswith(prefix):
                            remainder = _clean(parent_text[len(prefix) :])
                            if remainder:
                                return remainder.splitlines()[0]
                    lines = [_clean(line) for line in parent_text.splitlines()]
                    lines = [line for line in lines if line and line != label]
                    if lines:
                        return lines[0]
                except Exception:
                    continue
        container_text = _clean(getattr(container, "text", ""))
        for label in labels:
            match = re.search(rf"{re.escape(label)}\s*[：:]\s*([^\s]+)", container_text)
            if match:
                return _clean(match.group(1))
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
        image_elements = container.find_elements(
            By.XPATH,
            './/*[@src or @data-src or @data-original or @href or contains(@style,"url(")]',
        )
        for image in image_elements:
            candidates = [
                image.get_attribute("currentSrc"),
                image.get_attribute("src"),
                image.get_attribute("data-src"),
                image.get_attribute("data-original"),
                image.get_attribute("href"),
            ]
            style = _clean(image.get_attribute("style"))
            candidates.extend(re.findall(r'url\(["\']?([^"\')]+)', style))
            for candidate in candidates:
                src = _clean(candidate)
                if (
                    src.startswith(("http://", "https://"))
                    and not src.lower().endswith(".svg")
                    and src not in images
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

    def _find_action_buttons(self, text: str) -> list:
        """找审核动作按钮：兼容多种文案及 button/role=button。"""
        aliases = {
            "审核通过": ["审核通过", "通过", "确认通过"],
            "驳回": ["驳回", "审核驳回", "确认驳回", "拒绝"],
        }.get(text, [text])
        buttons = []
        for alias in aliases:
            buttons.extend(self.browser.find_elements(
                By.XPATH,
                f'//button[contains(normalize-space(.),"{alias}")]'
                f' | //*[@role="button"][contains(normalize-space(.),"{alias}")]',
            ))
        return [b for b in buttons if getattr(b, "is_displayed", lambda: True)()]

    def _has_visible_button(self, text: str) -> bool:
        return bool(self._find_action_buttons(text))

    def _click_text(self, text: str) -> None:
        buttons = self._find_action_buttons(text)
        if not buttons:
            raise RuntimeError(f"按钮不存在: {text}")
        button = buttons[-1]
        try:
            button.click()
        except Exception:
            # 遮罩拦截时用 JS 点击绕过
            self.browser.execute_script("arguments[0].click();", button)
        self._random_wait()

    def _wait_detail_status(self, text: str, order_id: str | None = None) -> None:
        """点完审核按钮后重新查询订单并核对列表状态，而不是猜 toast 文案。"""
        expected = "审核通过" if text == "审核通过" else "审核驳回"
        if not order_id:
            # 兜底：没有订单号时沿用旧的成功文案判断
            success_words = ("处理成功", "审核成功", "操作成功", "审核通过", "已审核")

            def completed(browser: Any) -> bool:
                body_text = _clean(browser.find_element(By.TAG_NAME, "body").text)
                return any(word in body_text for word in success_words)

            WebDriverWait(self.browser, 30).until(completed)
            return

        deadline = time.monotonic() + 60
        last_status = ""
        while time.monotonic() < deadline:
            try:
                self._close_detail()          # 关掉抽屉，避免遮挡列表
                self.search_order(order_id)   # 重新查询，等列表刷新
                rows = [
                    row for row, oid in self._order_results()
                    if oid == order_id
                ]
                if rows:
                    cells = rows[0].find_elements(By.XPATH, "./td")
                    last_status = " | ".join(
                        _clean(c.text) for c in cells if _clean(c.text)
                    )
                    if any(self._row_has_status(row, expected) for row in rows):
                        LOGGER.info("订单 %s 状态已确认为 %s", order_id, expected)
                        return
            except Exception as exc:
                LOGGER.warning("复查订单状态异常: %s", exc)
            time.sleep(3)

        raise RuntimeError(
            f"审核后复查状态超时: order={order_id} 期望={expected} "
            f"最后状态={last_status!r} url={self.browser.current_url}"
        )

    def _select_pending_status(self) -> None:
        self._close_detail()  # 清掉可能残留的抽屉/遮罩

        selector = WebDriverWait(self.browser, 30).until(
            EC.element_to_be_clickable(
                (
                    By.XPATH,
                    '//*[@id="reviewStatus"]/ancestor::div['
                    'contains(concat(" ",normalize-space(@class)," ")," aurora-select ") '
                    'or contains(concat(" ",normalize-space(@class)," ")," auxo-select ")][1]',
                )
            )
        )
        try:
            selector.click()
        except Exception:
            # list-a25QFH 等容器挡住时用 JS 点击
            self.browser.execute_script("arguments[0].click();", selector)
        self._random_wait()

        # 用 title 精确定位可见选项
        option = WebDriverWait(self.browser, 20).until(
            EC.element_to_be_clickable(
                (
                    By.XPATH,
                    '//div[contains(@class,"aurora-select-item-option")]'
                    '[@title="待审核"]',
                )
            )
        )
        try:
            option.click()
        except Exception:
            self.browser.execute_script("arguments[0].click();", option)
        self._random_wait()

    def _dump_pending_rows(self, tag: str = "") -> None:
        """打印当前列表每一行的状态，定位 every() 判定失败的原因。"""
        try:
            rows = self.browser.execute_script("""
                return Array.from(document.querySelectorAll(
                    'tr.aurora-table-row[data-row-key], tr.auxo-table-row[data-row-key]'
                )).map((row, idx) => {
                    const cells = Array.from(row.querySelectorAll('td'))
                        .map(c => (c.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 40));
                    return {
                        idx: idx,
                        key: row.getAttribute('data-row-key'),
                        hasWord: (row.innerText || '').includes('待审核'),
                        text: (row.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 120),
                        cells: cells,
                    };
                });
            """)
        except Exception as exc:
            print(f"[抖音处方] 行诊断读取失败{tag}: {exc}")
            return
        print(f"[抖音处方] 列表行诊断{tag}: 共 {len(rows)} 行")
        for row in rows:
            flag = "OK" if row.get("hasWord") else "不匹配"
            print(
                f"  行{row['idx']} key={row.get('key')!r} [{flag}] "
                f"text={row.get('text')!r} cells={row.get('cells')}"
            )

    @staticmethod
    def _pending_results_ready(browser: Any) -> bool:
        return bool(
            browser.execute_script(
                """
                const rows = Array.from(document.querySelectorAll(
                    'tr.aurora-table-row[data-row-key], tr.auxo-table-row[data-row-key]'
                ));
                if (rows.length > 0) {
                    return rows.every(row => row.innerText.includes('待审核'));
                }
                return document.body.innerText.includes('暂无');
                """
            )
        )

    def _pending_row_keys(self) -> list[str]:
        return self.browser.execute_script(
            """
            return Array.from(document.querySelectorAll(
                'tr.aurora-table-row[data-row-key], tr.auxo-table-row[data-row-key]'
            )).map(row => row.getAttribute('data-row-key'));
            """
        )

    def _pagination_state(self) -> dict[str, Any]:
        return self.browser.execute_script(
            """
            const active = document.querySelector(
                'li.aurora-pagination-item-active, li.auxo-pagination-item-active'
            );
            const next = document.querySelector(
                'li.aurora-pagination-next, li.auxo-pagination-next'
            );
            const button = next?.querySelector('button');
            return {
                page: active?.innerText.trim() || '',
                hasNext: Boolean(next && button),
                disabled: Boolean(
                    !next ||
                    !button ||
                    button.disabled ||
                    next.getAttribute('aria-disabled') === 'true' ||
                    next.classList.contains('aurora-pagination-disabled') ||
                    next.classList.contains('auxo-pagination-disabled')
                ),
            };
            """
        )

    def _advance_pending_page(self, current_page: str) -> bool:
        state = self._pagination_state()
        if not state.get("hasNext") or state.get("disabled"):
            return False
        clicked = self.browser.execute_script(
            """
            const next = document.querySelector(
                'li.aurora-pagination-next, li.auxo-pagination-next'
            );
            const button = next?.querySelector('button');
            if (
                !next ||
                !button ||
                button.disabled ||
                next.getAttribute('aria-disabled') === 'true' ||
                next.classList.contains('aurora-pagination-disabled') ||
                next.classList.contains('auxo-pagination-disabled')
            ) {
                return false;
            }
            button.click();
            return true;
            """
        )
        if not clicked:
            return False
        try:
            WebDriverWait(self.browser, 30).until(
                lambda b: self._pagination_state().get("page") != current_page
            )
            WebDriverWait(self.browser, 30).until(self._pending_results_ready)
        except TimeoutException:
            print(f"[抖音处方] 翻页等待超时: current_page={current_page}，停止翻页")
            return False
        self._random_wait()
        return True

    def iter_pending_details(self) -> Iterable[dict[str, Any]]:
        self._select_pending_status()
        order_input = self.browser.find_elements(By.ID, "orderId")
        if order_input:
            order_input[0].click()
            order_input[0].send_keys(Keys.CONTROL, "a")
            order_input[0].send_keys(Keys.BACKSPACE)
            self._random_wait()
        self._click_query()
        try:
            WebDriverWait(self.browser, 30).until(self._pending_results_ready)
        except TimeoutException:
            self._dump_pending_rows("(待审核列表就绪超时)")
            print(f"[抖音处方] 跳过待审核采集: url={self.browser.current_url}")
            return
        self._dump_pending_rows("(待审核筛选后)")
        print(
            "[抖音处方] 待审核列表状态: "
            f"url={self.browser.current_url} rowKeys={self._pending_row_keys()}"
        )
        seen: set[str] = set()
        while True:
            row_keys = [
                row_key for row_key in self._pending_row_keys() if row_key not in seen
            ]
            for row_key in row_keys:
                seen.add(row_key)
                try:
                    fresh_rows = self.browser.find_elements(
                        By.CSS_SELECTOR,
                        f'tr.aurora-table-row[data-row-key="{row_key}"], '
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

            current_page = self._pagination_state().get("page", "")
            if not self._advance_pending_page(current_page):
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


def _browser_session_alive(browser: Any) -> bool:
    if browser is None:
        return False
    process = getattr(getattr(browser, "service", None), "process", None)
    if process is not None:
        try:
            return process.poll() is None
        except Exception:
            return False
    try:
        browser.current_url
    except Exception:
        return False
    return True


def run_accounts(config: Mapping[str, Any]) -> list[dict[str, Any]]:
    LOGGER.info("run_accounts begin: account_count=%s", len(config.get("accounts", [])))
    results = []
    for account in config.get("accounts", []):
        account_config = dict(account)
        account_config.setdefault(
            "serviceUrl", config.get("serviceUrl", DEFAULT_SERVICE_URL)
        )
        flow = DouyinPrescription(account_config)
        try:
            LOGGER.info("starting account: shop=%r email_present=%s profile=%s", account.get("shopName", ""), bool(account.get("email")), flow.profile_name)
            results.append({"shopName": account.get("shopName", ""), **flow.start()})
            if not _browser_session_alive(flow.browser):
                break
        except Exception as exc:
            LOGGER.exception("account failed: shop=%r", account.get("shopName", ""))
            print(f"[抖音处方] 店铺 {account.get('shopName', '')} 处理失败: {exc}")
            service.rpawxwebhook("抖音", account.get("shopName", ""))
            results.append({"shopName": account.get("shopName", ""), "error": str(exc)})
            if not _browser_session_alive(flow.browser):
                break
        finally:
            flow.stop()
    return results


if __name__ == "__main__":
    # PyInstaller multiprocessing children must be intercepted before the
    # application starts its browser/account workflow.
    multiprocessing.freeze_support()
    LOGGER.info("process entrypoint: argv=%r frozen=%s", sys.argv, getattr(sys, "frozen", False))
    run_accounts(read_config())

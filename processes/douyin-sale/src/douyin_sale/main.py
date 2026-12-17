"""
DyShelves_selenium.py
功能：读取本地 Excel，登录抖店后台，依次完成「平台标品->发布商品」流程。
"""

import multiprocessing
import os
import re
import sys
import time
from datetime import datetime, timezone

from selenium.common.exceptions import (
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

# get_shared_client：与控价链路共用同一个店铺配置 client，避免重复查询
from common.service.price_precheck import check_one_product, get_shared_client

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)

from common.service import service
from common.utils import base
from common.utils.driver import Driver, undriver_detection
from common.service.banned_channel import (
    make_preflight,
    product_code_from_row,
    normalize_shop_name,
)
from .account_login import LoginError, ensure_account_login


WRITE_BATCH_SIZE = 10
MIN_MAIN_IMAGE_COUNT = 3
MAX_MAIN_IMAGE_COUNT = 5
PRICE_SECTION_XPATH = '//div[@id="goodsEditScrollContainer-价格库存"]'
PRICE_INPUT_XPATH = (
    '//div[@attr-field-id="价格与库存"]'
    '//td[contains(@class,"attr-column-field_price")]//input'
)
PACKAGE_VALUE_XPATH = (
    PRICE_SECTION_XPATH
    + '//*[normalize-space(.)="包装数量" or normalize-space(.)="*包装数量"]'
    '/ancestor::div[.//input[@placeholder="填写并新增规格值"]][1]'
    '//input[@placeholder="填写并新增规格值"]'
)
PACKAGE_QUANTITY_XPATH = (
    '//*[contains(@class,"popover") or contains(@class,"popup") or @role="dialog"]'
    '[.//*[contains(normalize-space(.),"包装数量")]]'
    '//input[@placeholder="请输入"]'
)
SHORT_TITLE_MAX_LENGTH = 24
SHORT_TITLE_KEYWORD_XPATH = '//div[@attr-field-id="导购短标题"]//input'
AI_MATERIAL_TOOL_ROOT_XPATH = (
    '//*[normalize-space()="AI素材工具"]'
    '/ancestor::div[.//button[normalize-space()="上传" '
    'or .//span[normalize-space()="上传"]]][1]'
)
HOME_READY_XPATH = '//div[@id="homepage-sub-app-provider"]'
LOGIN_MOBILE_XPATH = (
    '//input[@name="mobile" or @fieldname="item_label_mobile"]'
)
LOGIN_CODE_XPATH = (
    '//input[@name="mobilecaptcha" or @fieldname="item_label_verify_code"]'
)
SEND_CODE_XPATH = (
    '//div[contains(@class,"account-center-code-captcha") '
    'and contains(normalize-space(.),"发送验证码")]'
)
LOGIN_BUTTON_XPATH = (
    '//div[@id="ecomLoginForm"]'
    '//button[contains(@class,"account-center-action-button") '
    'and contains(normalize-space(.),"登录")]'
)
LOGIN_AGREEMENT_INPUT_XPATH = (
    '//div[contains(@class,"index_checkGroup")]'
    '//input[contains(concat(" ", normalize-space(@class), " "), " auxo-checkbox-input ")]'
)
LOGIN_AGREEMENT_BOX_XPATH = (
    '//div[contains(@class,"index_checkGroup")]'
    '//span[contains(concat(" ", normalize-space(@class), " "), " auxo-checkbox-inner ")]'
)
LOGIN_AGREEMENT_WRAPPER_XPATH = (
    '//div[contains(@class,"index_checkGroup")]'
    '//span[contains(concat(" ", normalize-space(@class), " "), " auxo-checkbox ")]'
)
LOGIN_INNER_AGREEMENT_XPATH = (
    '//div[@id="ecomLoginForm"]'
    '//div[contains(@class,"account-center-agreement-check")]'
)
OTP_ERROR_CODE_MAP = {
    "OTP_QUEUE_MESSAGES_FAILED": "OTP_QUEUE_READ_FAILED",
    "OTP_CODE_NOT_FOUND": "OTP_CODE_NOT_FOUND",
    "OTP_MESSAGE_NOT_FOUND": "OTP_MESSAGE_NOT_FOUND",
}


class DyShelvesSelenium:
    def __init__(self):
        self.browser = undriver_detection()
        self.driver = Driver(self.browser)
        self.wait = WebDriverWait(self.browser, 10)
        self.error_message = ""
        self.current_item_summary = ""
        self.excel_file = os.path.join(os.getcwd(), "data", "douyin.xlsx")
        self.wait_login_seconds = 300
        self.banned_preflight = None
        self._browser_quit = False

    def save_results(self, df):
        base.writeFiles(self.excel_file, df)

    def _record(self, row, index, status, error_code=None, message=None, started=None):
        writer = getattr(self, "result_writer", None)
        if writer is None:
            return
        try:
            product_id = str(product_code_from_row(row, "产品ID"))
        except Exception:
            product_id = self._clean_text(row.get("产品ID", "")) if hasattr(row, "get") else ""
        duration_ms = round((time.monotonic() - started) * 1000) if started is not None else 0
        writer.record(product_id, int(index) + 1, status,
                      error_code=error_code, message=message,
                      duration_ms=duration_ms)

    @staticmethod
    def _has_result(value):
        return value is not None and str(value) not in ("", "nan")

    @staticmethod
    def _clean_text(value):
        if value is None:
            return ""
        text = str(value).strip()
        return "" if text.lower() == "nan" else text

    @classmethod
    def _format_item_summary(cls, row):
        return " | ".join(
            [
                f"产品ID={cls._clean_text(row.get('产品ID', ''))}",
                f"SPU={cls._clean_text(row.get('SPU', ''))}",
                f"规格={cls._clean_text(row.get('规格', ''))}",
            ]
        )

    def wait_for_ele(self, locator: tuple, timeout=10):
        try:
            return WebDriverWait(self.browser, timeout).until(
                EC.presence_of_element_located(locator)
            )
        except TimeoutException:
            return None

    def wait_for_xpath(self, xpath, timeout=10):
        return self.driver.wait_for_element(xpath, timeout)

    def _visible_element(self, xpath):
        for element in self.browser.find_elements(By.XPATH, xpath):
            try:
                if element.is_displayed():
                    return element
            except StaleElementReferenceException:
                continue
        return None

    @staticmethod
    def _agreement_is_checked(wrapper):
        try:
            class_name = wrapper.get_attribute("class") or ""
            classes = set(class_name.split())
            if "auxo-checkbox-checked" in classes or "checked" in classes:
                return True
        except Exception:
            pass

        try:
            if (wrapper.get_attribute("aria-checked") or "").lower() == "true":
                return True
        except Exception:
            pass

        try:
            inputs = wrapper.find_elements(
                By.XPATH,
                './/input[contains(concat(" ", normalize-space(@class), " "), " auxo-checkbox-input ")]'
            )
            if inputs and inputs[0].is_selected():
                return True
        except Exception:
            pass

        return False

    def _agreement_wrappers(self, visible_only=False):
        wrappers = []
        for wrapper in self.browser.find_elements(
                By.XPATH, LOGIN_AGREEMENT_WRAPPER_XPATH):
            try:
                if not visible_only or wrapper.is_displayed():
                    wrappers.append(wrapper)
            except Exception:
                continue
        return wrappers

    def _inner_agreements(self, visible_only=False):
        boxes = []
        for box in self.browser.find_elements(
                By.XPATH, LOGIN_INNER_AGREEMENT_XPATH):
            try:
                if not visible_only or box.is_displayed():
                    boxes.append(box)
            except Exception:
                continue
        return boxes

    def _any_agreement_checked(self):
        wrappers = self._agreement_wrappers()
        if not wrappers:
            return True

        for wrapper in wrappers:
            if self._agreement_is_checked(wrapper):
                return True

        return False

    def _click_agreement_wrapper(self, wrapper):
        candidates = []

        try:
            inputs = wrapper.find_elements(
                By.XPATH,
                './/input[contains(concat(" ", normalize-space(@class), " "), " auxo-checkbox-input ")]'
            )
            if inputs:
                candidates.append(inputs[0])
        except Exception:
            pass

        try:
            inner = wrapper.find_elements(
                By.XPATH,
                './/span[contains(concat(" ", normalize-space(@class), " "), " auxo-checkbox-inner ")]'
            )
            if inner:
                candidates.append(inner[0])
        except Exception:
            pass

        candidates.append(wrapper)

        for candidate in candidates:
            try:
                candidate.click()
                return True
            except Exception:
                pass

            try:
                self.browser.execute_script("arguments[0].click();", candidate)
                return True
            except Exception:
                continue

        return False

    def _agreement_states(self):
        states = []
        for wrapper in self._agreement_wrappers():
            try:
                class_name = wrapper.get_attribute("class") or ""
                visible = "visible" if wrapper.is_displayed() else "hidden"
                states.append(f"{visible}:{class_name}")
            except Exception:
                continue

        for box in self._inner_agreements():
            try:
                class_name = box.get_attribute("class") or ""
                visible = "visible" if box.is_displayed() else "hidden"
                states.append(f"{visible}:{class_name}")
            except Exception:
                continue

        return states

    def _ensure_login_agreement_checked(self):
        try:
            wrappers = self._agreement_wrappers()
            if not wrappers:
                self.log_step(
                    "协议状态",
                    "未发现底部协议组件，继续提交登录",
                )
                return True

            if self._any_agreement_checked():
                self.log_step(
                    "用户协议已勾选",
                    "底部 auxo-checkbox 已 checked",
                )
                return True

            for _ in range(3):
                for wrapper in wrappers:
                    if self._agreement_is_checked(wrapper):
                        continue

                    self._click_agreement_wrapper(wrapper)
                    self.wait_after_ui_action()

                    wrappers = self._agreement_wrappers()
                    if self._any_agreement_checked():
                        self.log_step(
                            "用户协议已勾选",
                            "点击底部协议后 checked",
                        )
                        return True

            states = self._agreement_states()
            self.log_step(
                "协议状态",
                " | ".join(states) or "无协议元素，继续提交登录",
            )
            return True
        except Exception as exc:
            self.log_step(
                "协议状态异常",
                f"{type(exc).__name__}，继续提交登录",
            )
            return True

    def _detect_login_or_home(self, timeout=30):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._visible_element(HOME_READY_XPATH):
                return "home"
            if self._visible_element(LOGIN_MOBILE_XPATH):
                return "login"
            time.sleep(0.5)
        return "timeout"

    @staticmethod
    def _otp_error_code(exc):
        raw = ""
        if getattr(exc, "args", None):
            raw = str(exc.args[0])
        return OTP_ERROR_CODE_MAP.get(raw, "OTP_WAIT_FAILED")

    @staticmethod
    def _parse_enqueued_at(value):
        if not value:
            return None
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()

    def _fetch_otp_code_from_queue(self):
        from rpa_sdk import extract_code

        client = getattr(self, "otp_client", None)
        queue_id = getattr(self, "otp_queue_id", "")
        timeout_seconds = getattr(self, "otp_timeout_seconds", 120)

        if client is None or not queue_id:
            self.error_code = "OTP_CONFIG_INVALID"
            raise RuntimeError("OTP_CONFIG_INVALID")

        deadline = time.monotonic() + timeout_seconds
        freshness_seconds = 5 * 60
        seen_message_ids = set()

        while time.monotonic() < deadline:
            payload = client.queue_messages(queue_id, page=1, page_size=20)
            items = payload.get("items", []) if isinstance(payload, dict) else []
            now_ts = time.time()

            candidates = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                if str(item.get("status", "")) != "AVAILABLE":
                    continue

                message_id = str(item.get("messageId") or "")
                if not message_id or message_id in seen_message_ids:
                    continue

                enqueued_ts = self._parse_enqueued_at(item.get("enqueuedAt"))
                if enqueued_ts is None or enqueued_ts < now_ts - freshness_seconds:
                    continue

                candidates.append((enqueued_ts, message_id, item))

            if candidates:
                candidates.sort(key=lambda row: row[0], reverse=True)
                _enqueued_ts, message_id, item = candidates[0]
                seen_message_ids.add(message_id)

                content = str(item.get("content") or "")
                try:
                    code = extract_code(content)
                except Exception as exc:
                    self.error_code = "OTP_CODE_NOT_FOUND"
                    raise RuntimeError("OTP_CODE_NOT_FOUND") from exc

                result_writer = getattr(self, "result_writer", None)
                if result_writer is not None and hasattr(result_writer, "set_context"):
                    result_writer.set_context(otpMessageId=message_id)

                self.log_step("OTP消息已获取", f"messageId={message_id}")
                return code

            time.sleep(0.5)

        self.error_code = "OTP_MESSAGE_NOT_FOUND"
        raise RuntimeError("OTP_MESSAGE_NOT_FOUND")

    def _send_login_code(self, cache_name, auto_otp=False):
        mobile = getattr(self, "login_mobile", "").strip()
        if not mobile:
            self.log_step(
                "等待人工登录",
                f"未配置 loginPhone，请手动输入手机号和验证码，缓存={cache_name}",
            )
            return True

        mobile_input = self._visible_element(LOGIN_MOBILE_XPATH)
        if not mobile_input:
            return self.set_error("登录失败：未找到手机号输入框")

        try:
            mobile_input.clear()
            mobile_input.send_keys(mobile)
            self.wait_after_ui_action()
        except Exception as exc:
            return self.set_error(f"登录失败：手机号填写失败: {type(exc).__name__}")

        send_code = None
        for _ in range(20):
            candidate = self._visible_element(SEND_CODE_XPATH)
            class_name = candidate.get_attribute("class") if candidate else ""
            if candidate and "disable" not in (class_name or ""):
                send_code = candidate
                break
            time.sleep(0.5)

        if not send_code:
            return self.set_error("登录失败：发送验证码按钮不可用")

        try:
            send_code.click()
            self.wait_after_ui_action()
        except Exception as exc:
            return self.set_error(f"登录失败：发送验证码失败: {type(exc).__name__}")

        masked = mobile[:3] + "****" + mobile[-4:] if len(mobile) >= 7 else "****"
        self.log_step(
            "验证码已发送",
            f"手机号={masked} 缓存={cache_name}"
            + ("，等待队列验证码" if auto_otp else "，请在浏览器输入验证码"),
        )
        return True

    def _complete_otp_login(self, cache_name):
        mobile = getattr(self, "login_mobile", "").strip()
        if not mobile or getattr(self, "otp_client", None) is None:
            self.log_step("等待人工登录", f"未配置自动验证码登录，缓存={cache_name}")
            return True

        try:
            if not self._ensure_login_agreement_checked():
                return False

            from rpa_sdk import profiles
            if profiles.managed():
                channel=os.getenv("DOUYIN_OTP_CHANNEL_ID", "").strip()
                if not channel:
                    raise RuntimeError("OTP_CONFIG_INVALID")
                def send_once():
                    if not self._send_login_code(cache_name, auto_otp=True):
                        raise RuntimeError("OTP_SEND_FAILED")
                code=self.otp_client.send_and_wait_code(channel=channel,send_code=send_once,
                    timeout_seconds=getattr(self,"otp_timeout_seconds",120))
            else:
                if not self._send_login_code(cache_name, auto_otp=True):
                    return False
                code = self._fetch_otp_code_from_queue()

            code_input = self._visible_element(LOGIN_CODE_XPATH)
            if not code_input:
                return self.set_error("登录失败：未找到验证码输入框")

            code_input.clear()
            code_input.send_keys(code)
            self.wait_after_ui_action()
            self.log_step("验证码已填入", "准备校验用户协议")

            if not self._ensure_login_agreement_checked():
                self.log_step(
                    "OTP登录失败",
                    self.error_message or "用户协议勾选失败",
                )
                return False

            login_button = self._visible_element(LOGIN_BUTTON_XPATH)
            if not login_button:
                return self.set_error("登录失败：未找到登录按钮")

            login_button.click()
            self.wait_after_ui_action()

            self.log_step("验证码已提交", f"缓存={cache_name}")
            return True
        except Exception as exc:
            if not getattr(self, "error_code", ""):
                self.error_code = self._otp_error_code(exc)
            self.error_message = f"OTP 登录失败：{self.error_code}"
            self.log_step("OTP 登录失败", self.error_code)
            return False

    def log_step(self, stage, detail=""):
        message = f"[抖音] {stage}"
        if self.current_item_summary:
            message = f"{message}: {self.current_item_summary}"
        if detail:
            message = f"{message} | {detail}"
        print(message)

    def set_error(self, message):
        self.error_message = message
        return False

    def wait_after_ui_action(self):
        base.wait_random_time(2, 3)

    def _click_with_script(self, element):
        try:
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center', inline: 'center'});"
                "arguments[0].click();",
                element,
            )
            return True
        except Exception:
            try:
                element.click()
                return True
            except Exception:
                return False

    def _reveal_image_delete_action(self, element):
        """Hover an image card so Douyin renders its delete action."""
        # Clicking the card opens the AI material editor for some products.
        # Hovering alone reveals the delete layer without changing page state.
        try:
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center', inline: 'center'});",
                element,
            )
            ActionChains(self.browser).move_to_element(element).pause(0.5).perform()
            return True
        except Exception:
            try:
                self.browser.execute_script(
                    "arguments[0].scrollIntoView({block: 'center'});"
                    "for (const type of ['mouseover', 'mouseenter', 'mousemove']) {"
                    "  arguments[0].dispatchEvent(new MouseEvent(type, {"
                    "    bubbles: true, view: window"
                    "  }));"
                    "}",
                    element,
                )
                time.sleep(0.5)
                return True
            except Exception:
                return False

    def _confirm_image_delete_if_needed(self):
        confirm_xpath = (
            '//div[contains(@class,"popover") or contains(@class,"popconfirm") '
            'or contains(@class,"modal")]//button['
            './/span[normalize-space()="确定"] or normalize-space()="确定" '
            'or .//span[normalize-space()="确认"] or normalize-space()="确认"]'
        )
        for button in self.browser.find_elements(By.XPATH, confirm_xpath):
            if self._click_with_script(button):
                self.wait_after_ui_action()
                return True
        return False

    def _delete_existing_images(
        self, label, preview_xpath, delete_xpath, reveal_xpath=None
    ):
        preview_count = len(self.browser.find_elements(By.XPATH, preview_xpath))
        attempts = 0
        while preview_count > 0 and attempts < 60:
            if reveal_xpath:
                reveal_targets = self.browser.find_elements(By.XPATH, reveal_xpath)
                if reveal_targets and not self._reveal_image_delete_action(
                    reveal_targets[-1]
                ):
                    return self.set_error(f"商品提交失败,{label}操作按钮唤起失败")

            delete_buttons = self.browser.find_elements(By.XPATH, delete_xpath)
            visible_buttons = []
            for button in delete_buttons:
                try:
                    if button.is_displayed():
                        visible_buttons.append(button)
                except Exception:
                    visible_buttons.append(button)
            if visible_buttons:
                delete_buttons = visible_buttons
            if not delete_buttons:
                return self.set_error(f"商品提交失败,{label}删除按钮不存在")

            self.log_step(f"删除已有{label}", f"剩余{preview_count}张")
            if not self._click_with_script(delete_buttons[-1]):
                return self.set_error(f"商品提交失败,{label}删除失败")
            self._confirm_image_delete_if_needed()
            self.wait_after_ui_action()

            for _ in range(5):
                new_count = len(self.browser.find_elements(By.XPATH, preview_xpath))
                if new_count < preview_count:
                    preview_count = new_count
                    break
                time.sleep(1)
            else:
                return self.set_error(f"商品提交失败,{label}删除未生效")
            attempts += 1

        if preview_count > 0:
            return self.set_error(f"商品提交失败,{label}未删除完成")
        return True

    def _delete_existing_main_images(self):
        preview_xpath = '//div[@attr-field-id="主图"]//picture'
        reveal_xpath = (
            '//div[@attr-field-id="主图"]//div[@role="button"][.//picture]'
        )
        delete_xpath = (
            '//div[contains(@data-b-relation-ship,"主图")]'
            '//div[(contains(@class,"upload_actionAfter") '
            'or contains(@class,"actionAfter")) and normalize-space(.)="删除"]'
            ' | //div[@attr-field-id="主图"]'
            '//div[contains(@class,"actionAfter") and normalize-space(.)="删除"]'
            ' | //div[@attr-field-id="主图"]//*[self::button or @role="button"]['
            'contains(@aria-label,"删除") or contains(@title,"删除") '
            'or normalize-space(.)="删除"]'
            ' | //div[@attr-field-id="主图"]//*[name()="use" and '
            '(contains(@href,"icon-shanchu") or contains(@href,"delete") '
            'or contains(@*[local-name()="href"],"icon-shanchu") '
            'or contains(@*[local-name()="href"],"delete"))]'
            '/ancestor::*[self::button or @role="button" '
            'or contains(@class,"actionAfter")][1]'
        )
        return self._delete_existing_images(
            "主图", preview_xpath, delete_xpath, reveal_xpath=reveal_xpath
        )

    def _delete_existing_detail_images(self):
        preview_xpath = (
            '//div[@attr-field-id="商品详情"]'
            '//div[contains(@class,"styles_previewInstanceImgSortableItem")][.//img]'
        )
        delete_xpath = (
            '//div[@attr-field-id="商品详情"]'
            '//div[contains(@class,"styles_previewInstanceImgSortableItem")]'
            '//i[contains(@class,"styles_iconDelete")]'
        )
        return self._delete_existing_images("详情图", preview_xpath, delete_xpath)

    def _wait_for_detail_image_count(self, expected_count, timeout=15):
        if expected_count <= 0:
            return True
        preview_xpath = (
            '//div[@attr-field-id="商品详情"]'
            '//div[contains(@class,"styles_previewInstanceImgSortableItem")][.//img]'
        )
        wait_time = 0
        while wait_time <= timeout:
            detail_count = len(self.browser.find_elements(By.XPATH, preview_xpath))
            if detail_count >= expected_count:
                return True
            time.sleep(1)
            wait_time += 1
        return self.set_error("商品提交失败,详情图数量未同步")

    def try_click(self, xpath, timeout=10):
        try_count = 0
        while try_count <= 3:
            if self.driver.safe_click(xpath, timeout):
                self.wait_after_ui_action()
                return True
            self.close_modal()
            time.sleep(1)
            try_count += 1
        return False

    def _get_input_element(self, xpath, label, timeout=10):
        element = self.driver.find_element(xpath)
        if element:
            return element
        element = self.wait_for_xpath(xpath, timeout)
        if element:
            return element
        self.set_error(f"商品提交失败,{label}不存在")
        return None

    def clear_and_type(self, xpath, value, label, timeout=10):
        element = self._get_input_element(xpath, label, timeout)
        if not element:
            return False
        try:
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center', behavior: 'smooth', inline: 'center'});",
                element,
            )
            try:
                element.clear()
            except Exception:
                pass
            self.browser.execute_script("arguments[0].value = '';", element)
            element.send_keys(Keys.CONTROL, "a")
            element.send_keys(Keys.DELETE)
            element.send_keys(str(value))
            self.wait_after_ui_action()
            return True
        except Exception as e:
            return self.set_error(f"商品提交失败,{label}填写失败: {e}")

    def read_required_text(self, xpath, label, timeout=10):
        element = self.wait_for_xpath(xpath, timeout)
        if not element:
            self.set_error(f"商品提交失败,{label}不存在")
            return None
        text = self._clean_text(element.text)
        if not text:
            self.set_error(f"商品提交失败,{label}为空")
            return None
        return text

    def read_required_value(self, xpath, label, timeout=10):
        element = self.wait_for_xpath(xpath, timeout)
        if not element:
            self.set_error(f"商品提交失败,{label}不存在")
            return None
        value = self._clean_text(element.get_attribute("value"))
        if not value:
            self.set_error(f"商品提交失败,{label}为空")
            return None
        return value

    def close_modal(self):
        for xpath in [
            '//div[@class="auxo-modal-content"]//button[@class="auxo-modal-close"]',
            '//div[@class="ecom-guide-normal-actions"]//button',
            '//div[contains(@class,"index_bg")]//div[contains(@class,"index_union")]',
        ]:
            try:
                self.browser.find_element(By.XPATH, xpath).click()
            except NoSuchElementException:
                continue
            except Exception:
                continue

    def start(self):
        dfs = None
        pending_write_count = 0
        try:
            dfs = base.readFiles(self.excel_file)
            if "结果" not in dfs.columns:
                dfs["结果"] = ""

            self.browser.get("https://fxg.jinritemai.com/ffa/mshop/homepage/index")
            cache_name = getattr(self, "profile_dir", None) or "User Data"
            shop_label = getattr(self, "shop_name", "") or "默认"

            account = getattr(self, "shop_account", None)
            login_state = "password" if account and account.login_method == "PASSWORD" else self._detect_login_or_home(30)
            if login_state == "password":
                try:
                    ensure_account_login(
                        self.browser, account, target_shop=self.shop_name,
                        timeout=self.wait_login_seconds, home_xpath=HOME_READY_XPATH,
                        submit_xpath=LOGIN_BUTTON_XPATH, log=self.log_step,
                    )
                except LoginError as error:
                    self.error_code = error.code
                    self.set_error(str(error))
                    return
                logged_in = True
            elif login_state == "login":
                self._ensure_login_agreement_checked()

                if getattr(self, "otp_client", None) and getattr(self, "login_mobile", ""):
                    if not self._complete_otp_login(cache_name):
                        return
                else:
                    self.log_step(
                        "等待人工登录",
                        f"未配置 loginPhone，请手动完成登录，缓存={cache_name}",
                    )

                logged_in = self.driver.wait_for_element(
                    HOME_READY_XPATH, self.wait_login_seconds
                )
                if logged_in:
                    self.log_step("验证码登录完成", f"店铺={shop_label} 缓存={cache_name}")
            elif login_state == "home":
                logged_in = True
                self.log_step("复用登录态", f"店铺={shop_label} 缓存={cache_name}")
            else:
                logged_in = self.driver.wait_for_element(
                    HOME_READY_XPATH, self.wait_login_seconds
                )
                if logged_in:
                    self.log_step("后台首页已加载", f"店铺={shop_label} 缓存={cache_name}")

            if not logged_in:
                self.error_code = "LOGIN_TIMEOUT"
                self.set_error("等待抖店后台登录超时")
                return

            try:
                # 注入共享 client：禁售校验与控价查的是同一份店铺配置，
                # 共用实例后整轮上架只查一次（不注入则两条链路各查一次）
                self.banned_preflight = make_preflight(
                    self.browser, "douyin", timeout=600, client=get_shared_client())
                actual_shop = normalize_shop_name(self.banned_preflight.shop_name)
                target_shop = normalize_shop_name(getattr(self, "shop_name", ""))

                result_writer = getattr(self, "result_writer", None)
                if result_writer is not None and hasattr(result_writer, "set_context"):
                    result_writer.set_context(pageShopName=actual_shop)

                self.log_step("登录店铺已确认", actual_shop)

                if target_shop and target_shop != actual_shop:
                    self.error_code = "SHOP_MISMATCH"
                    self.error_message = (
                        f"店铺不一致，禁止继续：平台参数={target_shop}，"
                        f"页面实际={actual_shop}，缓存={cache_name}"
                    )
                    self.log_step("店铺不一致", self.error_message)
                    return
            except Exception as exc:
                self.error_message = f"禁售校验失败，禁止上架：无法读取店铺名称: {exc}"
                self.log_step("前置校验失败", self.error_message)
                return



            if not self.prepare_platform_page():
                print(self.error_message or "抖音标品页初始化失败")
                return

            for idx, row in dfs.iterrows():
                started = time.monotonic()
                try:
                    if self._has_result(row["结果"]):
                        continue

                    decision = self.banned_preflight.check(
                        product_code_from_row(row, "产品ID")
                    )
                    if not decision.allowed:
                        dfs.at[idx, "结果"] = decision.message
                        self.log_step("商品禁售前置拦截", decision.message)
                        self._record(row, idx, "BLOCKED", "BANNED_BLOCKED",
                                     decision.message, started=started)
                        pending_write_count += 1
                        continue


                    passed, msg = check_one_product(
                        row,
                        platform="douyin",
                        shop_name=self.banned_preflight.shop_name,
                        channel_code=None
                    )

                    if not passed:
                        dfs.at[idx, "结果"] = msg
                        self.save_results(dfs)
                        self._record(row, idx, "BLOCKED", "PRICE_BLOCKED",
                                     msg, started=started)
                        continue

                    self.error_message = ""
                    self.current_item_summary = self._format_item_summary(row)
                    packing = (
                        self._clean_text(row["规格"]) if "规格" in dfs.columns else ""
                    )
                    self.log_step("开始处理商品")

                    result = self.process_single_product(
                        self._clean_text(row["SPU"]),
                        self._clean_text(row["产品ID"]),
                        self._clean_text(row["价格"]),
                        packing,
                    )
                    if result:
                        dfs.at[idx, "结果"] = "商品提交成功"
                    else:
                        dfs.at[idx, "结果"] = (
                            self.error_message or "商品提交失败,未知错误"
                        )

                    self.log_step("处理结果", dfs.at[idx, "结果"])
                    self._record(row, idx,
                                 "SUCCEEDED" if result else "FAILED",
                                 None if result else "PROCESS_FAILED",
                                 dfs.at[idx, "结果"], started=started)
                    pending_write_count += 1
                except Exception as e:
                    error_message = f"商品提交失败,系统错误: {e}"
                    self.error_message = error_message
                    dfs.at[idx, "结果"] = error_message
                    self.log_step("处理结果", error_message)
                    self._record(row, idx, "FAILED", "PROCESS_FAILED",
                                 error_message, started=started)
                    pending_write_count += 1
                finally:
                    if len(self.browser.window_handles) > 1 and self.browser.current_window_handle != self.browser.window_handles[0]:
                        self.browser.close()
                        self.browser.switch_to.window(self.browser.window_handles[0])
                if pending_write_count >= WRITE_BATCH_SIZE:
                    self.save_results(dfs)
                    pending_write_count = 0

        finally:
            if dfs is not None and pending_write_count > 0:
                try:
                    self.save_results(dfs)
                    pending_write_count = 0
                except Exception as exc:
                    print(f"[抖音] 停止时保存结果失败: {exc}")
            if self.browser and not self._browser_quit:
                self.browser.quit()
                self._browser_quit = True

    def prepare_platform_page(self):
        self.browser.get(
            "https://fxg.jinritemai.com/ffa/g/spu-record?type=create&btm_ppre=a0.b0.c0.d0&btm_pre=a0.b0.c0.d0"
        )
        if not self.wait_for_xpath('//div[@id="rc-tabs-0-tab-platform"]', 30):
            return self.set_error("商品提交失败,平台标品页未打开")
        self.log_step("进入平台标品页")
        if not self.try_click('//div[@id="rc-tabs-0-tab-platform"]'):
            return self.set_error("商品提交失败,无法切换到平台标品页签")
        self.log_step("筛选处理状态", "已上线")
        if not self.try_click(
            '//div[@data-btm="c74711" and @style="display: block;"]//div[.="处理状态"]/parent::*//div[@class="ecom-g-select-selector"]'
        ):
            return self.set_error("商品提交失败,无法打开处理状态筛选")
        if not self.wait_for_xpath(
            '//div[@class="rc-virtual-list"]//div[@label="已上线"]', 10
        ):
            return self.set_error("商品提交失败,未找到已上线状态选项")
        if not self.try_click('//div[@class="rc-virtual-list"]//div[@label="已上线"]'):
            return self.set_error("商品提交失败,无法选择已上线状态")
        return True

    def process_single_product(self, spu, product_id, price, packing):
        try:
            self.error_message = ""
            search_input_xpath = (
                '//div[@data-btm="c74711" and @style="display: block;"]'
                '//span[@class="ecom-g-sp-input"]/input'
            )
            if not self.wait_for_xpath(search_input_xpath, 10):
                return self.set_error("商品提交失败,标品搜索框不存在")
            self.log_step("查找标品", spu)
            if not self.clear_and_type(search_input_xpath, spu, "标品搜索框"):
                return False
            if not self.try_click(
                '//div[@data-btm="c74711" and @style="display: block;"]//button[.="查询"]'
            ):
                return self.set_error("商品提交失败,标品查询失败")

            self.log_step("读取商品资料", product_id)
            product = service.getProduct(product_id)
            if not isinstance(product, dict):
                return self.set_error("商品提交失败,未获取到商品资料")
            images = product.get("images")
            handbook = product.get("product") or {}
            if not images or not handbook:
                return self.set_error("商品提交失败,商品资料不完整")

            packing_value = packing or self._clean_text(handbook.get("packing"))
            row_xpath = (
                '//div[@data-btm="c74711" and @style="display: block;"]'
                f'//tbody[@class="ecom-g-table-tbody"]//td[contains(.,"{spu}")]'
            )
            if not self.wait_for_xpath(row_xpath, 10):
                return self.set_error("商品提交失败,未找到上线标品")

            eles = self.browser.find_elements(By.XPATH, row_xpath)
            if len(eles) > 1:
                return self.set_error("商品提交失败,条码对应多个标品")

            self.log_step("校验标品", f"SPU={spu} | 规格={packing_value}")
            publish_xpath = (
                '//div[@data-btm="c74711" and @style="display: block;"]'
                '//tbody[@class="ecom-g-table-tbody"]/tr[1]//span[.="发布商品"]/a'
            )
            handles = list(self.browser.window_handles)
            if not self.try_click(publish_xpath):
                return self.set_error("商品提交失败,无法打开发布商品页")

            self.log_step("打开发布商品页")
            self.wait.until(lambda d: len(d.window_handles) > len(handles))
            self.browser.switch_to.window(self.browser.window_handles[-1])
            if not self.wait_for_xpath("//body", 10):
                return self.set_error("商品提交失败,商品详情页未打开")
            item_images = base.getItemImages(
                images, handbook.get("isRX", False)
            )
            return self.detail(product_id, item_images, price,is_rx=handbook.get("isRX", False))
        except Exception as e:
            self.log_step("异常", str(e))
            return self.set_error(f"商品提交失败,系统错误: {e}")


    def fill_short_title_keyword(self, product_id, is_rx):
        """OTC 商品把官网关键词(productTag)写入「导购短标题」；处方药不同步。

        该字段非必填：字段不存在、取数为空、回填异常都只告警，不阻断上架。
        """
        if is_rx:
            self.log_step("同步官网关键词", "处方药不同步")
            return True

        keyword_input = self.wait_for_xpath(SHORT_TITLE_KEYWORD_XPATH, 5)
        if not keyword_input:
            self.log_step("同步官网关键词", "页面无导购短标题字段，跳过")
            return True

        tag = service.get_product_tag(product_id)
        if not tag:
            self.log_step("同步官网关键词", "未获取到商品关键词，跳过")
            return True

        tag = base.truncate_to_width(tag, SHORT_TITLE_MAX_LENGTH)
        self.log_step("同步官网关键词", tag)
        try:
            keyword_input.clear()
            keyword_input.send_keys(tag)
            self.wait_after_ui_action()
        except Exception as e:
            self.log_step("同步官网关键词失败", str(e))
        return True


    def detail(self, product_id, item_imgs, price,is_rx=False):
        self.browser.execute_script("window.onbeforeunload = null;")
        self.close_modal()
        self.wait_after_ui_action()

        brand = self.read_required_text(
            '//div[@attr-field-id="类目属性"]//div[@attr-field-id="品牌"]//span[@class="ecom-g-select-selection-item"]',
            "品牌",
        )
        if brand is None:
            return False
        common_title = self.read_required_value(
            '//div[@attr-field-id="类目属性"]//div[@attr-field-id="药品通用名"]//input',
            "药品通用名",
        )
        if common_title is None:
            return False
        packing = self.read_required_value(
            '//div[@attr-field-id="类目属性"]//div[@attr-field-id="规格"]//input',
            "规格",
        )
        if packing is None:
            return False

        title = f"{brand}{common_title}{packing}"
        self.log_step("填写商品标题", title)
        if not self.clear_and_type(
            '//div[@attr-field-id="商品标题"]//input', title, "商品标题"
        ):
            return False

        self.log_step("同步官网关键词")
        self.fill_short_title_keyword(product_id, is_rx)

        self.log_step("上传商品主图")
        if not self.upload_imgs(product_id, item_imgs):
            return False

        self.log_step("填写价格库存")
        if not self.price_item(product_id, price, 0):
            return False

        self.log_step("选择运费和售后")
        if not self.delivery():
            return False

        self.log_step("提交商品")
        return self.submit_product()

    def upload_imgs(self, product_id, item_imgs):
        upload_candidates = [
            img_url for img_url in (item_imgs or []) if self._has_result(img_url)
        ]
        if not upload_candidates:
            return self.set_error("商品提交失败,缺少商品主图")

        picture_xpath = '//div[@attr-field-id="主图"]//picture'
        existing_main_count = len(self.browser.find_elements(By.XPATH, picture_xpath))
        replace_existing = len(upload_candidates) >= MIN_MAIN_IMAGE_COUNT

        if replace_existing:
            upload_images = upload_candidates[:MAX_MAIN_IMAGE_COUNT]
            if len(upload_candidates) > MAX_MAIN_IMAGE_COUNT:
                self.log_step(
                    "上传商品主图",
                    f"主图最多{MAX_MAIN_IMAGE_COUNT}张,跳过多余{len(upload_candidates) - MAX_MAIN_IMAGE_COUNT}张",
                )
            if not self._delete_existing_main_images():
                return False
        else:
            total_count = existing_main_count + len(upload_candidates)
            if total_count < MIN_MAIN_IMAGE_COUNT:
                return self.set_error("商品提交失败,主图数量不足3张")

            available_slots = max(0, MAX_MAIN_IMAGE_COUNT - existing_main_count)
            upload_images = upload_candidates[:available_slots]
            if len(upload_candidates) > available_slots:
                self.log_step(
                    "上传商品主图",
                    f"保留已有主图后最多补{available_slots}张,跳过多余{len(upload_candidates) - available_slots}张",
                )

        if not self._delete_existing_detail_images():
            return False

        eles = self.browser.find_elements(By.XPATH, picture_xpath)
        for idx, img_url in enumerate(upload_images, 1):
            location_image = base.downloadImgByUrl(img_url, f"{product_id}_{idx}.jpg")
            if not self._has_result(location_image):
                return self.set_error("商品提交失败,下载主图失败")

            upload_input = self.wait_for_xpath(
                '//div[@attr-field-id="主图"]//div[contains(@class,"material-upload-button")][1]//input',
                5,
            )
            if not upload_input:
                return self.set_error("商品提交失败,主图上传输入框不存在")

            self.log_step("上传商品主图", f"第{idx}张")
            picture_count_before = len(
                self.browser.find_elements(By.XPATH, picture_xpath)
            )
            try:
                upload_input.send_keys(location_image)
            except Exception as e:
                return self.set_error(f"商品提交失败,主图上传失败: {e}")

            wait_time = 0
            while wait_time <= 15:
                picture_count_after = len(
                    self.browser.find_elements(By.XPATH, picture_xpath)
                )
                if picture_count_after > picture_count_before:
                    break
                if self.wait_for_xpath(
                    '//div[@class="ecom-g-message" and contains(.,"请勿重复上传")]',
                    1,
                ):
                    break
                time.sleep(1)
                wait_time += 1
            else:
                return self.set_error("商品提交失败,主图上传未生效")

            eles = self.browser.find_elements(By.XPATH, picture_xpath)

        if len(eles) < MIN_MAIN_IMAGE_COUNT:
            return self.set_error("商品提交失败,主图数量不足3张")
        if len(eles) > MAX_MAIN_IMAGE_COUNT:
            return self.set_error("商品提交失败,主图数量超过5张")
        main_picture_count = len(eles)
        self.wait_after_ui_action()
        if not self.try_click(
            '//div[@attr-field-id="商品详情"]//button[.="从主图填入"]'
        ):
            return self.set_error("商品提交失败,无法从主图填入详情图")
        if not self._wait_for_detail_image_count(main_picture_count):
            return False
        return True

    def _available_elements(self, xpath, *, editable=False):
        return [
            element
            for element in self.browser.find_elements(By.XPATH, xpath)
            if element.is_displayed()
            and element.is_enabled()
            and (not editable or not element.get_attribute("readonly"))
        ]

    def _single_available_element(self, xpath, *, editable=False):
        try:
            elements = self._available_elements(xpath, editable=editable)
            return elements[0] if len(elements) == 1 else False
        except StaleElementReferenceException:
            return False

    def _one_package_selected(self):
        values = [
            "".join((field.get_attribute("value") or "").split())
            for field in self._available_elements(PACKAGE_VALUE_XPATH)
        ]
        selected = [value for value in values if value]
        return len(selected) == 1 and bool(
            re.fullmatch(r"1(?:\.0+)?(?:[^\d.].*)?", selected[0])
        )

    def prepare_price_sku(self, timeout=10):
        """Only fill the existing package field when no editable price row exists."""
        def initial_state(_browser):
            try:
                prices = self._available_elements(PRICE_INPUT_XPATH, editable=True)
                if prices:
                    return "prices", prices
                fields = self._available_elements(PACKAGE_VALUE_XPATH)
                return ("package", fields) if fields else False
            except StaleElementReferenceException:
                return False

        try:
            state, elements = WebDriverWait(self.browser, timeout).until(initial_state)
        except TimeoutException:
            return self.set_error("商品提交失败,价格输入框不存在")
        if state == "prices":
            if len(elements) != 1:
                return self.set_error("商品提交失败,存在多个价格行，无法确定目标SKU")
            return True

        try:
            selected = [field for field in elements if field.get_attribute("value")]
            if selected and not self._one_package_selected():
                return self.set_error("商品提交失败,已有包装数量不是唯一的1个包装，无法自动修改")
            if not selected:
                if len(elements) != 1:
                    return self.set_error("商品提交失败,存在多个包装数量输入框")
                self.log_step("补填商品规格", "包装数量=1，保留页面已选单位")
                elements[0].click()
                try:
                    quantity = WebDriverWait(self.browser, timeout).until(
                        lambda _: self._single_available_element(
                            PACKAGE_QUANTITY_XPATH, editable=True
                        )
                    )
                except TimeoutException:
                    return self.set_error("商品提交失败,包装数量输入框不存在或不可编辑")
                quantity.clear()
                quantity.send_keys(Keys.CONTROL, "a")
                quantity.send_keys(Keys.DELETE)
                quantity.send_keys("1")
                quantity.send_keys(Keys.TAB)
                headings = self._available_elements(
                    PRICE_SECTION_XPATH
                    + '//*[normalize-space(.)="价格库存" '
                    'or normalize-space(.)="价格与库存" '
                    'or normalize-space(.)="*价格与库存"]'
                )
                if not headings:
                    return self.set_error("商品提交失败,无法提交包装数量")
                headings[0].click()
        except StaleElementReferenceException:
            return self.set_error("商品提交失败,包装数量控件已更新，请重试")
        except Exception as exc:
            return self.set_error(f"商品提交失败,包装数量填写失败: {exc}")

        def committed_state(_browser):
            try:
                prices = self._available_elements(PRICE_INPUT_XPATH, editable=True)
                if len(prices) > 1:
                    return "multiple"
                if len(prices) == 1 and self._one_package_selected():
                    return "ready"
                return False
            except StaleElementReferenceException:
                return False

        try:
            state = WebDriverWait(self.browser, timeout).until(committed_state)
        except TimeoutException:
            return self.set_error("商品提交失败,包装数量未提交或未生成价格行")
        if state == "multiple":
            return self.set_error("商品提交失败,存在多个价格行，无法确定目标SKU")
        self.log_step("商品规格已就绪", "已生成一个可编辑价格行")
        return True

    def price_item(self, product_id, price, stock):
        try:
            move_ele = self.browser.find_element(
                By.XPATH, PRICE_SECTION_XPATH
            )
            self.browser.execute_script(
                'arguments[0].scrollIntoView({block: "center", behavior: "smooth", inline: "center"});',
                move_ele,
            )
        except Exception:
            return self.set_error("商品提交失败,价格库存区域不存在")

        if not self.prepare_price_sku():
            return False
        if not self.clear_and_type(
            PRICE_INPUT_XPATH,
            price,
            "价格输入框",
        ):
            return False
        if not self.clear_and_type(
            '//div[@attr-field-id="价格与库存"]//td[contains(@class,"attr-column-field_code")]//input',
            product_id,
            "商家编码输入框",
        ):
            return False
        if not self.clear_and_type(
            '//div[@attr-field-id="价格与库存"]//td[contains(@class,"attr-column-field_stock_info")]//input',
            stock,
            "库存输入框",
        ):
            return False
        return True

    def delivery(self):
        try:
            move_ele = self.browser.find_element(
                By.XPATH, '//div[@attr-field-id="商品状态"]'
            )
            self.browser.execute_script(
                'arguments[0].scrollIntoView({block: "center", behavior: "smooth", inline: "center"});',
                move_ele,
            )
        except Exception:
            return self.set_error("商品提交失败,商品状态区域不存在")

        if not self.try_click(
            '//div[@attr-field-id="运费模板"]//div[@class="ecom-g-select-selector"]'
        ):
            return self.set_error("商品提交失败,无法打开运费模板")
        if not self.try_click('//div[@title="满19元包邮"]'):
            return self.set_error("商品提交失败,无法选择运费模板")

        policy_selector_xpath = (
            '//div[@attr-field-id="售后政策"]//div[@class="ecom-g-select-selector"]'
        )
        policy_selector = self.wait_for_xpath(policy_selector_xpath, 10)
        if not policy_selector:
            return self.set_error("商品提交失败,售后政策不存在")
        delivery_policy = self._clean_text(policy_selector.text)
        if delivery_policy != "不支持7天无理由退货":
            if not self.try_click(policy_selector_xpath):
                return self.set_error("商品提交失败,无法打开售后政策")
            if not self.wait_for_xpath('//div[@title="不支持7天无理由退货"]', 10):
                return self.set_error("商品提交失败,未找到售后政策选项")
            if not self.try_click('//div[@title="不支持7天无理由退货"]'):
                return self.set_error("商品提交失败,无法选择售后政策")
        return True

    def _find_ai_material_tool_root(self):
        for element in self.browser.find_elements(
            By.XPATH, AI_MATERIAL_TOOL_ROOT_XPATH
        ):
            try:
                if element.is_displayed():
                    return element
            except Exception:
                continue
        return None

    def _ai_material_tool_visible(self):
        return self._find_ai_material_tool_root() is not None

    def _wait_for_ai_material_button(self, label, timeout):
        button_xpath = (
            f'.//button[normalize-space()="{label}" '
            f'or .//span[normalize-space()="{label}"]]'
        )

        def find_button(_browser):
            root = self._find_ai_material_tool_root()
            if root is None:
                return False
            for button in root.find_elements(By.XPATH, button_xpath):
                try:
                    if button.is_displayed() and button.is_enabled():
                        return button
                except Exception:
                    continue
            return False

        try:
            return WebDriverWait(self.browser, timeout).until(find_button)
        except TimeoutException:
            return None

    def _handle_ai_material_tool(self):
        apply_button = self._wait_for_ai_material_button("应用", 5)
        if not apply_button:
            return self.set_error("商品提交失败,AI素材工具应用按钮不存在")
        self.log_step("调整主图比例", "应用1:1调整")
        if not self._click_with_script(apply_button):
            return self.set_error("商品提交失败,AI素材工具应用失败")
        self.wait_after_ui_action()

        upload_button = self._wait_for_ai_material_button("上传", 10)
        if not upload_button:
            return self.set_error("商品提交失败,AI素材工具上传按钮不存在")
        self.log_step("调整主图比例", "上传调整结果")
        if not self._click_with_script(upload_button):
            return self.set_error("商品提交失败,AI素材工具上传失败")

        for _ in range(30):
            if not self._ai_material_tool_visible():
                self.wait_after_ui_action()
                return True
            time.sleep(1)
        return self.set_error("商品提交失败,AI素材工具上传后未关闭")

    def submit_product(self):
        submit_xpath = (
            '//div[contains(@class,"footer")]//button[.="发布商品"]'
        )
        success_xpath = (
            '//div[contains(@class,"style_title") and contains(.,"商品提交成功")]'
        )
        publish_error_xpath = '//div[contains(@class,"index_publishErrorTextBottom")]'
        form_error_xpath = '//div[contains(@class,"style_errorInfo")]'

        for submit_attempt in range(1, 4):
            if not self.try_click(submit_xpath):
                return self.set_error("商品提交失败,无法点击发布商品")

            adjusted_image = False
            wait_time = 0
            while wait_time <= 30:
                if self.wait_for_xpath(success_xpath, 1):
                    return True

                # 长宽比校验会在表单之上打开图片编辑弹窗，先处理弹窗，
                # 再读取弹窗后面的表单错误，避免把可自动修复的问题直接判为失败。
                if self._ai_material_tool_visible():
                    if not self._handle_ai_material_tool():
                        return False
                    if self.wait_for_xpath(success_xpath, 3):
                        return True
                    adjusted_image = True
                    break

                publish_error = self.wait_for_xpath(publish_error_xpath, 1)
                if publish_error:
                    error_text = self._clean_text(publish_error.text)
                    if error_text:
                        return self.set_error(f"商品提交失败,{error_text}")
                    return self.set_error("商品提交失败,标品部分必填属性缺失")

                form_error = self.wait_for_xpath(form_error_xpath, 1)
                if form_error:
                    error_text = self._clean_text(form_error.text)
                    if error_text:
                        return self.set_error(f"商品提交失败,{error_text}")

                time.sleep(1)
                wait_time += 1

            if not adjusted_image:
                return self.set_error("商品提交失败,未收到提交通知")
            if submit_attempt < 3:
                self.log_step("重新提交商品", f"第{submit_attempt + 1}次")

        return self.set_error("商品提交失败,主图比例调整后仍无法提交")



import os
import re
import sys
import time
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

# get_shared_client：与控价链路共用同一个店铺配置 client，避免重复查询
from common.service.price_precheck import check_one_product, get_shared_client

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)

from common.service import service
from common.service.banned_channel import make_preflight, product_code_from_row
from common.utils import base
from common.utils.driver import Driver, sincerely_detection, set_page_zoom, undriver_detection


MAX_IMAGE_UPLOAD_COUNT = 9

# 快手「商品短标题」输入框（基础信息模块内，placeholder：支持2-10个字（4-20个字符））
SHORT_TITLE_KEYWORD_XPATH = (
    '//div[contains(@class,"ShortTitle-inputWrap")]//input[@type="text"]'
)
# 快手短标题上限：10 个字 = 20 显示宽度（CJK 计 2）
SHORT_TITLE_MAX_WIDTH = 20


class KuaishouSaleSelenium:
    def __init__(self, result_writer=None) -> None:
        self.browser = undriver_detection()
        self.driver = Driver(self.browser)
        self.excel = os.path.join(os.getcwd(), "data", "kuaishou.xlsx")
        self.wait_login_seconds = 300
        self.error_message = ""
        self._browser_quit = False
        self.current_item_summary = ""
        self.banned_preflight = None
        self.result_writer = result_writer

    def save_results(self, df):
        base.writeFiles(self.excel, df)

    def _record(self, row, index, status, error_code=None, message=None, started=None):
        if self.result_writer is None:
            return
        try:
            product_id = str(product_code_from_row(row, "商品ID"))
        except Exception:
            product_id = self._clean_text_value(row.get("商品ID", "")) if hasattr(row, "get") else ""
        duration_ms = round((time.monotonic() - started) * 1000) if started is not None else 0
        self.result_writer.record(product_id, int(index) + 1, status,
                                  error_code=error_code, message=message,
                                  duration_ms=duration_ms)

    @staticmethod
    def _has_result(value):
        return value is not None and str(value) not in ("", "nan")

    @staticmethod
    def _collect_indexed_values(row, base_name):
        values = []
        index = 0
        while True:
            column = base_name if index == 0 else f"{base_name}.{index}"
            if column not in row.index:
                break
            value = row[column]
            if value is not None and str(value) not in ("", "nan"):
                values.append(str(value))
            index += 1
        return values

    @staticmethod
    def _extract_package_quantity(package_type):
        match = re.search(r"\d+(?:\.\d+)?", str(package_type))
        return match.group(0) if match else str(package_type)

    @staticmethod
    def _normalize_package_label(package_type):
        text = str(package_type).strip()
        if text.endswith("装"):
            text = text[:-1]
        if text and text[-1].isdigit():
            text = f"{text}盒"
        return text

    @staticmethod
    def _format_item_summary(row):
        return " | ".join(
            [
                f"商品ID={row.get('商品ID', '')}",
                f"品牌={row.get('品牌', '')}",
                f"规格={row.get('商品规格', '')}",
                f"批准文号={row.get('批准文号', '')}",
            ]
        )

    def wait_for_element(self, xpath, timeout=10):
        return self.driver.wait_for_element(xpath, timeout)

    def log_step(self, stage, detail=""):
        message = f"[快手] {stage}"
        item_summary = getattr(self, "current_item_summary", "")
        if item_summary:
            message = f"{message}: {item_summary}"
        if detail:
            message = f"{message} | {detail}"
        print(message)

    def set_error(self, message):
        self.error_message = message
        return False

    def wait_after_ui_action(self):
        base.wait_random_time(2, 3)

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

    def safe_type(self, xpath, value, timeout=10):
        if self.driver.safe_type(xpath, value, timeout=timeout):
            self.wait_after_ui_action()
            return True
        return False

    def read_text(self, xpath, timeout=10):
        element = self.wait_for_element(xpath, timeout)
        return element.text if element else ""

    def clear_input(self, xpath, timeout=10):
        from selenium.common.exceptions import StaleElementReferenceException

        for _ in range(3):
            element = self.wait_for_element(xpath, timeout)
            if not element:
                return False
            try:
                element.clear()
            except StaleElementReferenceException:
                time.sleep(0.5)
                continue
            except Exception:
                pass
            try:
                self.browser.execute_script("arguments[0].value = '';", element)
            except StaleElementReferenceException:
                time.sleep(0.5)
                continue
            except Exception:
                pass
            self.wait_after_ui_action()
            return True
        return False

    @staticmethod
    def _clean_text_value(value):
        text = str(value).strip()
        if not text or text.lower() == "nan":
            return ""
        return text

    def get_select_value_by_label(self, label):
        base_xpath = f'//label[text()="{label}"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]'
        input_xpath = f'{base_xpath}//input[@type="text" or @type="search"]'
        element = self.wait_for_element(input_xpath, 3)
        if element:
            value = (element.get_attribute("value") or "").strip()
            if value:
                return value
        selected_item_xpath = f'{base_xpath}//span[contains(@class,"kwaishop-goods-nexus-pc-select-selection-item")]'
        selected_item = self.wait_for_element(selected_item_xpath, 3)
        if not selected_item:
            return ""
        return (selected_item.get_attribute("title") or "").strip() or (
            selected_item.text or ""
        ).strip()

    def switch_to_latest_window(self, current_handles=None, timeout=10):
        current_handles = current_handles or self.browser.window_handles
        WebDriverWait(self.browser, timeout).until(
            lambda d: len(d.window_handles) > len(current_handles)
        )
        self.browser.switch_to.window(self.browser.window_handles[-1])

    def start(self):
        try:
            df = base.readFiles(self.excel)
            self.error_message = ""
            if "结果" not in df.columns:
                df["结果"] = ""
            self.error_message = ""
            # The shop header is rendered on the seller home, not the standard
            # product page used by the existing shelving flow.
            self.browser.get("https://syt.kwaixiaodian.com/zones/home")
            # 统一缩放到 90%：不同机器的分辨率/系统缩放不一致，放大时虚拟列表渲染不足
            set_page_zoom(self.browser, 90, log=self.log_step)
            if not self.wait_for_element('//div[@id="DropDownContainer"]', self.wait_login_seconds):
                self.set_error("请先登录快手小店后台")
                print(self.error_message)
                return
            try:
                # 注入共享 client：禁售校验与控价查的是同一份店铺配置，
                # 共用实例后整轮上架只查一次（不注入则两条链路各查一次）
                self.banned_preflight = make_preflight(
                    self.browser, "ks", timeout=600, client=get_shared_client())
                self.log_step("登录店铺已确认", self.banned_preflight.shop_name)
            except Exception as exc:
                self.error_message = f"禁售校验失败，禁止上架：无法读取店铺名称: {exc}"
                self.log_step("前置校验失败", self.error_message)
                self.set_error(self.error_message)
                return



            self.browser.get("https://s.kwaixiaodian.com/zone/standard/manage-spu-list")
            # 缩放按域名记忆，syt 与 s 是两个域名，商品管理页要再设置一次
            set_page_zoom(self.browser, 90, log=self.log_step)
            if not self.wait_for_element(
                '//div[@class="kwaishop-tianhe-standard-pc-tabs-content-holder"]', 120
            ):
                self.set_error("快手商品管理页未打开或登录状态失效")
                print(self.error_message)
                return

            for index, row in df.iterrows():
                if self._has_result(row["结果"]):
                    if self.result_writer is not None:
                        self.result_writer.skip()
                    continue
                started = time.monotonic()
                try:
                    decision = self.banned_preflight.check(
                        product_code_from_row(row, "商品ID")
                    )
                    if not decision.allowed:
                        df.at[index, "结果"] = decision.message
                        self.log_step("商品禁售前置拦截", decision.message)
                        self.save_results(df)
                        self._record(row, index, "BLOCKED", "BANNED_BLOCKED",
                                     decision.message, started=started)
                        continue


                    passed, msg = check_one_product(
                        row,
                        platform="ks",
                        shop_name=self.banned_preflight.shop_name,
                        channel_code=None
                    )

                    if not passed:
                        df.at[index, "结果"] = msg
                        self.save_results(df)
                        self._record(row, index, "BLOCKED", "PRICE_BLOCKED",
                                     msg, started=started)
                        continue

                    self.error_message = ""
                    time.sleep(2)
                    self.current_item_summary = self._format_item_summary(row)
                    brand = row["品牌"] if "品牌" in df.columns else ""
                    packing = row["商品规格"] if "商品规格" in df.columns else ""
                    approval_number = (
                        row["批准文号"] if "批准文号" in df.columns else ""
                    )
                    self.log_step("开始处理商品")
                    result = self.shelve(
                        row, row["商品ID"], row["价格"], brand, packing, approval_number
                    )
                    df.at[index, "结果"] = "上传成功" if result else self.error_message
                    self.log_step("处理结果", df.at[index, "结果"])
                    self.save_results(df)
                    self._record(row, index,
                                 "SUCCEEDED" if result else "FAILED",
                                 None if result else "PROCESS_FAILED",
                                 df.at[index, "结果"], started=started)
                except Exception as e:
                    error_message = f"上传失败,系统错误: {str(e)}"
                    self.error_message = error_message
                    df.at[index, "结果"] = error_message
                    self.log_step("处理结果", error_message)
                    self.save_results(df)
                    self._record(row, index, "FAILED", "PROCESS_FAILED",
                                 error_message, started=started)
        finally:
            if self.browser and not self._browser_quit:
                self.browser.quit()
                self._browser_quit = True

    def find_target_result_row(self, approval_number):
        rows = self.browser.find_elements(
            By.XPATH,
            '//tbody[@class="kwaishop-tianhe-standard-pc-table-tbody"]/tr',
        )
        for row in rows:
            try:
                first_column_text = row.find_element(By.XPATH, "./td[1]").text
            except Exception:
                continue
            if approval_number in first_column_text:
                return row
        return None

    def detect_flow_type_from_result_row(self, target_row):
        try:
            category_text = target_row.find_element(By.XPATH, "./td[2]").text.strip()
        except Exception:
            self.set_error("上传失败,无法识别类目名称")
            return None
        if not category_text:
            self.set_error("上传失败,无法识别类目名称")
            return None
        if "OTC(非处方药)" in category_text:
            return "otc"
        return "rx"

    def shelve(self, row, product_id, price, brand, packing, approval_number):
        self.wait_after_ui_action()
        search_title = f"{approval_number} {brand} {packing}".strip()
        clear_xpath = '//input[@id="standardName"]/following-sibling::span[contains(@class,"kwaishop-tianhe-standard-pc-input-suffix")]//span[@role="button" and contains(@class,"kwaishop-tianhe-standard-pc-input-clear-icon")]'
        if self.driver.doesWebElementExist(clear_xpath):
            self.try_click(clear_xpath)
            time.sleep(1)
        self.log_step("查找标品", search_title)
        self.safe_type('//input[@id="standardName"]', search_title)
        if not self.try_click('//button[contains(.,"查")]'):
            return self.set_error("上传失败,标品查询失败")

        # product = service.getProduct(product_id)
        # images = product["images"]
        # item_imgs = base.getItemImages(images)
        # handbook = product["product"]
        # common_title = handbook["commonTitle"]
        # brand_dealer_name = handbook["brandName"]
        # packing = packing if packing != "" else handbook["packing"]
        # title = packing

        time.sleep(4)
        target_row = self.find_target_result_row(approval_number)
        if not target_row:
            return self.set_error(
                "商品信息匹配不上，抖音标品信息：{}， 健客信息：{}/{}/{}".format(
                    "", brand, packing, approval_number
                )
            )

        flow_type = self.detect_flow_type_from_result_row(target_row)
        if flow_type is None:
            return False

        handles = list(self.browser.window_handles)
        try:
            new_product_button = target_row.find_element(
                By.XPATH, './td[4]//button[.="新建商品"]'
            )
            try:
                new_product_button.click()
            except Exception:
                self.browser.execute_script("arguments[0].click();", new_product_button)
        except Exception:
            return self.set_error("上传失败,无法打开新建商品页面")
        self.wait_after_ui_action()
        if len(self.browser.window_handles) == len(handles):
            return self.set_error("上传失败,无法打开新建商品页面")
        self.log_step("打开新建商品页")
        self.switch_to_latest_window(handles, 10)
        try:
            result = self.detail(row, product_id, price, flow_type)
            if result:
                wait_time = 0
                while True:
                    if "商品上传成功" in self.browser.page_source:
                        break
                    time.sleep(1)
                    wait_time += 1
                    if wait_time > 30:
                        result = self.set_error("上传失败,其余情况")
                        break
            return result
        finally:
            self.browser.close()
            self.browser.switch_to.window(self.browser.window_handles[0])

    def close_modal(self):
        for xpath in [
            '//button[contains(@class,"goods-modal-close")]',
            '//div[contains(@class,"goods-modal-wrap") and not(contains(@style,"display: none"))]//button[contains(@class,"goods-btn")]',
        ]:
            if self.driver.doesWebElementExist(xpath):
                self.driver.safe_click(xpath, 2)
        return True

    def detail(self, row, product_id, price, flow_type):
        time.sleep(2)
        self.browser.execute_script("window.onbeforeunload = null;")
        self.close_modal()
        if self.driver.doesWebElementExist(
            '//div[@role="alert" and @class="goods-form-item-explain-error"]'
        ):
            return self.set_error("上传失败,标品图片格式不正确")

        # self.try_click('//button[contains(@class,"goods-btn-primary")]')
        # if not self.wait_for_element('//div[@class="goods-modal-confirm-body"]', 30):
        #     return "上传失败,其余情况"
        # time.sleep(1)
        # self.try_click(
        #     '//div[@class="goods-modal-confirm-btns"]//button[contains(@class,"goods-btn-primary")]'
        # )
        # self.driver.safe_type('//div[@id="itemRelease_title"]//input', title)
        self.wait_after_ui_action()
        if flow_type == "otc":
            self.log_step("处理OTC首屏")
            result = self.handle_otc_first_page(row, product_id)
        else:
            self.log_step("检查默认图片")
            result = self.upload_imgs()
        if not result:
            return result
        self.wait_after_ui_action()
        self.log_step("进入商品信息页")
        if not self.continue_to_product_info():
            return False
        self.wait_after_ui_action()
        # OTC 商品同步官网搜索关键词到商品短标题（处方药跳过）
        self.fill_short_title_keyword(product_id, flow_type)
        self.log_step("填写必填属性")
        if flow_type == "otc":
            if self.has_otc_title_control():
                if not self.fill_otc_title(row):
                    return False
            if not self.fill_otc_required_attributes(row, product_id):
                return False
        elif not self.fill_required_attributes():
            return False
        self.wait_after_ui_action()
        self.log_step("填写SKU和价格")
        if not self.price_item(row, product_id, price, flow_type):
            return False
        self.wait_after_ui_action()
        if not self.ensure_refund_rule_selected():
            return False
        self.wait_after_ui_action()
        self.log_step("提交审核")
        if not self.submit_for_review():
            return False
        self.wait_after_ui_action()
        if self.driver.doesWebElementExist(
            '//div[contains(@class,"goods-formily-item-error-help")]'
        ):
            return self.set_error("上传失败,标品部分必填属性缺失")
        return True

    def get_default_image_count(self):
        return len(
            self.browser.find_elements(
                By.XPATH,
                '//div[contains(@class,"formItem-pc-item")]//div[contains(@class,"goods-image-uploader")]//div[contains(@class,"replace") and .//span[contains(@class,"MainImage-tag")]]/ancestor::div[contains(@class,"goods-image-uploader")]//img',
            )
        )

    def get_otc_main_image_state(self):
        elements = self.browser.find_elements(
            By.XPATH,
            '//div[contains(@class,"formItem-pc-item")]//div[contains(@class,"goods-image-uploader")]//div[contains(@class,"replace") and .//span[contains(@class,"MainImage-tag")]]/ancestor::div[contains(@class,"goods-image-uploader")]//img',
        )
        state = []
        for element in elements:
            state_value = (element.get_attribute("src") or "").strip()
            if not state_value:
                state_value = (element.get_attribute("outerHTML") or "").strip()
            if state_value:
                state.append(state_value)
        return tuple(state)

    def upload_otc_main_image(self, image_paths):
        if not image_paths:
            return self.set_error("上传失败,缺少商品主图")
        image_paths = list(image_paths)[:MAX_IMAGE_UPLOAD_COUNT]
        control_xpath = '//div[contains(@class,"formItem-pc-item")]//div[contains(@class,"goods-image-uploader")]'
        if not self.wait_for_element(control_xpath, 10):
            return self.set_error("上传失败,OTC主图上传区域不存在")

        preview_xpath = (
            f'{control_xpath}//div[contains(@class,"replace") and .//span[contains(@class,"MainImage-tag")]]'
            '/ancestor::div[contains(@class,"goods-image-uploader")]//img'
        )
        preview_before_state = self.get_otc_main_image_state()

        upload_input_xpath = f'{control_xpath}//input[@type="file" and not(@disabled)]'
        upload_input = self.wait_for_element(upload_input_xpath, 5)
        if not upload_input:
            upload_trigger_xpath = (
                f'{control_xpath}//span[contains(@class,"goods-upload")]'
                f'|{control_xpath}//div[contains(@class,"goods-upload")]'
                f'|{control_xpath}//button[contains(normalize-space(),"上传")]'
            )
            if not self.try_click(upload_trigger_xpath, 5):
                return self.set_error("上传失败,OTC主图上传区域未就绪")
            upload_input = self.wait_for_element(upload_input_xpath, 5)
            if not upload_input:
                return self.set_error("上传失败,OTC主图上传区域未就绪")

        from selenium.common.exceptions import StaleElementReferenceException

        for _ in range(3):
            try:
                upload_input = self.wait_for_element(upload_input_xpath, 5)
                if not upload_input:
                    return self.set_error("上传失败,OTC主图上传区域未就绪")
                upload_input.send_keys("\n".join(image_paths))
                break
            except StaleElementReferenceException:
                time.sleep(0.5)
                continue
            except Exception:
                return self.set_error("上传失败,OTC主图上传失败")
        else:
            return self.set_error("上传失败,OTC主图上传失败")

        timeout = 15
        while timeout > 0:
            preview_after_state = self.get_otc_main_image_state()
            if preview_after_state and (
                not preview_before_state or preview_after_state != preview_before_state
            ):
                return True
            time.sleep(1)
            timeout -= 1
        return self.set_error("上传失败,OTC主图未上传成功")

    def ensure_refund_rule_selected(self):
        selected_xpath = (
            '//span[contains(@class,"formItem-label") and normalize-space()="退货规则"]'
            '/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]'
            '/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]'
            '//span[contains(@class,"kwaishop-goods-nexus-pc-select-selection-item")]//span[contains(@class,"Select-pc-radio-label")]'
        )
        if self.wait_for_element(selected_xpath, 1):
            self.log_step("退货规则", "已有值，跳过")
            return True

        selector_xpath = (
            '//span[contains(@class,"formItem-label") and normalize-space()="退货规则"]'
            '/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]'
            '/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]'
            '//div[contains(@class,"kwaishop-goods-nexus-pc-select-selector")]'
        )
        if not self.try_click(selector_xpath):
            return self.set_error("上传失败,无法选择退货规则")
        self.log_step("退货规则", "未检测到值，自动选择不支持7天无理由退货")
        option_xpath = (
            '//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") '
            'and @title="不支持7天无理由退货"]'
        )
        if not self.wait_for_element(option_xpath, 10):
            return self.set_error("上传失败,未找到退货规则选项")
        if not self.try_click(option_xpath):
            return self.set_error("上传失败,无法选择退货规则")
        return True

    def get_otc_title_control_xpath(self):
        return (
            '//label[normalize-space()="商品标题"]'
            '/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]'
            '/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]'
        )

    def has_otc_title_control(self):
        return bool(self.wait_for_element(self.get_otc_title_control_xpath(), 1))

    def fill_otc_title(self, row):
        specification = self._clean_text_value(row.get("商品规格", ""))
        if not specification:
            return self.set_error("上传失败,商品规格不能为空")
        title_control_xpath = self.get_otc_title_control_xpath()
        prefix_xpath = (
            f'{title_control_xpath}//span[contains(@class,"kwaishop-goods-nexus-pc-input-group-addon")]'
            '//div[contains(@class,"ItemTitle-prefixItem")]'
        )
        title_xpath = f'{title_control_xpath}//input[@type="text"]'

        if self.wait_for_element(prefix_xpath, 1):
            self.log_step("商品标题", "检测到固定前缀，按规格填写")
            title_value = specification
        else:
            brand = self._clean_text_value(row.get("品牌", ""))
            common_name = self._clean_text_value(row.get("通用名", ""))
            if not brand:
                return self.set_error("上传失败,品牌不能为空")
            if not common_name:
                return self.set_error("上传失败,通用名不能为空")
            self.log_step("商品标题", "未检测到固定前缀，按品牌+通用名+规格填写")
            title_value = f"{brand} {common_name} {specification}"

        if not self.clear_input(title_xpath):
            return self.set_error("上传失败,无法清空OTC标题")
        if not self.safe_type(title_xpath, title_value):
            return self.set_error("上传失败,无法填写OTC标题")
        return True

    def fill_short_title_keyword(self, product_id, flow_type):
        """OTC 商品把官网关键词(productTag)写入「商品短标题」；处方药不同步。

        该字段非必填：字段不存在、取数为空、回填异常都只告警，不阻断上架。
        """
        if flow_type != "otc":
            self.log_step("同步官网关键词", "处方药不同步")
            return True
        if not self.wait_for_element(SHORT_TITLE_KEYWORD_XPATH, 5):
            self.log_step("同步官网关键词", "页面无商品短标题字段，跳过")
            return True
        tag = service.get_product_tag(product_id)
        if not tag:
            self.log_step("同步官网关键词", "未获取到商品关键词，跳过")
            return True
        tag = base.truncate_to_width(tag, SHORT_TITLE_MAX_WIDTH)
        self.log_step("同步官网关键词", tag)
        if not self.safe_type(SHORT_TITLE_KEYWORD_XPATH, tag):
            self.log_step("同步官网关键词失败", "短标题写入失败")
        return True

    def handle_otc_first_page(self, row, product_id):
        image_paths = self.get_product_image_paths(product_id)
        if not image_paths:
            return False
        if not self.upload_otc_main_image(image_paths):
            return False
        if self.has_otc_title_control() and not self.fill_otc_title(row):
            return False
        return True

    def get_product_image_paths(self, product_id):
        product = service.getProduct(product_id)
        images = product.get("images") if isinstance(product, dict) else None
        if not images:
            return self.set_error("上传失败,缺少商品图片数据")
        item_images = base.getItemImages(
            images, (product.get("product") or {}).get("isRX", False)
        )
        usable_images = [
            str(image).strip()
            for image in (item_images or [])
            if image is not None and str(image).strip() not in ("", "nan")
        ]
        if not usable_images:
            return self.set_error("上传失败,缺少商品首图链接")
        downloaded_paths = []
        for index, image_url in enumerate(usable_images):
            # 走 OSS 服务端裁剪为 1:1 正方形（m_fill 居中填充后裁切），
            # 不依赖本地 PIL，规避打包环境缺 PIL 导致裁剪失效的问题。
            base_url = image_url.split("?")[0]
            square_url = base_url + "?x-oss-process=image/resize,m_fill,w_800,h_800"
            # 文件名带 _1x1 后缀，规避旧的长方形缓存文件
            image_name = f"{product_id}_otc_{index}_1x1.jpg"
            downloaded_path = base.downloadImgByUrl(square_url, image_name)
            if self._has_result(downloaded_path):
                # 兜底：若服务端未裁剪（非 OSS 域名等），再用本地 PIL 裁一次
                downloaded_path = self._to_square(downloaded_path)
                downloaded_paths.append(downloaded_path)
                if len(downloaded_paths) == MAX_IMAGE_UPLOAD_COUNT:
                    break
        if not downloaded_paths:
            return self.set_error("上传失败,下载商品主图失败")
        return downloaded_paths


    @staticmethod
    def _to_square(path, size=1000):
        """把图片居中裁剪为 size×size 正方形，满足快手主图 1:1 规格（兜底用）。

        已是正方形则直接返回原图（no-op）；PIL 不可用或处理异常时退回原图。
        """
        try:
            from PIL import Image
        except ImportError:
            return path
        try:
            with Image.open(path) as img:
                img = img.convert("RGB")
                w, h = img.size
                if w == h:
                    return path
                side = min(w, h)
                left = (w - side) // 2
                top = (h - side) // 2
                img = img.crop((left, top, left + side, top + side))
                img = img.resize((size, size), Image.LANCZOS)
                img.save(path)
            return path
        except Exception:
            return path


    def get_product_first_image(self, product_id):
        product = service.getProduct(product_id)
        images = product.get("images") if isinstance(product, dict) else None
        if not images:
            return self.set_error("上传失败,缺少商品图片数据")
        item_images = base.getItemImages(
            images, (product.get("product") or {}).get("isRX", False)
        )
        first_image = next(
            (
                str(image).strip()
                for image in (item_images or [])
                if image is not None and str(image).strip() not in ("", "nan")
            ),
            None,
        )
        if not self._has_result(first_image):
            return self.set_error("上传失败,缺少商品首图链接")
        downloaded_path = base.downloadImgByUrl(first_image, f"{product_id}_otc.jpg")
        if not self._has_result(downloaded_path):
            return self.set_error("上传失败,下载商品首图失败")
        return downloaded_path

    def upload_imgs(self):
        default_image_count = 0
        for _ in range(5):
            default_image_count = self.get_default_image_count()
            if default_image_count > 0:
                break
            time.sleep(1)
        if default_image_count == 0:
            return self.set_error("上传失败,默认图片不存在")
        return True

    def upload_single_image_field(self, label, image_path):
        self.log_step("上传图片", f"{label} | 开始准备")
        span_control_xpath = (
            f'//span[contains(@class,"formItem-label") and normalize-space()="{label}"]'
            f'/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]'
            f'/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]'
        )
        label_control_xpath = (
            f'//label[normalize-space()="{label}"]'
            f'/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]'
            f'/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]'
        )
        control_xpath = span_control_xpath
        control_ready = self.wait_for_element(control_xpath, 10)
        if not control_ready:
            control_xpath = label_control_xpath
            control_ready = self.wait_for_element(control_xpath, 10)
        if not control_ready:
            self.log_step("上传图片", f"{label} | 定位失败")
            return self.set_error(f"上传失败,{label}上传区域不存在")
        self.log_step("上传图片", f"{label} | 定位成功")

        preview_xpath = (
            f'{control_xpath}//div[contains(@class,"img-sortList--body")]//img'
        )
        preview_before = self.browser.find_elements(By.XPATH, preview_xpath)
        preview_before_count = len(preview_before)
        preview_before_state = tuple(
            (element.get_attribute("src") or "").strip() for element in preview_before
        )
        uploaded_count_before = self.get_single_image_upload_count(control_xpath)

        upload_input_xpath = f'{control_xpath}//input[@type="file" and not(@disabled)]'
        upload_input = self.wait_for_element(upload_input_xpath, 3)
        if not upload_input:
            upload_trigger_xpath = (
                f'{control_xpath}//span[contains(@class,"goods-upload")]'
                f'|{control_xpath}//div[contains(@class,"goods-upload")]'
                f'|{control_xpath}//button[contains(normalize-space(),"上传")]'
            )
            self.log_step("上传图片", f"{label} | file输入不存在，尝试触发本地上传")
            if not self.try_click(upload_trigger_xpath, 5):
                self.log_step("上传图片", f"{label} | 上传触发失败")
                return self.set_error(f"上传失败,{label}上传区域未就绪")
            local_upload_xpath = f'{control_xpath}//div[contains(@class,"material-icon") and normalize-space()="本地上传"]'
            if self.wait_for_element(local_upload_xpath, 2):
                self.log_step("上传图片", f"{label} | 命中本地上传弹层")
                if not self.try_click(local_upload_xpath, 5):
                    return self.set_error(f"上传失败,{label}上传区域未就绪")
            upload_input = self.wait_for_element(upload_input_xpath, 5)
        if not upload_input:
            self.log_step("上传图片", f"{label} | file输入仍未出现")
            return self.set_error(f"上传失败,{label}上传区域未就绪")
        try:
            self.log_step("上传图片", f"{label} | 开始发送图片路径: {image_path}")
            upload_input.send_keys(image_path)
        except Exception:
            self.log_step("上传图片", f"{label} | 图片路径发送失败: {image_path}")
            return self.set_error(f"上传失败,{label}上传失败")

        timeout = 15
        while timeout > 0:
            uploaded_count_after = self.get_single_image_upload_count(control_xpath)
            if uploaded_count_after > uploaded_count_before:
                self.log_step("上传图片", f"{label} | 上传成功")
                return True
            preview_after = self.browser.find_elements(By.XPATH, preview_xpath)
            preview_after_state = tuple(
                (element.get_attribute("src") or "").strip()
                for element in preview_after
            )
            if preview_after_state and (
                not preview_before_state or preview_after_state != preview_before_state
            ):
                self.log_step("上传图片", f"{label} | 上传成功")
                return True
            time.sleep(1)
            timeout -= 1
        self.log_step("上传图片", f"{label} | 预览未出现")
        return self.set_error(f"上传失败,{label}未上传成功")

    def get_single_image_upload_count(self, control_xpath):
        count_xpath = f'{control_xpath}//div[contains(normalize-space(),"上传图片(")]'
        elements = self.browser.find_elements(By.XPATH, count_xpath)
        for element in elements:
            text = element.text if isinstance(element.text, str) else ""
            text = text.strip()
            match = re.search(r"上传图片\((\d+)/", text)
            if match:
                return int(match.group(1))
        return 0

    def upload_otc_detail_image(self, image_path):
        self.log_step("上传图片", "商品详情图 | 开始准备")
        control_xpath = (
            '//span[contains(@class,"formItem-label") and normalize-space()="商品详情图"]'
            '/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]'
            '/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]'
        )
        if not self.wait_for_element(control_xpath, 10):
            self.log_step("上传图片", "商品详情图 | 定位失败")
            return self.set_error("上传失败,商品详情图上传区域不存在")
        self.log_step("上传图片", "商品详情图 | 定位成功")

        preview_xpath = (
            f'{control_xpath}//div[contains(@class,"img-sortList--body")]//img'
        )
        preview_before = self.browser.find_elements(By.XPATH, preview_xpath)
        preview_before_state = tuple(
            (element.get_attribute("src") or "").strip() for element in preview_before
        )
        uploaded_count_before = self.get_detail_image_upload_count()

        upload_input_xpath = f'{control_xpath}//input[@type="file" and not(@disabled)]'
        upload_input = self.wait_for_element(upload_input_xpath, 5)
        if not upload_input:
            upload_trigger_xpath = (
                f'{control_xpath}//span[contains(@class,"goods-upload")]'
                f'|{control_xpath}//div[contains(@class,"goods-upload")]'
                f'|{control_xpath}//button[contains(normalize-space(),"上传")]'
            )
            self.log_step("上传图片", "商品详情图 | file输入不存在，尝试触发本地上传")
            if not self.try_click(upload_trigger_xpath, 5):
                self.log_step("上传图片", "商品详情图 | 上传触发失败")
                return self.set_error("上传失败,商品详情图上传区域未就绪")
            upload_input = self.wait_for_element(upload_input_xpath, 5)
            if not upload_input:
                self.log_step("上传图片", "商品详情图 | file输入仍未出现")
                return self.set_error("上传失败,商品详情图上传区域未就绪")

        try:
            self.log_step("上传图片", f"商品详情图 | 开始发送图片路径: {image_path}")
            upload_input.send_keys(image_path)
        except Exception:
            self.log_step("上传图片", f"商品详情图 | 图片路径发送失败: {image_path}")
            return self.set_error("上传失败,商品详情图上传失败")

        timeout = 15
        while timeout > 0:
            uploaded_count_after = self.get_detail_image_upload_count()
            if uploaded_count_after > uploaded_count_before:
                self.log_step("上传图片", "商品详情图 | 上传成功")
                return True
            time.sleep(1)
            timeout -= 1
        self.log_step("上传图片", "商品详情图 | 预览未出现")
        return self.set_error("上传失败,商品详情图未上传成功")

    def get_detail_image_upload_count(self):
        count_xpath = '//div[contains(@class,"detailImgUploadModule___jCBDD")]//span[contains(normalize-space(),"已上传")]'
        elements = self.browser.find_elements(By.XPATH, count_xpath)
        for element in elements:
            text = element.text if isinstance(element.text, str) else ""
            text = text.strip()
            match = re.search(r"已上传\s*(\d+)", text)
            if match:
                return int(match.group(1))
        return 0

    def confirm_existing_draft(self):
        modal_xpath = '//div[@role="document" and .//span[text()="已有草稿"]]'
        if not self.wait_for_element(modal_xpath, 5):
            return True
        time.sleep(1)
        if not self.try_click(
            '//div[@role="document" and .//span[text()="已有草稿"]]//label[.//span[text()="发布全新商品"]]'
        ):
            return self.set_error("上传失败,无法选择发布全新商品")
        if self.try_click(
            '//div[@role="document" and .//span[text()="已有草稿"]]//div[contains(@class,"kwaishop-goods-nexus-pc-modal-footer")]//button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="确 定"]]'
        ):
            return True
        return self.set_error("上传失败,无法确认已有草稿弹窗")

    def confirm_creation_mode(self):
        modal_xpath = '//div[@role="document" and .//span[text()="请确认商品创建方式"]]'
        if not self.wait_for_element(modal_xpath, 5):
            return True
        time.sleep(1)
        if not self.try_click(
            '//div[@role="document" and .//span[text()="请确认商品创建方式"]]//label[.//span[text()="发布全新商品"]]'
        ):
            return self.set_error("上传失败,无法选择发布全新商品")
        if self.try_click(
            '//div[@role="document" and .//span[text()="请确认商品创建方式"]]//div[contains(@class,"kwaishop-goods-nexus-pc-modal-footer")]//button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="确 定"]]'
        ):
            return True
        return self.set_error("上传失败,无法确认商品创建方式弹窗")

    def wait_for_either_modal(self, timeout=30):
        draft_xpath = '//div[@role="document" and .//span[text()="已有草稿"]]'
        creation_xpath = (
            '//div[@role="document" and .//span[text()="请确认商品创建方式"]]'
        )
        standard_xpath = (
            '//div[contains(@class,"kwaishop-goods-nexus-pc-modal-confirm-body")]'
        )
        while timeout >= 0:
            if self.driver.doesWebElementExist(draft_xpath):
                return "draft"
            if self.driver.doesWebElementExist(creation_xpath):
                return "creation"
            if self.driver.doesWebElementExist(standard_xpath):
                return "standard"
            time.sleep(1)
            timeout -= 1
        return None

    def continue_to_product_info(self):
        next_button_xpath = '//button[.//span[text()="下一步，完善商品信息"]]'
        if not self.driver.wait_for_clickable(next_button_xpath, 30):
            return self.set_error("上传失败,无法进入商品信息页")
        if not self.try_click(next_button_xpath):
            return self.set_error("上传失败,无法进入商品信息页")

        modal_type = self.wait_for_either_modal(30)
        if modal_type == "draft":
            if not self.confirm_existing_draft():
                return False
            modal_type = self.wait_for_either_modal(30)
        if modal_type == "creation":
            if not self.confirm_creation_mode():
                return False
            modal_type = self.wait_for_either_modal(30)
        if modal_type != "standard":
            return self.set_error("上传失败,未出现后续确认弹窗")
        time.sleep(1)
        if not self.try_click(
            '//div[contains(@class,"kwaishop-goods-nexus-pc-modal-confirm-btns")]//button[.//span[text()="知道了"]]'
        ):
            return self.set_error("上传失败,无法确认标品弹窗")
        return True

    def fill_required_attributes(self):
        storage_value = self.get_select_value_by_label("贮藏")
        if not storage_value:
            if not self.try_click(
                '//label[text()="贮藏"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//div[contains(@class,"kwaishop-goods-nexus-pc-select-selector")]'
            ):
                return self.set_error("上传失败,无法选择贮藏")
            self.wait_after_ui_action()
            if not self.wait_for_element(
                '//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="常温"]',
                10,
            ):
                return self.set_error("上传失败,未找到常温选项")
            if not self.try_click(
                '//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="常温"]'
            ):
                return self.set_error("上传失败,无法选择常温")
        if not self.try_click(
            '//label[text()="剩余有效期"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//div[contains(@class,"kwaishop-goods-nexus-pc-pro-checkableTag") and @title="超过6个月"]'
        ):
            return self.set_error("上传失败,无法选择剩余有效期")
        return True

    def fill_otc_required_attributes(self, row, product_id):
        storage_value = self.get_select_value_by_label("贮藏")
        expected_storage_value = "常温(室温)保存（指0℃～30℃）"
        if storage_value != expected_storage_value:
            if not self.try_click(
                '//label[text()="贮藏"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//div[contains(@class,"kwaishop-goods-nexus-pc-select-selector")]'
            ):
                return self.set_error("上传失败,无法选择贮藏")
            self.wait_after_ui_action()
            if not self.wait_for_element(
                f'//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="{expected_storage_value}"]',
                10,
            ):
                return self.set_error("上传失败,未找到OTC贮藏选项")
            if not self.try_click(
                f'//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="{expected_storage_value}"]'
            ):
                return self.set_error("上传失败,无法选择OTC贮藏选项")
        expiry_xpath = '//label[text()="有效期"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//input'
        expiry_input = self.wait_for_element(expiry_xpath, 10)
        if not expiry_input:
            return self.set_error("上传失败,未找到有效期输入框")
        existing_expiry_value = (expiry_input.get_attribute("value") or "").strip()
        disabled_attr = expiry_input.get_attribute("disabled")
        expiry_disabled = str(disabled_attr).lower() in ("true", "disabled")
        if existing_expiry_value and expiry_disabled:
            image_path = self.get_product_first_image(product_id)
            if not image_path:
                return False
            if not self.upload_single_image_field("产品说明书", image_path):
                return False
            if not self.upload_single_image_field("药品注册证书", image_path):
                return False
            if not self.upload_otc_detail_image(image_path):
                return False
            return True
        expiry_value = str(row.get("有效期", "")).strip()
        if not expiry_value or expiry_value.lower() == "nan":
            return self.set_error("上传失败,有效期不能为空")
        expiry_number = "".join(ch for ch in expiry_value if ch.isdigit())
        expiry_unit = expiry_value[len(expiry_number) :].strip()
        if not expiry_number or not expiry_unit:
            return self.set_error("上传失败,有效期格式不正确")
        if not self.clear_input(expiry_xpath):
            return self.set_error("上传失败,无法清空有效期")
        if not self.safe_type(expiry_xpath, expiry_number):
            return self.set_error("上传失败,无法填写有效期")
        unit_selector_xpath = '//label[text()="有效期"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//div[contains(@class,"dynamic-form-unit-selector")]'
        if not self.try_click(unit_selector_xpath):
            return self.set_error("上传失败,无法选择有效期单位")
        if not self.wait_for_element(
            f'//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="{expiry_unit}"]',
            10,
        ):
            return self.set_error("上传失败,未找到有效期单位")
        if not self.try_click(
            f'//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="{expiry_unit}"]'
        ):
            return self.set_error("上传失败,无法选择有效期单位")
        image_path = self.get_product_first_image(product_id)
        if not image_path:
            return False
        if not self.upload_single_image_field("产品说明书", image_path):
            return False
        if not self.upload_single_image_field("药品注册证书", image_path):
            return False
        if not self.upload_otc_detail_image(image_path):
            return False
        return True

    def fill_package_types(self, row, flow_type="otc"):
        package_types = self._collect_indexed_values(row, "规格")
        if not package_types:
            return self.set_error("上传失败,未配置套餐类型")
        self.browser.execute_script(
            "document.getElementById('SkuAndPrice').scrollIntoView({block: 'center', behavior: 'smooth'});"
        )
        self.clear_prefilled_package_types()
        for index, package_type in enumerate(package_types, start=1):
            input_xpath = f'(//div[@id="kpro-goods-spec-pc"]//div[contains(@id,"new-value-item")]//input[@placeholder="填写并新增规格值"])'
            if not self.wait_for_element(input_xpath, 10):
                return self.set_error(f"上传失败,未找到第{index}个套餐类型输入框")
            if not self.try_click(input_xpath):
                return self.set_error(f"上传失败,无法打开第{index}个套餐类型弹窗")
            rule_value_xpath = '//div[contains(@class,"kwaishop-goods-nexus-pc-popover-inner-content")]//label[text()="选择规则"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-form-item")]//span[contains(@class,"kwaishop-goods-nexus-pc-select-selection-item")]'
            rule_value = self.wait_for_element(rule_value_xpath, 5)
            if not rule_value:
                return self.set_error("上传失败,未找到选择规则")
            if flow_type == "otc" and (rule_value.text or "").strip() != "自定义输入":
                rule_selector_xpath = '//div[contains(@class,"kwaishop-goods-nexus-pc-popover-inner-content")]//label[text()="选择规则"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-form-item")]//div[contains(@class,"kwaishop-goods-nexus-pc-select-selector")]'
                if not self.try_click(rule_selector_xpath):
                    return self.set_error("上传失败,无法打开选择规则")
                custom_rule_xpath = '//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="自定义输入"]'
                if not self.wait_for_element(custom_rule_xpath, 5):
                    return self.set_error("上传失败,未找到自定义输入规则")
                if not self.try_click(custom_rule_xpath):
                    return self.set_error("上传失败,无法切换为自定义输入")
            modal_input_xpath = '//div[contains(@class,"kwaishop-goods-nexus-pc-popover-inner-content")]//div[@id="measureDynamicForm"]//input[contains(@class,"kwaishop-goods-nexus-pc-input")][1]'
            if not self.driver.wait_for_clickable(modal_input_xpath, 10):
                return self.set_error("上传失败,未找到套餐类型数量输入框")
            self.safe_type(
                modal_input_xpath,
                package_type,
            )
            confirm_button_xpath = '//div[contains(@class,"kwaishop-goods-nexus-pc-popover-inner-content")]//button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="确 定"]]'
            if not self.try_click(confirm_button_xpath):
                return self.set_error("上传失败,无法确认套餐类型")
            time.sleep(1)
            if index < len(package_types):
                if not self.wait_for_element(input_xpath, 10):
                    return self.set_error(
                        f"上传失败,未找到第{index + 1}个套餐类型输入框"
                    )
        return True

    def clear_prefilled_package_types(self):
        input_xpath = (
            '//div[@id="kpro-goods-spec-pc"]//input[@placeholder="填写并新增规格值"]'
        )
        checked_checkbox_xpath = (
            './ancestor::*[contains(@class,"kwaishop-goods-nexus-pc-formily-array-items-item-inner") '
            'or starts-with(@id,"new-value-item")][1]'
            '//label[contains(@class,"kwaishop-goods-nexus-pc-checkbox-wrapper") '
            'and contains(@class,"checked") and not(contains(@class,"disabled"))]'
        )
        for spec_input in self.browser.find_elements(By.XPATH, input_xpath):
            value = (spec_input.get_attribute("value") or "").strip()
            if not value:
                continue
            try:
                checkbox = spec_input.find_element(By.XPATH, checked_checkbox_xpath)
            except Exception:
                continue
            try:
                checkbox.click()
            except Exception:
                self.browser.execute_script("arguments[0].click();", checkbox)
            self.wait_after_ui_action()
        return True

    def safe_type_first_existing(self, xpaths, value):
        for xpath in xpaths:
            if self.driver.doesWebElementExist(xpath):
                return self.safe_type(xpath, str(value))
        for xpath in xpaths:
            if self.safe_type(xpath, str(value), timeout=2):
                return True
        return False

    def _fill_sku_row(self, package_label, stock, price, merchant_sku):
        cell_xpath = 'div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")]'
        virtual_row_xpath = (
            '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")]'
            f'[./{cell_xpath}[1][normalize-space()="{package_label}"]]'
        )
        legacy_row_xpath = f'//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="{package_label}"]]'
        if stock not in (None, "", "nan"):
            self.safe_type_first_existing(
                [
                    f"{virtual_row_xpath}//{cell_xpath}[2]//input",
                    f"{legacy_row_xpath}//td[2]//input",
                ],
                stock,
            )
        self.safe_type_first_existing(
            [
                f"{virtual_row_xpath}//{cell_xpath}[3]//input",
                f"{legacy_row_xpath}//td[3]//input",
            ],
            price,
        )
        self.safe_type_first_existing(
            [
                f"{virtual_row_xpath}//{cell_xpath}[4]//input",
                f"{legacy_row_xpath}//td[4]//input",
            ],
            merchant_sku,
        )

    def submit_for_review(self):
        submit_xpath = '//div[contains(@class,"buttonGroup")]/button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="提交审核"]]'
        if not self.driver.wait_for_clickable(submit_xpath, 30):
            return self.set_error("上传失败,无法点击提交审核")
        time.sleep(1)
        if not self.try_click(submit_xpath):
            return self.set_error("上传失败,无法点击提交审核")
        diagnosis_modal_xpath = '//div[@role="document" and .//span[text()="诊断"]]'
        continue_submit_xpath = '//div[@role="document" and .//span[text()="诊断"]]//button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="继续提交"]]'
        if self.wait_for_element(diagnosis_modal_xpath, 3):
            if not self.try_click(continue_submit_xpath):
                return self.set_error("上传失败,无法继续提交诊断弹窗")
        return True

    def price_item(self, row, product_id, price, flow_type="otc"):
        if not self.fill_package_types(row, flow_type):
            return False
        package_types = self._collect_indexed_values(row, "规格")
        stocks = self._collect_indexed_values(row, "库存")
        prices = self._collect_indexed_values(row, "价格")
        merchant_skus = self._collect_indexed_values(row, "商家sku")
        if (
            not package_types
            or len(prices) < len(package_types)
            or len(merchant_skus) < len(package_types)
        ):
            return self.set_error("上传失败,价格或商家SKU配置不完整")
        for index, package_type in enumerate(package_types):
            self._fill_sku_row(
                self._normalize_package_label(package_type),
                stocks[index] if len(stocks) > index else None,
                prices[index],
                merchant_skus[index],
            )
        return True


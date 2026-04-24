import os
import re
import sys
import time
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)

from common.service import service
from common.utils import base
from common.utils.driver import Driver, sincerely_detection, undriver_detection


class KuaishouSaleSelenium:
    def __init__(self) -> None:
        self.browser = undriver_detection()
        self.driver = Driver(self.browser)
        self.excel = os.path.join(os.getcwd(), "data", "kuaishou.xlsx")
        self.error_message = ""
        self.current_item_summary = ""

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
        element = self.wait_for_element(xpath, timeout)
        if not element:
            return False
        try:
            element.clear()
        except Exception:
            pass
        self.browser.execute_script("arguments[0].value = '';", element)
        self.wait_after_ui_action()
        return True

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
            if "结果" not in df.columns:
                df["结果"] = ""
            self.error_message = ""
            self.browser.get("https://s.kwaixiaodian.com/zone/standard/manage-spu-list")
            if not self.wait_for_element(
                '//div[@class="kwaishop-tianhe-standard-pc-tabs-content-holder"]', 120
            ):
                print("请先登录快手小店后台")
                return

            for index, row in df.iterrows():
                if self._has_result(row["结果"]):
                    continue
                self.error_message = ""
                time.sleep(2)
                self.current_item_summary = self._format_item_summary(row)
                brand = row["品牌"] if "品牌" in df.columns else ""
                packing = row["商品规格"] if "商品规格" in df.columns else ""
                approval_number = row["批准文号"] if "批准文号" in df.columns else ""
                self.log_step("开始处理商品")
                result = self.shelve(
                    row, row["商品ID"], row["价格"], brand, packing, approval_number
                )
                df.at[index, "结果"] = "上传成功" if result else self.error_message
                self.log_step("处理结果", df.at[index, "结果"])
                base.writeFiles(self.excel, df)
        finally:
            self.browser.quit()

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
        sputext = self.read_text(
            '//tbody[@class="kwaishop-tianhe-standard-pc-table-tbody"]/tr[2]/td[1]',
            10,
        )
        if approval_number not in sputext:
            return self.set_error(
                "商品信息匹配不上，抖音标品信息：{}， 健客信息：{}/{}/{}".format(
                    sputext, brand, packing, approval_number
                )
            )

        handles = list(self.browser.window_handles)
        if not self.try_click(
            '//tbody[@class="kwaishop-tianhe-standard-pc-table-tbody"]/tr[2]/td[4]//button[.="新建商品"]'
        ):
            return self.set_error("上传失败,无法打开新建商品页面")
        self.log_step("打开新建商品页")
        self.switch_to_latest_window(handles, 10)
        result = self.detail(row, product_id, price)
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

        self.browser.close()
        self.browser.switch_to.window(self.browser.window_handles[0])
        return result

    def close_modal(self):
        for xpath in [
            '//button[contains(@class,"goods-modal-close")]',
            '//div[contains(@class,"goods-modal-wrap") and not(contains(@style,"display: none"))]//button[contains(@class,"goods-btn")]',
        ]:
            if self.driver.doesWebElementExist(xpath):
                self.driver.safe_click(xpath, 2)
        return True

    def detail(self, row, product_id, price):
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
        self.log_step("检查默认图片")
        result = self.upload_imgs()
        if not result:
            return result
        self.wait_after_ui_action()
        self.log_step("进入商品信息页")
        if not self.continue_to_product_info():
            return False
        self.wait_after_ui_action()
        self.log_step("填写必填属性")
        if not self.fill_required_attributes():
            return False
        self.wait_after_ui_action()
        self.log_step("填写SKU和价格")
        if not self.price_item(row, product_id, price):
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

    def fill_package_types(self, row):
        package_types = self._collect_indexed_values(row, "规格")
        if not package_types:
            return self.set_error("上传失败,未配置套餐类型")
        self.browser.execute_script(
            "document.getElementById('SkuAndPrice').scrollIntoView({block: 'center', behavior: 'smooth'});"
        )
        for index, package_type in enumerate(package_types, start=1):
            input_xpath = f'(//div[@id="kpro-goods-spec-pc"]//div[contains(@id,"new-value-item")]//input[@placeholder="填写并新增规格值"])'
            if not self.wait_for_element(input_xpath, 10):
                return self.set_error(f"上传失败,未找到第{index}个套餐类型输入框")
            if not self.try_click(input_xpath):
                return self.set_error(f"上传失败,无法打开第{index}个套餐类型弹窗")
            modal_input_xpath = '//div[contains(@class,"kwaishop-goods-nexus-pc-popover-inner-content")]//div[@id="measureDynamicForm"]//input[contains(@class,"kwaishop-goods-nexus-pc-input")][1]'
            if not self.driver.wait_for_clickable(modal_input_xpath, 10):
                return self.set_error("上传失败,未找到套餐类型数量输入框")
            self.safe_type(
                modal_input_xpath,
                self._extract_package_quantity(package_type),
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

    def _fill_sku_row(self, package_label, stock, price, merchant_sku):
        row_xpath = f'//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="{package_label}"]]'
        if stock not in (None, "", "nan"):
            self.safe_type(f"{row_xpath}//td[2]//input", str(stock))
        self.safe_type(f"{row_xpath}//td[3]//input", str(price))
        self.safe_type(f"{row_xpath}//td[4]//input", str(merchant_sku))

    def submit_for_review(self):
        submit_xpath = '//div[contains(@class,"buttonGroup")]/button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="提交审核"]]'
        if not self.driver.wait_for_clickable(submit_xpath, 30):
            return self.set_error("上传失败,无法点击提交审核")
        time.sleep(1)
        if self.try_click(submit_xpath):
            return True
        return self.set_error("上传失败,无法点击提交审核")

    def price_item(self, row, product_id, price):
        if not self.fill_package_types(row):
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


if __name__ == "__main__":
    print("开始执行")
    ks = KuaishouSaleSelenium()
    ks.start()

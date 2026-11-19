# -*- coding: utf-8 -*-
import os
import sys

# get_shared_client：与控价链路共用同一个店铺配置 client，避免重复查询
from common.service.price_precheck import check_one_product, get_shared_client

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)
import time
import pandas as pd
import random
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.keys import Keys
from selenium.common.exceptions import TimeoutException
from common.utils.driver import Driver
from common.utils import base
from common.service.service import getProduct
from common.service.banned_channel import make_preflight, product_code_from_row
import json
import requests
from datetime import datetime


def _parse_simple_date(date_string):
    """Normalize date-only and datetime strings for the date picker."""
    if isinstance(date_string, datetime):
        return date_string

    normalized = str(date_string).strip()
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        return datetime.strptime(normalized.split()[0], "%Y-%m-%d")


def _strip_json_code_fence(text):
    if not isinstance(text, str):
        return text

    normalized = text.strip()
    if not normalized.startswith("```"):
        return normalized

    lines = normalized.splitlines()
    if not lines:
        return normalized

    if lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


class BasePDDSaleFlow:
    def __init__(self):
        self.browser = self._create_browser()
        self.driver = Driver(self.browser)
        self.excel = os.path.join(os.getcwd(), "data", "pdd.xlsx")
        self.firstimage = ""
        self.max_spec_num = 1
        self.goods_spec = "盒"
        self.error_message = ""
        self.run_type = "prod"  # 'prod' 或 'test'
        self.container_v = "v2"
        self.banned_preflight = None

    def _create_browser(self):
        raise NotImplementedError

    def wait_for_element(self, xpath, timeout=10):
        """等待元素出现"""
        try:
            element = WebDriverWait(self.browser, timeout).until(
                EC.presence_of_element_located((By.XPATH, xpath))
            )
            return element
        except TimeoutException:
            return None

    def wait_for_clickable(self, xpath, timeout=10):
        """等待元素可点击"""
        try:
            element = WebDriverWait(self.browser, timeout).until(
                EC.element_to_be_clickable((By.XPATH, xpath))
            )
            return element
        except TimeoutException:
            return None

    def wait_after_ui_action(self):
        base.wait_random_time(2, 3)

    def safe_click(self, xpath, timeout=10):
        """安全点击元素"""
        element = self.wait_for_clickable(xpath, timeout)
        if element:
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
                element,
            )
            try:
                element.click()
                self.wait_after_ui_action()
                return True
            except Exception:
                self.browser.execute_script("arguments[0].click();", element)
                self.wait_after_ui_action()
                return True
        return False

    def safe_type(self, xpath, text, clear=True, timeout=10):
        """安全输入文本"""
        element = self.wait_for_element(xpath, timeout)
        if element:
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
                element,
            )
            if clear:
                element.clear()
            element.send_keys(text)
            self.wait_after_ui_action()
            return True
        return False

    def upload_images(self, productData):
        self.firstimage = ""
        """上传轮播图"""
        print("上传商品轮播图...")

        if not self.wait_for_element(
                '//div[@class="goods-basic-container"]//div[@id="picture"]'
        ):
            print("上传区域未找到")
            return False

        images = base.getItemImages(
            productData["images"], productData.get("product", {}).get("isRX", False)
        )
        if not images:
            print("未获取到商品图片")
            return False

        if len(images) > 10:
            images = images[:10]

        for i, image in enumerate(images):
            print(f"上传第{i + 1}张图片...")
            location_url = base.downloadImgByUrl(image)
            self.browser.find_element(
                By.XPATH,
                '//input[@data-tracking-click-viewid="carousel_img_localfile_upload"]',
            ).send_keys(location_url)
            base.wait_random_time(2, 3)
            wait_time = 10
            while True:
                if self.driver.doesWebElementExist(
                        f'//div[@id="picture"]//div[contains(@class, "MaterialModalButton_v2_materialContainer")]/*[{i + 1}]/div[@data-testid="beast-core-progress"]'
                ):
                    time.sleep(1)
                    wait_time = wait_time - 1
                    if wait_time <= 0:
                        print(f"第{i + 1}张图片上传超时")
                        break
                else:
                    if self.firstimage == "":
                        self.firstimage = location_url
                    break

        return True

    def start(self):
        """开始自动上架流程"""
        print("开始商品自动上架...")
        dfs = pd.read_excel(self.excel, dtype=str, header=0)

        if "结果" not in dfs.columns:
            dfs["结果"] = ""

        for col in dfs.columns:
            if "." in col:
                parts = col.split(".")
                if len(parts) == 2 and parts[1].isdigit():
                    self.max_spec_num = max(self.max_spec_num, int(parts[1]))

        self.browser.get("https://mms.pinduoduo.com/home")
        if not self.wait_for_element('//div[@id="__next"]', 120):
            print("请先登录拼多多后台")
            return
        try:
            # 注入共享 client：禁售校验与控价查的是同一份店铺配置，
            # 共用实例后整轮上架只查一次（不注入则两条链路各查一次）
            self.banned_preflight = make_preflight(
                self.browser, "pdd", timeout=30, client=get_shared_client())
            print(f"登录店铺已确认: {self.banned_preflight.shop_name}")
        except Exception as exc:
            self.error_message = f"禁售校验失败，禁止上架：无法读取店铺名称: {exc}"
            print(self.error_message)
            return

        for index, df in dfs.iterrows():
            try:
                if pd.notna(df["结果"]) and str(df["结果"]) not in ("", "nan"):
                    continue

                decision = self.banned_preflight.check(product_code_from_row(df, "产品ID"))
                if not decision.allowed:
                    dfs.at[index, "结果"] = decision.message
                    dfs.to_excel(self.excel, index=False)
                    print(decision.message)
                    continue

                passed, msg = check_one_product(
                    df,
                    platform="pdd",
                    shop_name=self.banned_preflight.shop_name,
                    channel_code=None
                )

                if not passed:
                    dfs.at[index, "结果"] = msg
                    dfs.to_excel(self.excel, index=False)
                    continue

                if self.process_single_product(index, df):
                    dfs.at[index, "结果"] = "上传成功"
                    print(f"商品 {df['药品通用名']} 上传成功")
                else:
                    message = "系统错误"
                    if self.error_message:
                        message = self.error_message
                    elif self.driver.doesWebElementExist(
                            '//div[@class="error-message-content"]'
                    ):
                        message = self.driver.find_element(
                            '//div[@class="error-message-content"]'
                        ).text
                    dfs.at[index, "结果"] = f"上传失败,{message}"
                    print(f"商品 {df['药品通用名']} 上传失败")

                dfs.to_excel(self.excel, index=False)

            except Exception as e:
                print(f"处理商品时出错: {e}")
                dfs.at[index, "结果"] = f"上传失败,系统错误: {str(e)}"
                dfs.to_excel(self.excel, index=False)

    def process_single_product(self, index, df):
        try:
            self.error_message = ""
            self.container_v = "v2"
            product_id, common_name, first_catalog, second_catalog, third_catalog = (
                df["产品ID"],
                df["药品通用名"],
                df["一级分类"],
                df["二级分类"],
                df["三级分类"],
            )

            print(f"处理商品: {common_name}")
            productData = getProduct(product_id)
            if not productData:
                self.error_message = "获取商品信息失败"
                return False
            self.browser.get("https://mms.pinduoduo.com/goods/category")
            self.driver.wait_for_element('//div[@class="mf-mms-goods-container"]')
            base.wait_random_time(2, 4)

            page_mode = self.detect_category_page_mode()
            if not page_mode:
                self.error_message = "当前商品分类页面布局不支持"
                return False

            if page_mode == "legacy":
                if not self.initialize_legacy_category_page():
                    return False
                category_handlers = {
                    "OTC": self.handle_otc_category,
                    "处方": self.handle_rx_category,
                }
            elif page_mode == "ab":
                category_handlers = {
                    "OTC": self.handle_ab_otc_category,
                    "处方": self.handle_ab_rx_category,
                }
            else:
                self.error_message = "当前商品分类页面布局不支持"
                return False

            success = False
            for category_type, handler in category_handlers.items():
                if category_type in first_catalog:
                    success = handler(df, productData)
                    break

            if not success:
                print(f"未找到对应的分类处理方法: {first_catalog}")
                return False

            if not self.handle_specs_and_inventory(df, productData):
                return False

            if not self.submit_product(df):
                return False

            return True

        except Exception as e:
            print(f"处理商品时出错: {e}")
            return False

    def detect_category_page_mode(self, attempts=3):
        for _ in range(attempts):
            if self.driver.doesWebElementExist(
                    '//*[@id="goodsCarouselId"]'
            ) and self.driver.doesWebElementExist('//*[@id="goodsNameId"]'):
                return "ab"
            if self.driver.doesWebElementExist(
                    '//*[@id="selectedCateId"]'
            ) and self.driver.doesWebElementExist('//*[@id="standardPropertyId"]'):
                return "ab"
            if self.driver.doesWebElementExist(
                    '//div[@class="cate-container"]'
            ) or self.driver.doesWebElementExist(
                '//div[@data-testid="beast-core-tab-top"]'
            ):
                return "legacy"
            time.sleep(1)
        return None

    def initialize_legacy_category_page(self):
        if self.driver.doesWebElementExist('//div[@data-testid="beast-core-tab-top"]'):
            self.container_v = "v3"
            self.driver.find_element(
                '//div[@data-tracking-click-viewid="cate_tree_tab"]'
            ).click()
            base.wait_random_time(1, 3)

        if not self.wait_for_element('//div[@class="cate-container"]'):
            return False
        return True

    def get_ab_standard_search_input_xpath(self):
        return '//*[@id="standardPropertyId"]//*[@id="spuName"]//input[@data-testid="beast-core-input-htmlInput"]'

    def wait_for_ab_category_ready(self, timeout=20):
        for _ in range(timeout):
            has_recommendation_panel = self.driver.doesWebElementExist(
                '//*[@id="selectedCateId"]'
            )
            has_standard_panel = self.driver.doesWebElementExist(
                '//*[@id="standardPropertyId"]'
            )
            recommendation_items = self.browser.find_elements(
                By.XPATH,
                '//*[@id="selectedCateId"]//*[contains(@class,"chooseCategory")]',
            )
            has_manual_fallback = self.driver.doesWebElementExist(
                '//*[contains(@class,"catePredictList_chooseByUser")]//*[contains(.,"暂无推荐的分类，点击手动选择分类") or @data-tracking-viewid="choose_cate_new"]'
            )

            if has_standard_panel and (
                    (has_recommendation_panel and recommendation_items)
                    or has_manual_fallback
            ):
                return True
            time.sleep(1)

        self.error_message = "AB分类页未完成分类推荐/手动选择区域或标品区域加载"
        return False

    def get_expected_ab_first_category(self, first_catalog):
        if "处方药" in str(first_catalog):
            return "处方药"
        return "OTC药品"

    def get_selected_ab_recommendation_text(self):
        selected_xpath = (
            '//*[@id="selectedCateId"]//*[contains(@class,"chooseCategory") '
            'and contains(@class,"checked")]'
        )
        if not self.driver.doesWebElementExist(selected_xpath):
            return ""

        selected_recommendation_text = self.browser.find_element(
            By.XPATH, selected_xpath
        ).text.strip()
        if selected_recommendation_text:
            return selected_recommendation_text
        return ""

    def should_use_manual_ab_category_selection(self, first_catalog):
        expected_first_category = self.get_expected_ab_first_category(first_catalog)
        selected_recommendation_text = self.get_selected_ab_recommendation_text()
        if not selected_recommendation_text:
            return True
        selected_first_category = selected_recommendation_text.split(">", 1)[0].strip()
        if expected_first_category != selected_first_category:
            return True
        return False

    def wait_for_ab_manual_category_modal_close(self, timeout=15):
        modal_xpath = '//div[@data-testid="beast-core-modal"]'
        category_panel_xpath = '//*[@id="selectedCateId"]'
        standard_panel_xpath = '//*[@id="standardPropertyId"]'
        for _ in range(timeout):
            if (
                    not self.driver.doesWebElementExist(modal_xpath)
                    and self.driver.doesWebElementExist(category_panel_xpath)
                    and self.driver.doesWebElementExist(standard_panel_xpath)
            ):
                return True
            time.sleep(1)

        self.error_message = "AB分类页手动选择分类后页面未恢复可用状态"
        return False

    def select_ab_category_manually(self, first_catalog):
        expected_first_category = self.get_expected_ab_first_category(first_catalog)
        modal_xpath = '//div[@data-testid="beast-core-modal"]'

        if not self.safe_click('//button[@data-tracking-viewid="choose_cate_new"]'):
            if not self.safe_click(
                    '//*[@id="selectedCateId"]//button[@data-tracking-viewid="manually_select_product_category"]'
            ):
                self.error_message = "AB分类页手动选择分类入口不存在"
                return False

        if not self.wait_for_element(modal_xpath):
            self.error_message = "AB分类页手动选择分类弹窗未出现"
            return False

        if expected_first_category == "处方药":
            first_level_xpath = (
                    modal_xpath
                    + '//div[contains(@class,"item-group-container-v4")][1]//li[contains(@class,"content-cat")][.//div[contains(normalize-space(.),"处方药")]]'
            )
        else:
            first_level_xpath = (
                    modal_xpath
                    + '//div[contains(@class,"item-group-container-v4")][1]//li[contains(@class,"content-cat")][.//div[contains(normalize-space(.),"OTC药品")]]'
            )

        if not self.safe_click(first_level_xpath):
            self.error_message = "AB分类页手动选择一级分类失败"
            return False

        if expected_first_category == "OTC药品":
            second_level_xpath = (
                    modal_xpath
                    + '//div[contains(@class,"item-group-container-v4")][2]//li[contains(@class,"content-cat")][.//div[contains(normalize-space(.),"OTC药品")]]'
            )
            if self.driver.doesWebElementExist(second_level_xpath):
                if not self.safe_click(second_level_xpath):
                    self.error_message = "AB分类页手动选择OTC二级分类失败"
                    return False
        else:
            second_level_default_xpath = (
                    modal_xpath
                    + '//*[contains(@class,"item-group-container-v4")][position()=2]//*[self::li or self::div][not(contains(@class,"disabled"))][1]'
            )
            if self.driver.doesWebElementExist(second_level_default_xpath):
                if not self.safe_click(second_level_default_xpath):
                    self.error_message = "AB分类页手动选择二级分类失败"
                    return False

        later_column_xpaths = [
            modal_xpath
            + '//*[contains(@class,"item-group-container-v4")][position()=3]//*[self::li or self::div][not(contains(@class,"disabled"))][1]',
            modal_xpath
            + '//*[contains(@class,"item-group-container-v4")][position()=4]//*[self::li or self::div][not(contains(@class,"disabled"))][1]',
        ]
        for option_xpath in later_column_xpaths:
            if self.driver.doesWebElementExist(option_xpath):
                if not self.safe_click(option_xpath):
                    self.error_message = "AB分类页手动选择后续分类失败"
                    return False

        if not self.safe_click(
                '//div[@data-testid="beast-core-modal"]//button[contains(.,"确认")]'
        ):
            self.error_message = "AB分类页手动选择分类确认失败"
            return False

        return self.wait_for_ab_manual_category_modal_close()

    def upload_ab_category_images(self, productData):
        self.firstimage = ""
        images = base.getItemImages(
            productData["images"], productData.get("product", {}).get("isRX", False)
        )
        if not images:
            print("未获取到商品图片")
            return False

        if len(images) > 10:
            images = images[:10]

        upload_input_xpath = '//*[@id="goodsCarouselId"]//input[@type="file"]'
        if not self.wait_for_element(upload_input_xpath):
            self.error_message = "AB分类页图片上传控件不存在"
            return False

        for index, image in enumerate(images):
            location_url = base.downloadImgByUrl(image)
            if self.firstimage == "":
                self.firstimage = location_url
            self.browser.find_element(By.XPATH, upload_input_xpath).send_keys(
                location_url
            )
            base.wait_random_time(2, 3)
        return True

    def prepare_ab_category_page(self, df, productData):
        if not self.upload_ab_category_images(productData):
            return False

        # 先填 品牌+通用名，给平台语义信号，提高分类推荐命中率；
        # 进入详情页后由 ensure_goods_form_title 覆盖为最终标题
        pre_title = " ".join(filter(None, [
            str(df.get("品牌") or "").strip(),
            str(df.get("药品通用名") or "").strip(),
        ])).strip()
        if not pre_title:
            pre_title = df["标题后缀"]

        if not self.safe_type('//*[@id="goodsNameId"]//input', pre_title):
            self.error_message = "AB分类页商品标题填写失败"
            return False

        # 触发失焦，确保推荐请求发出（与规格填写的处理一致）
        self.driver.element_blur()

        if not self.wait_for_ab_category_ready():
            return False

        if self.should_use_manual_ab_category_selection(df["一级分类"]):
            return self.select_ab_category_manually(df["一级分类"])

        return True

    def wait_for_ab_standard_properties_ready(self, timeout=20):
        property_xpaths = [
            '//*[@id="standardPropertyId"]//*[contains(@id,"properties.[0]") or .="品牌"]',
            '//*[@id="standardPropertyId"]//*[contains(@id,"properties.[1]") or .="药品通用名"]',
            '//*[@id="standardPropertyId"]//*[contains(@id,"properties.[2]") or .="药品规格"]',
            '//*[@id="standardPropertyId"]//*[contains(@id,"properties.[3]") or .="批准文号"]',
        ]
        for _ in range(timeout):
            if all(self.driver.doesWebElementExist(xpath) for xpath in property_xpaths):
                return True
            time.sleep(1)

        self.error_message = "AB分类页标品属性未完成加载"
        return False

    def select_matching_standard_product(
            self, eles, brand, tongyongming, drug_specs, empty_error_message
    ):
        if not eles:
            self.error_message = empty_error_message
            return False

        match_list = []
        for ele in eles:
            ele_text = ele.text
            ele_parts = ele_text.split(" ")
            if len(ele_parts) < 3:
                continue
            pizhun_pre_text = ele_parts[2]
            if (
                    brand in ele_text
                    and tongyongming in ele_text
                    and base.isSpecMatch(pizhun_pre_text, drug_specs)
            ):
                match_list.append(ele)

        if len(match_list) == 1:
            self.browser.execute_script("arguments[0].click();", match_list[0])
            return True

        if len(match_list) > 1:
            for ele in match_list:
                ele_text = ele.text
                pizhun_pre_text = ele_text.split(" ")[2]
                if (
                        brand in ele_text
                        and tongyongming in ele_text
                        and (drug_specs in pizhun_pre_text or pizhun_pre_text in drug_specs)
                ):
                    self.browser.execute_script("arguments[0].click();", ele)
                    return True
            self.browser.execute_script("arguments[0].click();", match_list[0])
            return True

        self.error_message = "未匹配对应分类，查看品牌和规格信息等"
        return False

    def match_standard_product_with_remote_service(
            self, eles, brand, tongyongming, drug_specs, empty_error_message
    ):
        if not eles:
            self.error_message = empty_error_message
            return False

        candidate_texts = [ele.text for ele in eles if ele.text]
        print(f"[标品匹配] 页面候选数={len(candidate_texts)} 字符数={sum(len(t) for t in candidate_texts)}")
        if not candidate_texts:
            self.error_message = empty_error_message
            return False

        source = (
                f"标准品：{brand}\t{tongyongming}\t{drug_specs}\n"
                f"候选列表：\n" + "\n".join(candidate_texts)
        )
        try:
            resp = requests.post(
                "http://mgmt-gateway.internal.jianke.com/connector/common/process/drugSpecMatchMulti",
                files={"source": (None, source)},
                timeout=60,
            )
            result = json.loads(resp.text)
            print(f"标品接口返回: {result}")
            if result.get("code") == "0":
                data_text = result.get("data", "")
                if data_text:
                    data = json.loads(_strip_json_code_fence(data_text))
                    remote_reason = data.get("reasoning") or data.get("reason") or ""
                    selected = data.get("selected")
                    selected_index = data.get("selected_index")
                    if selected is None or selected_index is None or selected_index < 0:
                        if self.select_matching_standard_product(
                                eles,
                                brand,
                                tongyongming,
                                drug_specs,
                                empty_error_message,
                        ):
                            return True
                        if remote_reason:
                            self.error_message = remote_reason
                        return False
                    if isinstance(selected_index, int) and selected_index < len(eles):
                        print(f"标品接口最终选择: {eles[selected_index].text}")
                        self.browser.execute_script(
                            "arguments[0].click();", eles[selected_index]
                        )
                        return True
                    if remote_reason:
                        self.error_message = remote_reason
                    return False
        except Exception as e:
            print(f"标品接口调用异常: {e}")
            return False

        return False

    def search_standard_product(
            self,
            search_input,
            biaopin,
            brand,
            tongyongming,
            drug_specs,
            empty_error_message,
    ):
        search_input_xpath = search_input
        if hasattr(search_input, "click"):
            search_input_element = search_input
        else:
            search_input_element = None

        if search_input_element is not None:
            search_input_element.click()
        elif not self.safe_click(search_input_xpath):
            return False

        if search_input_element is not None:
            search_input_element.clear()
            search_input_element.send_keys(biaopin)
        elif not self.safe_type(search_input_xpath, biaopin):
            return False

        WebDriverWait(self.browser, 10).until(
            EC.any_of(
                EC.presence_of_element_located(
                    (
                        By.XPATH,
                        f'//div[@data-testid="beast-core-input-autoComplete-dropdown"]//ul//li[1][contains(.,"{biaopin}")]',
                    )
                ),
                EC.presence_of_element_located(
                    (
                        By.XPATH,
                        '//div[@data-testid="beast-core-input-autoComplete-dropdown"]//ul//li[1][contains(.,"暂无匹配标品")]',
                    )
                ),
            )
        )
        time.sleep(1)
        eles = self.browser.find_elements(
            By.XPATH,
            '//div[@data-testid="beast-core-input-autoComplete-dropdown"]//ul//li[contains(@class,"searchItem")]',
        )
        return self.match_standard_product_with_remote_service(
            eles, brand, tongyongming, drug_specs, empty_error_message
        )

    def proceed_ab_category_to_goods_form(self):
        if not self.safe_click('//button[@id="bottomSubmitBtnId"]'):
            self.error_message = "AB分类页点击下一步失败"
            return False

        for _ in range(15):
            if self.driver.doesWebElementExist('//div[@id="goods-basic"]'):
                return True
            time.sleep(1)

        self.error_message = "AB分类页点击下一步后未进入商品编辑页"
        return False

    def ensure_goods_form_title(self, title):
        title_xpath = '//div[@class="title-label"]//input'
        if not self.driver.doesWebElementExist(title_xpath):
            return False
        title_input = self.browser.find_element(By.XPATH, title_xpath)
        self.browser.execute_script(
            "var s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;"
            "s.call(arguments[0], arguments[1]);"  # 绕过 React tracker
            "arguments[0].dispatchEvent(new Event('input', {bubbles: true}));"
            "arguments[0].dispatchEvent(new Event('change', {bubbles: true}));"
            "arguments[0].dispatchEvent(new Event('focusout', {bubbles: true}));",
            title_input, title,
        )
        self.wait_after_ui_action()
        return True

    def find_property_input_by_label(self, label):
        xpaths = [
            f'//label[contains(.,"{label}")]/../../following-sibling::div//input',
            f'//label[contains(.,"{label}")]/ancestor::*[@data-testid="beast-core-form-item"][1]//input[@data-testid="beast-core-input-htmlInput"]',
            f'//div[contains(@class,"property-item")][.//label[contains(@class,"property-item-label") and contains(.,"{label}")]]//input[@data-testid="beast-core-input-htmlInput"]',
        ]
        for xpath in xpaths:
            if self.driver.doesWebElementExist(xpath):
                element = self.browser.find_element(By.XPATH, xpath)
                self.browser.execute_script(
                    "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
                    element,
                )
                self.wait_after_ui_action()
                return element
        return None

    def fill_property_input_by_label(self, label, value):
        input_element = self.find_property_input_by_label(label)
        if not input_element:
            return False

        current_value = input_element.get_attribute("value")
        if current_value:
            return True

        input_element.click()
        self.wait_after_ui_action()
        input_element.clear()
        self.wait_after_ui_action()
        input_element.send_keys(value)
        self.wait_after_ui_action()

        if input_element.get_attribute("value") == value:
            return True

        self.browser.execute_script(
            "arguments[0].value = arguments[1]; arguments[0].dispatchEvent(new Event('input', {bubbles: true})); arguments[0].dispatchEvent(new Event('change', {bubbles: true}));",
            input_element,
            value,
        )
        self.wait_after_ui_action()
        return True

    def select_property_option_by_label(
            self, label, option_text, use_select_header=False
    ):
        if use_select_header:
            select_xpath = f'//label[contains(.,"{label}")]/ancestor::*[@data-testid="beast-core-form-item"][1]//div[@data-testid="beast-core-select-header"]'
            if not self.driver.doesWebElementExist(select_xpath):
                return False
            target_element = self.browser.find_element(By.XPATH, select_xpath)
        else:
            target_element = self.find_property_input_by_label(label)
            if not target_element:
                return False

        target_element.click()
        self.wait_after_ui_action()
        return self.safe_click(
            f'//ul[@role="listbox"]//li[@role="option" and normalize-space(.)="{option_text}"]'
        )

    def fill_property_dropdown_by_label(self, label, option_text, searchable=False):
        input_element = self.find_property_input_by_label(label)
        if not input_element or input_element.get_attribute("value"):
            return True
        if input_element.get_attribute("disabled") or input_element.get_attribute(
                "readonly"
        ):
            return True

        input_element.click()
        self.wait_after_ui_action()
        if searchable:
            input_element.clear()
            input_element.send_keys(option_text)
            self.wait_after_ui_action()
        return self.safe_click(
            f'//ul[@role="listbox"]//li[@role="option" and normalize-space(.)="{option_text}"]'
        )

    def handle_ab_rx_category(self, df, productData):
        print("处理AB分类页处方药...")
        if not self.prepare_ab_category_page(df, productData):
            return False

        title = df["标题后缀"]
        pizhun_num = df["批准文号"]
        brand = df["品牌"]
        tongyongming = df["药品通用名"]
        drug_specs = df["药品规格"]
        pizhun_num = pizhun_num.split("/")[0].split("(")[0].split("（")[0].strip()

        if not self.search_standard_product(
                self.get_ab_standard_search_input_xpath(),
                pizhun_num,
                brand,
                tongyongming,
                drug_specs,
                "当前批药准字不存在标品",
        ):
            return False

        self.wait_after_ui_action()
        if not self.wait_for_ab_standard_properties_ready():
            return False
        self.wait_after_ui_action()

        if not self.proceed_ab_category_to_goods_form():
            return False
        self.wait_after_ui_action()
        if not self.ensure_goods_form_title(title):
            return False
        self.wait_after_ui_action()
        self.fill_rx_basic_info(df)
        return True

    def handle_ab_otc_category(self, df, productData):
        print("处理AB分类页OTC药品...")
        if not self.prepare_ab_category_page(df, productData):
            return False

        title = df["标题后缀"]
        pizhun_num = df["批准文号"]
        brand = df["品牌"]
        drug_name = df["药品名称"]
        tongyongming = df["药品通用名"]
        drug_specs = df["药品规格"]
        shelf_life = df["剩余保质期"]
        expiry_date = df["到期日期"]
        permit_holder = df["上市许可持有人"]
        manufacturer = productData["product"]["manufacturer"]
        mass_date = productData["product"]["massDate"]
        dosage = productData["product"]["dosage"]
        formulation = productData["product"].get("formulation")
        dose_mapping = {
            "肛门": "直肠给药",
            "阴道": "阴道给药",
            "滴眼": "滴眼",
            "滴耳": "滴耳",
            "口服": "口服",
            "外用": "外用",
        }
        for keyword, standard_dose in dose_mapping.items():
            if keyword in dosage:
                dosage = standard_dose
                break
        else:
            dosage = "口服"

        pizhun_num = pizhun_num.split("/")[0].split("(")[0].split("（")[0].strip()
        approval_input = self.find_property_input_by_label("批准文号")
        if not approval_input:
            return False

        self.browser.execute_script(
            "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
            approval_input,
        )
        self.wait_after_ui_action()

        search_input_xpath = '//*[@id="standardPropertyId"]//*[@id="properties.[3]"]//input[@data-testid="beast-core-input-htmlInput"]'

        if not self.search_standard_product(
                search_input_xpath,
                pizhun_num,
                brand,
                tongyongming,
                drug_specs,
                "当前批药准字不存在标品",
        ):
            return False

        time.sleep(random.uniform(2, 3))
        if not self.wait_for_ab_standard_properties_ready():
            return False
        time.sleep(random.uniform(1, 2))

        if not self.proceed_ab_category_to_goods_form():
            return False
        time.sleep(random.uniform(2, 3))
        if not self.ensure_goods_form_title(title):
            return False
        time.sleep(random.uniform(2, 3))
        return self.fill_otc_basic_info(
            title,
            drug_name,
            shelf_life,
            expiry_date,
            manufacturer,
            mass_date,
            dosage,
            df["批准文号"],
            permit_holder,
            formulation,
        )

    def handle_rx_category(self, df, productData):
        print("处理处方药分类...")
        if not self.rx_select_category(df):
            return False
        product_id, title, pizhun_num, brand, drug_name, tongyongming = (
            df["产品ID"],
            df["标题后缀"],
            df["批准文号"],
            df["品牌"],
            df["药品名称"],
            df["药品通用名"],
        )
        drug_specs = df["药品规格"]
        pizhun_num = pizhun_num.split("/")[0].split("(")[0].split("（")[0].strip()
        if not self.search_standard_product(
                '//div[@class="standard-title"]/./following-sibling::div//input',
                pizhun_num,
                brand,
                tongyongming,
                drug_specs,
                "当前批药准字不存在标品",
        ):
            return False

        time.sleep(1.5)

        if not self.safe_click('//button[@data-e2e-id="e2e-publish-button"]'):
            return False
        self.wait_for_element('//div[@id="goods-basic"]')
        time.sleep(2)

        if not self.upload_images(productData):
            return False

        time.sleep(2)

        if not self.safe_type('//div[@class="title-label"]//input', title):
            return False
        self.fill_rx_basic_info(df)
        return True

    def rx_select_category(self, df):
        print("选择商品分类...")
        first_catalog = df["一级分类"]
        self.safe_click(
            f'//div[@class="cate-container"]/div[1]//div[contains(@class, "all-items-container")]//li[contains(.,"{first_catalog}")]'
        )
        time.sleep(1)
        return True

    def fill_rx_basic_info(self, df):
        print("填写处方药基本信息...")
        goods_spec = self.driver.find_element(
            '//div[@id="property"]//label[.="药品规格"]/parent::*/parent::*/parent::*//input'
        ).get_attribute("value")
        goods_spec = goods_spec.split("/")[-1]
        if goods_spec != "":
            self.goods_spec = goods_spec
        shelf_life, expiry_date = df["剩余保质期"], df["到期日期"]
        permit_holder = df["上市许可持有人"]
        if self.driver.doesWebElementExist(
                '//label[contains(.,"剩余保质期")]/../../following-sibling::div//input'
        ):
            shelf_life_input = self.driver.find_element(
                '//label[contains(.,"剩余保质期")]/../../following-sibling::div//input'
            )
            if not shelf_life_input.get_attribute("value"):
                self.safe_click(
                    '//label[contains(.,"剩余保质期")]/../../following-sibling::div//input'
                )
                time.sleep(1)
                self.safe_click(
                    '//ul[@role="listbox"]//li[@role="option" and .="{}"]'.format(
                        shelf_life
                    )
                )
                time.sleep(1)
        if self.driver.doesWebElementExist(
                '//label[contains(.,"到期日期")]/../../following-sibling::div//input'
        ):
            expiry_date_input = self.driver.find_element(
                '//label[contains(.,"到期日期")]/../../following-sibling::div//input'
            )
            if not expiry_date_input.get_attribute("value"):
                self.safe_click(
                    '//label[contains(.,"到期日期")]/../../following-sibling::div//input'
                )
                self.select_simple_date(expiry_date)
                time.sleep(1)
        if permit_holder:
            self.fill_property_input_by_label("上市许可持有人", permit_holder)

    def handle_otc_category(self, df, productData):
        print("处理OTC药品分类...")
        if not self.otc_select_category(df):
            return False
        product_id, title, pizhun_num, brand, drug_name, tongyongming = (
            df["产品ID"],
            df["标题后缀"],
            df["批准文号"],
            df["品牌"],
            df["药品名称"],
            df["药品通用名"],
        )
        drug_specs = df["药品规格"]
        shelf_life, expiry_date = df["剩余保质期"], df["到期日期"]
        permit_holder = df["上市许可持有人"]
        manufacturer = productData["product"]["manufacturer"]
        mass_date = productData["product"]["massDate"]
        dosage = productData["product"]["dosage"]
        formulation = productData["product"].get("formulation")
        DOSE_MAPPING = {
            "肛门": "直肠给药",
            "阴道": "阴道给药",
            "滴眼": "滴眼",
            "滴耳": "滴耳",
            "口服": "口服",
            "外用": "外用",
        }
        for keyword, standard_dose in DOSE_MAPPING.items():
            if keyword in dosage:
                dosage = standard_dose
                break
        else:
            dosage = "口服"

        pizhun_num = pizhun_num.split("/")[0].split("(")[0].split("（")[0].strip()
        approval_input = self.find_property_input_by_label("批准文号")
        if not approval_input:
            return False

        self.browser.execute_script(
            "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
            approval_input,
        )
        self.wait_after_ui_action()

        if not self.search_standard_product(
                approval_input,
                pizhun_num,
                brand,
                tongyongming,
                drug_specs,
                "当前批药准字不存在标品",
        ):
            return False
        base.wait_random_time(2, 3)
        if not self.safe_click('//button[@data-e2e-id="e2e-publish-button"]'):
            return False

        time.sleep(2)

        wait_count = 0
        while "https://mms.pinduoduo.com/goods/category" in self.browser.current_url:
            wait_count += 1
            if wait_count > 10:
                print("页面跳转超时")
                return False
            time.sleep(1)
        self.wait_for_element('//div[@id="goods-basic"]')
        base.wait_random_time(1, 2)
        if not self.upload_images(productData):
            return False

        base.wait_random_time(1, 2)
        print("填写商品基本信息...")
        self.safe_type(
            '//div[@class="goods-basic-line title"]//div[@class="title-label"]//input',
            title,
        )
        base.wait_random_time(1, 2)
        if not self.fill_otc_basic_info(
                title,
                drug_name,
                shelf_life,
                expiry_date,
                manufacturer,
                mass_date,
                dosage,
                df["批准文号"],
                permit_holder,
                formulation,
        ):
            return False

        return True

    def otc_select_category(self, df):
        print("选择商品分类...")
        common_name = df["药品通用名"]
        self.safe_type('//div[@class="keywords-search"]//input', common_name)
        base.wait_random_time(1, 2)
        self.safe_click('//div[@class="keywords-search"]//input')
        self.wait_for_element(
            '//div[@data-testid="beast-core-input-autoComplete-dropdown"]'
        )
        base.wait_random_time(1, 2)
        catalogs = self.browser.find_elements(
            By.XPATH,
            '//div[@data-testid="beast-core-input-autoComplete-dropdown"]//ul/li[contains(@class,"searchItem")]',
        )
        for catalog in catalogs:
            if "OTC药品 > OTC药品" in catalog.text:
                catalog.click()
                base.wait_random_time(1, 2)
                return True
        self.error_message = "当前通用名未找到对应的分类"
        return False

    def fill_otc_basic_info(
            self,
            title,
            drug_name,
            shelf_life,
            expiry_date,
            manufacturer,
            mass_date,
            dosage,
            approval_no,
            permit_holder,
            formulation,
    ):
        print("填写OTC商品基本信息...")

        property_fields = [
            ("药品名称", drug_name, "input"),
            ("生产企业", str(manufacturer or "").strip(), "input"),
            ("使用剂量", str(dosage or "").strip(), "input"),
            ("产品剂型", str(formulation or "").strip(), "searchable_dropdown"),
            (
                "药品类别",
                self.get_otc_drug_category_from_approval(approval_no),
                "dropdown",
            ),
            ("用法", dosage, "dropdown"),
            ("剩余保质期", shelf_life, "dropdown"),
            ("上市许可持有人", permit_holder, "input"),
        ]

        for field_name, field_value, field_type in property_fields:
            if not field_value:
                continue

            if field_type in ("dropdown", "searchable_dropdown"):
                self.fill_property_dropdown_by_label(
                    field_name,
                    field_value,
                    searchable=field_type == "searchable_dropdown",
                )
            else:
                self.fill_property_input_by_label(field_name, field_value)
            self.wait_after_ui_action()

        effective_period_input = self.find_property_input_by_label("有效期")
        if effective_period_input and not effective_period_input.get_attribute("value"):
            effective_period = self.get_otc_effective_period_value_and_unit(mass_date)
            if effective_period:
                effective_period_value, effective_period_unit = effective_period
                self.fill_property_input_by_label("有效期", str(effective_period_value))
                self.select_property_option_by_label(
                    "有效期", effective_period_unit, True
                )

        expiry_date_input = self.find_property_input_by_label("到期日期")
        if expiry_date_input:
            if not expiry_date_input.get_attribute("value"):
                self.browser.execute_script(
                    "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
                    expiry_date_input,
                )
                expiry_date_input.click()
                self.wait_after_ui_action()
                self.select_simple_date(expiry_date)
                self.wait_after_ui_action()
        return True

    def get_otc_drug_category_from_approval(self, approval_no):
        approval_no = str(approval_no).upper().strip()
        if "Z" in approval_no:
            return "中药"
        if "H" in approval_no:
            return "化学药"
        if "S" in approval_no:
            return "生物制品"
        return "中药"

    def get_otc_effective_period_value_and_unit(self, mass_date):
        try:
            mass_date = int(float(str(mass_date).strip()))
        except (TypeError, ValueError):
            return None

        if mass_date <= 30:
            return mass_date, "天"
        return max(1, round(mass_date / 30)), "月"

    def select_simple_date(self, date_string):
        print("选择简单日期...")
        target_date = _parse_simple_date(date_string)
        target_year = target_date.year
        target_month = target_date.month
        target_day = target_date.day
        wait = WebDriverWait(self.browser, 10)
        self.wait_for_element(
            '//div[@data-testid="beast-core-datePicker-dropdown-contentRoot"]'
        )
        try:
            wait.until(
                EC.presence_of_element_located(
                    (
                        By.CSS_SELECTOR,
                        "[data-testid='beast-core-datePicker-dropdown-contentRoot']",
                    )
                )
            )
            self._navigate_to_target_year_month(target_year, target_month)
            day_cell = wait.until(
                EC.element_to_be_clickable(
                    (
                        By.XPATH,
                        f"//div[@title='{target_day}' and not(contains(@class, 'RPR_disabled_5-161-0'))]",
                    )
                )
            )
            day_cell.click()
            self.wait_after_ui_action()
            print(f"成功选择日期: {target_year}-{target_month:02d}-{target_day:02d}")
        except Exception as e:
            print(f"选择日期失败: {e}")

    def _navigate_to_target_year_month(self, target_year, target_month):
        try:
            year_input = self.browser.find_element(
                By.XPATH,
                '//div[@data-testid="beast-core-datePicker-dropdown-contentRoot"]//input[@data-testid="beast-core-select-htmlInput"]',
            )
            current_year_text = year_input.get_attribute("value")
            current_year = int(current_year_text.replace("年", ""))
            month_element = self.browser.find_element(
                By.XPATH,
                '//div[@data-testid="beast-core-datePicker-dropdown-contentRoot"]//div[contains(@class,"RPR_headerSelector")]/span',
            )
            current_month_text = month_element.text
            current_month = int(current_month_text.replace("月", ""))
            current_total_months = current_year * 12 + current_month
            target_total_months = target_year * 12 + target_month
            months_diff = target_total_months - current_total_months

            if months_diff > 0:
                arrow_button = self.browser.find_element(
                    By.CSS_SELECTOR, "[data-testid='beast-core-icon-right']"
                )
                clicks_needed = months_diff
            elif months_diff < 0:
                arrow_button = self.browser.find_element(
                    By.CSS_SELECTOR, "[data-testid='beast-core-icon-left']"
                )
                clicks_needed = abs(months_diff)
            else:
                return

            for i in range(clicks_needed):
                arrow_button.click()
                self.wait_after_ui_action()
                if i % 5 == 0:
                    try:
                        updated_year_input = self.browser.find_element(
                            By.XPATH,
                            '//div[@data-testid="beast-core-datePicker-dropdown-contentRoot"]//input[@data-testid="beast-core-select-htmlInput"]',
                        )
                        updated_year = int(
                            updated_year_input.get_attribute("value").replace("年", "")
                        )
                        updated_month_element = self.browser.find_element(
                            By.XPATH,
                            '//div[@data-testid="beast-core-datePicker-dropdown-contentRoot"]//div[contains(@class,"RPR_headerSelector")]/span',
                        )
                        updated_month = int(
                            updated_month_element.text.replace("月", "")
                        )
                        print(
                            f"导航进度: {i + 1}/{clicks_needed}, 当前: {updated_year}年{updated_month}月"
                        )
                    except Exception:
                        pass

            final_year_input = self.browser.find_element(
                By.XPATH,
                '//div[@data-testid="beast-core-datePicker-dropdown-contentRoot"]//input[@data-testid="beast-core-select-htmlInput"]',
            )
            final_year = int(final_year_input.get_attribute("value").replace("年", ""))
            final_month_element = self.browser.find_element(
                By.XPATH,
                '//div[@data-testid="beast-core-datePicker-dropdown-contentRoot"]//div[contains(@class,"RPR_headerSelector")]/span',
            )
            final_month = int(final_month_element.text.replace("月", ""))
            if final_year == target_year and final_month == target_month:
                print(f"成功导航到目标年月: {target_year}年{target_month}月")
            else:
                print(
                    f"导航失败，当前: {final_year}年{final_month}月，目标: {target_year}年{target_month}月"
                )
        except Exception as e:
            print(f"导航年月时发生错误: {e}")

    def has_selected_otc_spec_type(self):
        spec_type_input_xpath = (
            '//div[contains(@class,"goods-spec-row")]'
            '//input[@placeholder="规格类型1" '
            'and @data-testid="beast-core-select-htmlInput"]'
        )
        if not self.driver.doesWebElementExist(spec_type_input_xpath):
            return False

        spec_type_input = self.driver.find_element(spec_type_input_xpath)
        if not spec_type_input:
            return False
        return bool((spec_type_input.get_attribute("value") or "").strip())

    def ensure_otc_spec_type(self, otc_goods_spec):
        if self.has_selected_otc_spec_type():
            return True

        if not self.safe_click('//button[contains(.,"添加规格类型")]'):
            return False
        base.wait_random_time(1, 2)
        self.safe_click('//input[@placeholder= "规格类型1"]')
        base.wait_random_time(1, 2)
        self.safe_click(
            f'//div[contains(@class,"dropdownMain")]//ul/li[contains(.,"{otc_goods_spec}")]'
        )
        base.wait_random_time(1, 2)
        return True

    def handle_specs_and_inventory(self, df, productData):
        print("处理规格与库存...")
        spec_fields = ["规格名称", "库存", "拼单价", "单买价", "规格编码"]
        first_catalog = df["一级分类"]
        specs = []
        for spec_num in range(0, self.max_spec_num + 1):
            spec_data = {}
            has_data = False
            for field in spec_fields:
                col_name = f"{field}" if spec_num == 0 else f"{field}.{spec_num}"
                value = df[col_name]
                spec_data[field] = value
                if pd.notna(value) and value != "":
                    has_data = True
            if has_data:
                specs.append(spec_data)

        goods_spec = self.goods_spec
        otc_goods_spec = df["商品规格"]
        product_id = df["产品ID"]
        discount = df["满件折扣"]
        if "处方" in first_catalog:
            for index, spec in enumerate(specs):
                guige = spec["规格名称"]
                index = index + 1
                self.safe_type(
                    f'//div[@class="package-container"]//div[contains(@class,"package-item-container")][{index}]//input[@placeholder= "自定义包装数量"]',
                    guige,
                )
                base.wait_random_time(1, 2)
                self.driver.element_blur()
                self.safe_click(
                    f'//div[@class="package-container"]//div[contains(@class,"package-item-container")][{index}]//input[@data-testid="beast-core-select-htmlInput"]'
                )
                base.wait_random_time(1, 2)
                if self.driver.doesWebElementExist(
                        f'//ul[@role="listbox"]//li[@role="option" and contains(.,"{goods_spec}")]'
                ):
                    self.safe_click(
                        f'//ul[@role="listbox"]//li[@role="option" and contains(.,"{goods_spec}")]'
                    )
                else:
                    self.safe_click('//ul[@role="listbox"]//li[@role="option"][1]')
            base.wait_random_time(1, 2)
        else:
            if self.ensure_otc_spec_type(otc_goods_spec):
                for index, spec in enumerate(specs):
                    guige = spec["规格名称"]
                    index = index + 1
                    self.safe_type(
                        f'//div[@class="goods-spec-row-box"]//div[@data-testid="beast-core-grid-col-wrapper"]/div/div[{index}]//input[@placeholder= "请输入规格名称"]',
                        guige,
                    )
                    base.wait_random_time(1, 2)
                    self.driver.element_blur()
                    base.wait_random_time(1, 2)
                base.wait_random_time(1, 2)
        for index, spec in enumerate(specs):
            storage = spec["库存"]
            pindan_price = spec["拼单价"]
            single_price = spec["单买价"]
            guidecode = spec["规格编码"]
            base.wait_random_time(1, 2)
            index = index + 1
            price_fields = [
                (
                    f'//div[@data-e2e-id="e2e-sku-table"]//tbody//tr[{index}]//td[contains(@class, "sku-input")][1]//input',
                    storage,
                ),
                (
                    f'//div[@data-e2e-id="e2e-sku-table"]//tbody//tr[{index}]//td[contains(@class, "sku-input")][2]//input',
                    pindan_price,
                ),
                (
                    f'//div[@data-e2e-id="e2e-sku-table"]//tbody//tr[{index}]//td[contains(@class, "sku-input")][3]//input',
                    single_price,
                ),
                (
                    f'//div[@data-e2e-id="e2e-sku-table"]//tbody//tr[{index}]//td[contains(@class, "sku-input")][4]//input',
                    str(guidecode),
                ),
            ]
            for xpath, value in price_fields:
                if self.driver.doesWebElementExist(xpath):
                    input_element = self.browser.find_element(By.XPATH, xpath)
                    input_element.clear()
                    input_element.send_keys(value)
                    base.wait_random_time(1, 2)
            self.set_preview_image(index)
        base.wait_random_time(1, 2)
        self.safe_type('//div[@id="out_goods_sn"]//input', str(product_id))
        self.driver.find_element(
            '//input[@data-tracking-viewid="count_discount"]'
        ).send_keys(Keys.CONTROL + "a")
        self.driver.find_element(
            '//input[@data-tracking-viewid="count_discount"]'
        ).send_keys(str(discount))
        base.wait_random_time(1, 2)
        return True

    def set_preview_image(self, index):
        print("设置预览图...")
        if not self.safe_click(
                f'//div[@data-e2e-id="e2e-sku-table"]//tbody//tr[{index}]//div[@class="goods-sku-img"]//span[@class="sku-preview-img"]'
        ):
            return False
        time.sleep(random.uniform(1, 2))
        if index == 1:
            if not self.wait_for_element(
                    '//div[@data-testid="beast-core-modal-inner"]'
            ):
                return False
            time.sleep(random.uniform(1, 2))
            if not self.safe_click(
                    '//div[@data-testid="beast-core-modal-inner"]//button[contains(.,"本地上传")]'
            ):
                return False
            time.sleep(random.uniform(1, 2))
            upload_input = self.wait_for_element(
                '//div[@data-testid="beast-core-modal-inner"]//input[@type="file"]'
            )
            if upload_input is None:
                self.error_message = "预览图上传控件未找到"
                return False
            upload_input.send_keys(os.path.abspath(self.firstimage))
            wait_time = 10
            while wait_time > 0:
                if self.driver.doesWebElementExist(
                        '//div[@data-testid="beast-core-card"]//label[@data-checked="true"]'
                ):
                    break
                time.sleep(1)
                wait_time -= 1
            if wait_time <= 0:
                self.error_message = "图片上传失败，图片尺寸不符合平台要求"
                return False
            time.sleep(random.uniform(2, 3))
            self.safe_click('//button[contains(.,"确认")]')
        else:
            search_text = self.firstimage.split("\\")[-1].split(".")[0]
            self.safe_type(
                '//div[@data-testid="beast-core-modal-inner"]//input[@data-testid="beast-core-input-htmlInput"]',
                Keys.CONTROL + "a",
            )
            self.safe_type(
                '//div[@data-testid="beast-core-modal-inner"]//input[@data-testid="beast-core-input-htmlInput"]',
                search_text,
            )
            time.sleep(random.uniform(2, 3))
            self.safe_click(
                '//div[@data-testid="beast-core-modal-inner"]//div[@data-testid="beast-core-input-suffix" and contains(.,"查询")]'
            )
            WebDriverWait(self.browser, 10).until(
                EC.presence_of_element_located(
                    (
                        By.XPATH,
                        f'//div[contains(@class, "cardBoxWrapperItem") and contains(.,"{search_text}")][1]',
                    )
                )
            )
            time.sleep(random.uniform(2, 3))
            self.browser.find_element(
                By.XPATH,
                f'//div[contains(@class, "cardBoxWrapperItem") and contains(.,"{search_text}")][1]//div[@data-testid="beast-core-checkbox-checkIcon"]',
            ).click()
            time.sleep(random.uniform(2, 3))
            self.safe_click(
                '//div[@data-testid="beast-core-modal-inner"]//button[contains(.,"确认")]'
            )
            time.sleep(random.uniform(2, 3))
        return True

    def server_verify(self, df):
        deliver = df["发货时长"]
        if not self.safe_click(
                f'//div[@id="shipment_limit_second"]//label[contains(.,"{deliver}")]//div[@data-testid="beast-core-radio-radioIcon"]'
        ):
            return False
        print("服务器校验...")
        return True

    def submit_product(self, df):
        print("提交商品...")
        #self.run_type = "test"
        self.run_type = "prod"
        if self.run_type == "test":
            print("保存草稿...")
            if self.safe_click(
                    # '//div[@class="goods-footer"]/button[contains(.,"保存草稿")]'
                    '//div[@class="goods-footer"]//button[@data-tracking-viewid="save_draft"]'

            ):
                time.sleep(1)
                self.safe_click('//div[@data-testid="beast-core-modal-inner"]//button')
                time.sleep(2)
                return True
        else:
            print("提交并上架...")
            if self.safe_click(
                    '//div[@class="goods-footer"]//button[contains(.,"提交并上架")]'
            ):
                base.wait_random_time(1, 2)
            submit_wait = 0
            while "success" not in self.browser.current_url:
                if df["剩余保质期"] == "6个月以内":
                    self.wait_for_element(
                        '//div[@data-testid="beast-core-modal-inner"]'
                    )
                    base.wait_random_time(1, 2)
                    self.safe_click(
                        '//div[@data-testid="beast-core-modal-inner"]//button[@data-testid="beast-core-modal-ok-button"]'
                    )
                    base.wait_random_time(1, 2)
                if self.driver.doesWebElementExist(
                        '//div[@data-testid="beast-core-modal-inner"]'
                ):
                    self.safe_click(
                        '//div[@data-testid="beast-core-modal-inner"]//button[@data-testid="beast-core-modal-ok-button"]'
                    )
                submit_wait += 1
                if submit_wait > 20:
                    return False
                time.sleep(1)
            return True

        return False

    def __del__(self):
        if hasattr(self, "browser"):
            self.browser.quit()

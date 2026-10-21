import sys
import os

from bs4 import element

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)
import time
import pandas as pd
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as ec
from selenium.webdriver.support.ui import WebDriverWait
from selenium.common.exceptions import InvalidSessionIdException, NoSuchWindowException, WebDriverException
from common.utils import base
from common.utils.driver import Driver
from common.utils.driver import sincerely_detection, undriver_detection
from common.utils import crypto
from common.service.banned_channel import make_preflight, product_code_from_row
from common.service.price_precheck import check_one_product, get_shared_client
from jd_drug_sale.jd_selectors import (
    medical_select_empty_xpath,
    medical_select_highlighted_option_xpath,
    medical_select_option_xpath,
    medical_sales_attribute_input_xpath,
    merchant_sku_checkbox_input_xpath,
    merchant_sku_checked_marker_xpath,
    merchant_sku_column_item_xpath,
    product_property_content_xpath,
    product_property_dropdown_option_xpath,
    product_property_dropdown_trigger_xpath,
    product_property_dropdown_value_xpath,
    standard_product_drawer_xpath,
    standard_product_setting_dialog_xpath,
    standard_product_setting_input_xpath,
)
import random
import base64

import requests

# 商品详情接口：取 productTag（空格分隔的简短关键词），填充商品发布页的
# 「…关键描述」字段。与禁售校验同源——service-gateway + Basic 鉴权。
PRODUCT_TAG_API_URL = "http://service-gateway.internal.jianke.com/products/"

# 禁售名单检查关闭；控价预检由 price_precheck 单独执行。
JD_PRECHECKS_ENABLED = False


class JDDrug:
    # 初始化
    def __init__(self):
        self.dfs = None
        self.platform = 2
        self.browser = undriver_detection()
        self.excel = os.path.join(os.getcwd(), "data", "jd.xlsx")
        self.error_message = ""
        self.max_spec_num = 1
        self.banned_preflight = None
        # 创建一个ChromeOptions对象，用于配置Chrome浏览器的设置
        self.driver = Driver(self.browser)

    # 切换到页面警告框，切换成功说明有警告框返回True，如果页面没有警告框会引发异常返回False
    def is_alert_present(self):
        try:
            # 切换到页面警告框
            self.browser.switch_to.alert
            return True
        except Exception as e:
            return False

    def wait_random_time(self, min_seconds=1, max_seconds=3):
        time.sleep(random.uniform(min_seconds, max_seconds))

    def log(self, stage, message):
        print(f"[jd_drug_sale][{stage}] {message}")

    def is_browser_closed_exception(self, exc):
        if isinstance(exc, (NoSuchWindowException, InvalidSessionIdException)):
            return True
        if isinstance(exc, WebDriverException):
            message = str(exc).lower()
            closed_markers = (
                "no such window",
                "target window already closed",
                "invalid session id",
                "chrome not reachable",
                "web view not found",
                "disconnected",
            )
            return any(marker in message for marker in closed_markers)
        return False

    def is_browser_alive(self):
        try:
            self.browser.current_window_handle
            return True
        except Exception as e:
            return not self.is_browser_closed_exception(e)

    # 开始
    def start(self):
        self.log("start", "开始打开京东商家后台首页")
        self.browser.get("https://shop.jd.com/jdm/home/")
        if not self.driver.wait_for_element('//div[@id="app"]', 120):
            print("请先登录京东再操作rpa")
            return
        try:
            # 价格预检与禁售校验共用店铺配置 client，避免重复查询。
            self.banned_preflight = make_preflight(
                self.browser, "jd", timeout=600, client=get_shared_client()
            )
            self.log("start", f"登录店铺已确认: {self.banned_preflight.shop_name}")
        except Exception as exc:
            self.error_message = f"禁售校验失败，禁止上架：无法读取店铺名称: {exc}"
            self.log("start", self.error_message)
            return

        self.log("start", f"开始读取Excel: {self.excel}")
        dfs = base.readFiles(self.excel)
        # 添加结果列
        if "结果" not in dfs.columns:
            dfs["结果"] = ""
        self.log("start", f"Excel读取完成, 共{len(dfs)}条数据")
        for col in dfs.columns:
            if "." in col:
                parts = col.split(".")
                if len(parts) == 2 and parts[1].isdigit():
                    self.max_spec_num = max(self.max_spec_num, int(parts[1]))
        self.log("start", f"检测到最大规格列序号: {self.max_spec_num}")
        for index, df in dfs.iterrows():
            if not self.is_browser_alive():
                self.log("start", "检测到浏览器已关闭，结束任务")
                break
            try:
                # 跳过已上传的商品
                if pd.notna(df["结果"]) and str(df["结果"]) not in ("", "nan"):
                    self.log("start", f"第{index + 1}条跳过, 已有结果: {df['结果']}")
                    continue
                if JD_PRECHECKS_ENABLED:
                    decision = self.banned_preflight.check(
                        product_code_from_row(df, "商品ID")
                    )
                    if not decision.allowed:
                        dfs.at[index, "结果"] = decision.message
                        self.log("start", decision.message)
                        dfs.to_excel(self.excel, index=False)
                        continue

                passed, msg = check_one_product(
                    df,
                    platform="jd",
                    shop_name=self.banned_preflight.shop_name,
                    channel_code=None,
                )
                if not passed:
                    dfs.at[index, "结果"] = msg
                    dfs.to_excel(self.excel, index=False)
                    continue
                self.log(
                    "start",
                    f"开始处理第{index + 1}条: 商品ID={df.get('商品ID', '')}, 类目二={df.get('类目二', '')}",
                )
                if self.single_process(df):
                    self.log("start", f"第{index + 1}条处理成功")
                    dfs.at[index, "结果"] = "上传成功"
                else:
                    if not self.is_browser_alive():
                        self.log("start", "检测到浏览器已关闭，结束任务")
                        break
                    message = "未知错误"
                    if self.error_message:
                        message = self.error_message
                    elif self.driver.doesWebElementExist(
                        '//div[@class="platform-error-tip"]'
                    ):
                        message = self.driver.find_element(
                            '//div[@class="platform-error-tip"]'
                        ).text
                    elif self.driver.doesWebElementExist(
                        '//div[contains(@class,"rcd-form-item__error")]'
                    ):
                        message = self.driver.find_element(
                            '//div[contains(@class,"rcd-form-item__error")]'
                        ).text
                    elif self.driver.doesWebElementExist('//div[@class="warning-box"]'):
                        message = self.driver.find_element(
                            '//div[@class="warning-box"]'
                        ).text

                    self.log("start", f"第{index + 1}条处理失败: {message}")
                    dfs.at[index, "结果"] = f"上传失败, {message}"
            except Exception as e:
                if self.is_browser_closed_exception(e):
                    self.log("start", f"检测到浏览器已关闭，结束任务: {e}")
                    break
                self.log("start", f"第{index + 1}条发生系统异常: {e}")
                dfs.at[index, "结果"] = f"系统错误, {str(e)}"
                print(e)
            self.log("start", f"第{index + 1}条结果写回Excel")
            dfs.to_excel(self.excel, index=False)

    def single_process(self, df):
        try:
            self.error_message = ""
            first_catalog, second_catalog, third_catalog, fourth_catalog = (
                df["类目一"],
                df["类目二"],
                df["类目三"],
                df["类目四"],
            )
            self.log(
                "single_process",
                "开始单条处理: "
                f"商品ID={df.get('商品ID', '')}, 一级={first_catalog}, 二级={second_catalog}, "
                f"三级={third_catalog}, 四级={fourth_catalog}",
            )
            if not self.catalog_choose(
                first_catalog, second_catalog, third_catalog, fourth_catalog
            ):
                self.log(
                    "single_process",
                    f"类目选择失败, error_message={self.error_message}",
                )
                return False
            success = False
            if "医药" in first_catalog:
                self.log("single_process", "医药流程")
                success = self.handle_medical_process(df)
            else:
                self.log("single_process", "非药流程")
                success = self.handle_non_medical_process(df)
            if not success:
                self.log(
                    "single_process",
                    f"商品信息处理失败, error_message={self.error_message}",
                )
                return False

            self.log("single_process", "开始处理运费模板")
            if not self.transport(df):
                self.log(
                    "single_process",
                    f"运费模板处理失败, error_message={self.error_message}",
                )
                return False

            self.log("single_process", "开始执行提交并上架")
            if not self.publish():
                self.log(
                    "single_process",
                    f"提交并上架失败, error_message={self.error_message}",
                )
                return False
        except Exception as e:
            if self.is_browser_closed_exception(e):
                self.log("single_process", f"检测到浏览器已关闭: {e}")
                raise
            self.log("single_process", f"处理过程中发生异常: {e}")
            print(e)
            return False
        self.log("single_process", "单条处理完成")
        return True

    # 类目选择
    def catalog_choose(
        self,
        first_catalog_name,
        second_catalog_name,
        third_catalog_name,
        fourth_catalog_name,
    ):
        def has_category_value(value):
            text = "" if value is None else str(value).strip()
            return bool(text) and text.lower() != "nan"

        def category_column_xpath(column_index):
            return (
                f'(//div[@class="vc-category-select__content"]'
                f'/div[contains(@class,"vc-category-column")])[{column_index}]'
            )

        def category_item_xpath(column_index, catalog_name):
            return (
                f"{category_column_xpath(column_index)}"
                f'//div[contains(@class,"vc-category-column__name") and normalize-space()="{catalog_name}"]'
                '/ancestor::div[contains(@class,"vc-category-column__item")]'
            )

        def read_column_snapshot(column_index):
            script = """
            const columns = document.querySelectorAll('.vc-category-select__content > .vc-category-column');
            const column = columns[arguments[0] - 1];
            if (!column) {
                return null;
            }
            const names = Array.from(column.querySelectorAll('.vc-category-column__name'))
                .map((node) => node.textContent.trim())
                .filter(Boolean);
            return {count: names.length, text: names.join('|')};
            """
            return self.browser.execute_script(script, column_index)

        def select_category_level(
            column_index,
            catalog_name,
            level_name,
            next_column_index=None,
            next_level_name=None,
        ):
            catalog_name = str(catalog_name).strip()
            self.log(
                "catalog_choose",
                f"准备选择{level_name}类目: {catalog_name}, 列序号={column_index}",
            )
            WebDriverWait(self.browser, 20).until(
                ec.presence_of_element_located(
                    (By.XPATH, category_column_xpath(column_index))
                )
            )
            next_column_snapshot = None
            if next_column_index is not None:
                next_column_snapshot = read_column_snapshot(next_column_index)
            if not self.driver.safe_click(
                category_item_xpath(column_index, catalog_name), 20
            ):
                self.error_message = f"未找到{level_name}类目: {catalog_name}"
                self.log("catalog_choose", self.error_message)
                return False
            if next_column_index is None:
                self.log("catalog_choose", f"{level_name}类目选择完成: {catalog_name}")
                return True
            try:
                WebDriverWait(self.browser, 20).until(
                    lambda browser: (
                        lambda snapshot: snapshot
                        and snapshot.get("count", 0) > 0
                        and snapshot != next_column_snapshot
                    )(read_column_snapshot(next_column_index))
                )
                self.log(
                    "catalog_choose",
                    f"{level_name}类目选择完成，并检测到{next_level_name}类目已加载",
                )
                return True
            except Exception:
                self.error_message = (
                    f"{level_name}类目已点击，但{next_level_name}类目未加载"
                )
                self.log("catalog_choose", self.error_message)
                return False

        # 打开商品发布页面
        self.log("catalog_choose", "打开商品发布类目选择页面")
        self.browser.get("https://wares-jdm.jd.com/ware/categorySelectNew?source=1")
        # 判断页面是否有弹窗 如果有则点击确定来关闭弹窗
        if self.is_alert_present():
            self.log("catalog_choose", "检测到alert弹窗，准备关闭")
            self.browser.switch_to.alert.accept()
        # 等待一个特定的元素在页面上可见。它会等待最多60秒，直到页面上出现xpath为"//div[@class="ware-components__wrap"]"的元素。(类目选择框)
        WebDriverWait(self.browser, 60).until(
            ec.visibility_of_element_located(
                (By.XPATH, '//div[@class="vc-category-select__content"]')
            )
        )
        self.log("catalog_choose", "类目选择页面已加载")
        self.wait_random_time()
        if not select_category_level(1, first_catalog_name, "一级", 2, "二级"):
            return False
        self.wait_random_time()
        if not select_category_level(2, second_catalog_name, "二级", 3, "三级"):
            return False
        self.wait_random_time()
        if has_category_value(fourth_catalog_name):
            if not select_category_level(3, third_catalog_name, "三级", 4, "四级"):
                return False
            self.wait_random_time()
            if not select_category_level(4, fourth_catalog_name, "四级"):
                return False
        else:
            if not select_category_level(3, third_catalog_name, "三级"):
                return False
        self.wait_random_time()
        self.log("catalog_choose", "类目选择完成，点击下一步")
        self.driver.find_element(
            '//button[@class="jd-button jd-button--primary" and contains(.,"下一步")]'
        ).click()
        return True

    # 元素是否存在
    def is_present(self, xpath):
        try:
            element = self.browser.find_element(By.XPATH, xpath)
            return True
        except Exception:
            return False

    # 非药流程
    def handle_non_medical_process(self, df):
        product_spec = df["商品规格"].strip()
        product_id = df["商品ID"]
        approval_no = df["批准文号"].strip()
        self.log(
            "handle_non_medical_process",
            f"开始处理非药流程: 商品ID={product_id}, 批准文号={approval_no}, 规格={product_spec}",
        )
        WebDriverWait(self.browser, 60).until(
            ec.visibility_of_element_located((By.XPATH, '//div[@class="content-box"]'))
        )
        self.log("handle_non_medical_process", "页面内容区域已加载，开始输入批准文号")
        self.driver.find_element(
            '//label[contains(.,"批准文号")]/./following-sibling::div//input'
        ).send_keys(approval_no)
        self.wait_random_time()
        self.log("handle_non_medical_process", "点击规格信息下拉框")
        self.driver.find_element(
            '//label[contains(.,"规格信息")]/./following-sibling::div//div[contains( @class,"rcd-select")]'
        ).click()
        self.wait_random_time()
        specter = self.driver.find_element(
            '//ul[contains(@class,"rcd-select-dropdown__list")]/li[1]'
        ).text.strip()
        self.log("handle_non_medical_process", f"规格首项内容: {specter}")
        if specter == "无可选规格信息" or not self.driver.doesWebElementExist(
            '//ul[contains(@class,"rcd-select-dropdown__list")]/li[contains(.,"'
            + product_spec
            + '")]'
        ):
            self.error_message = "无可选规格信息"
            self.log("handle_non_medical_process", self.error_message)
            return False
        self.log("handle_non_medical_process", f"选择规格信息: {product_spec}")
        self.driver.find_element(
            '//ul[contains(@class,"rcd-select-dropdown__list")]/li[contains(.,"'
            + product_spec
            + '")]'
        ).click()
        self.wait_random_time()
        self.log("handle_non_medical_process", "点击我知道了")
        self.driver.find_element('//button[.="我知道了"]').click()
        self.wait_random_time()
        self.log("handle_non_medical_process", f"填写货号: {product_id}")
        self.driver.find_element('//div[@title="货号"]//input').send_keys(product_id)
        self.wait_random_time()
        self.log("handle_non_medical_process", "开始填写基础属性")
        if not self.fill_basic_info(df):
            self.log(
                "handle_non_medical_process",
                f"fill_basic_info 失败, error_message={self.error_message}",
            )
            return False
        self.wait_random_time()
        self.log("handle_non_medical_process", "开始处理非药规格")
        if not self.otc_goods_spec(df):
            self.log(
                "handle_non_medical_process",
                f"otc_goods_spec 失败, error_message={self.error_message}",
            )
            return False
        self.log("handle_non_medical_process", "非药流程处理完成")
        return True

    def fill_basic_info(self, df):
        self.log("fill_basic_info", "开始填写商品属性")
        element = self.browser.find_element(By.XPATH, '//div[@title="商品属性"]')
        self.browser.execute_script(
            "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
            element,
        )
        self.wait_random_time()
        self.browser.execute_script("window.scrollTo(0, 300);")
        # 商品信息
        drug_dosage_form = df["药品剂型"].strip()
        country = df["国产/进口"].strip()
        dosage_form = df["剂型"].strip()
        goods_type = df["商品类别"].strip()
        drug_type = df["药品分类"].strip()
        attr_fallback_text = "详情见说明书"

        def ensure_input_property_value(field_name, fallback_text, should_replace):
            xpath = product_property_content_xpath(field_name)
            if not self.driver.doesWebElementExist(xpath):
                return
            input_element = self.browser.find_element(By.XPATH, xpath + "//input")
            current_value = input_element.get_attribute("value") or ""
            if should_replace(current_value):
                self.log(
                    "fill_basic_info",
                    f"字段 {field_name} 触发兜底填写, 当前长度={len(current_value.strip())}, 写入={fallback_text}",
                )
                input_element.clear()
                self.wait_random_time()
                input_element.send_keys(fallback_text)
                self.wait_random_time()

        property_fields = [
            ("使用剂量", attr_fallback_text, False),
            ("药品剂型", drug_dosage_form, True),
            ("国产/进口", country, True),
            ("剂型", dosage_form, True),
            ("商品类别", goods_type, True),
            ("药品分类", drug_type, True),
            ("库内是否按供应商管理", "是", True),
            ("库内是否按批号管理", "是", True),
        ]

        for field_name, field_value, is_dropdown in property_fields:
            xpath = product_property_content_xpath(field_name)
            if self.driver.doesWebElementExist(xpath):
                self.log(
                    "fill_basic_info",
                    f"检查属性字段: {field_name}, 目标值={field_value}, 类型={'下拉' if is_dropdown else '输入'}",
                )
                content_element = self.browser.find_element(By.XPATH, xpath)
                if is_dropdown:
                    value_xpath = product_property_dropdown_value_xpath(field_name)
                    if self.driver.doesWebElementExist(value_xpath):
                        current_value = self.browser.find_element(
                            By.XPATH, value_xpath
                        ).text
                    else:
                        current_value = ""
                else:
                    current_value = content_element.find_element(
                        By.XPATH, ".//input"
                    ).get_attribute("value")
                self.log(
                    "fill_basic_info",
                    f"字段 {field_name} 当前值: {current_value if current_value else '空'}",
                )
                if not current_value:
                    if is_dropdown:
                        self.log("fill_basic_info", f"点击下拉字段: {field_name}")
                        self.browser.find_element(
                            By.XPATH, product_property_dropdown_trigger_xpath(field_name)
                        ).click()
                        self.wait_random_time()
                    else:
                        self.log("fill_basic_info", f"填写输入字段: {field_name}={field_value}")
                        content_element.find_element(By.XPATH, ".//input").send_keys(
                            field_value
                        )
                    self.wait_random_time()
                    if is_dropdown:
                        self.log("fill_basic_info", f"选择下拉字段值: {field_name}={field_value}")
                        self.driver.safe_click(
                            product_property_dropdown_option_xpath(field_value)
                        )
                        self.wait_random_time()

        ensure_input_property_value(
            "使用剂量", attr_fallback_text, lambda value: not value.strip()
        )
        ensure_input_property_value(
            "储存条件", attr_fallback_text, lambda value: len(value.strip()) > 25
        )
        ensure_input_property_value(
            "存储条件", attr_fallback_text, lambda value: len(value.strip()) > 25
        )

        # 解决系统默认用法用量超长问题
        usage_xpath = product_property_content_xpath("用法用量")
        if self.driver.doesWebElementExist(usage_xpath):
            useage_text = self.driver.find_element(
                usage_xpath + "//input"
            ).get_attribute("value")
            if len(useage_text) >= 25:
                self.log(
                    "fill_basic_info",
                    f"检测到用法用量默认值过长({len(useage_text)}), 准备覆盖",
                )
                self.driver.find_element(
                    usage_xpath + "//input"
                ).clear()
                self.wait_random_time()
                self.driver.find_element(
                    usage_xpath + "//input"
                ).send_keys("详情请见说明书，具体情况遵医嘱。")
        self.log("fill_basic_info", "商品属性填写完成")
        return True

    def get_spec_data(self, df):
        self.log("get_spec_data", "开始解析规格数据")
        spec_fields = ["规格", "价格", "库存", "商家sku"]
        specs = []
        for spec_num in range(0, self.max_spec_num + 1):
            spec_data = {}
            has_data = False

            for field in spec_fields:
                if spec_num == 0:
                    # 第一个规格，列名带.1后缀
                    col_name = f"{field}"
                else:
                    # 其他规格，列名带相应数字后缀
                    col_name = f"{field}.{spec_num}"

                value = df[col_name]
                spec_data[field] = value
                if pd.notna(value) and value != "":
                    has_data = True
            # 只有当规格有数据时才添加
            if has_data:
                self.log("get_spec_data", f"识别到规格数据: {spec_data}")
                specs.append(spec_data)
        self.log("get_spec_data", f"规格解析完成, 共{len(specs)}条")
        return specs

    def fill_sku_detail(self, specs):
        self.log("fill_sku_detail", f"开始填写SKU详情, 共{len(specs)}条规格")
        self.driver.safe_click('//div[@id="skuTable"]//button[contains(.,"其他信息")]')
        merchant_sku_item_xpath = merchant_sku_column_item_xpath()
        merchant_sku_checked_xpath = merchant_sku_checked_marker_xpath()
        merchant_sku_checkbox_xpath = merchant_sku_checkbox_input_xpath()
        self.driver.wait_for_element(merchant_sku_item_xpath)
        self.wait_random_time()
        if not self.driver.doesWebElementExist(merchant_sku_checked_xpath):
            self.log("fill_sku_detail", "商家SKU列未勾选，准备勾选")
            self.driver.safe_click(merchant_sku_checkbox_xpath)
        self.wait_random_time()

        for index, spec in enumerate(specs):
            guige = spec["规格"]
            storage = spec["库存"]
            price = spec["价格"]
            skucode = spec["商家sku"]
            self.log(
                "fill_sku_detail",
                f"填写第{index + 1}条SKU: 规格={guige}, 库存={storage}, 价格={price}, 商家sku={skucode}",
            )
            self.wait_random_time()
            # 价格及库存
            price_fields = [
                (
                    f'//tbody[@class="render-content"]//tr[@data-index={index}]//div[@class="shop-jd-price"]//input',
                    str(price),
                ),
                (
                    f'//tbody[@class="render-content"]//tr[@data-index={index}]//div[@class="shop-inventory"]//input',
                    str(storage),
                ),
                (
                    f'//tbody[@class="render-content"]//tr[@data-index={index}]//div[@class="shop-sku"]//input',
                    str(skucode),
                ),
            ]

            for xpath, value in price_fields:
                if self.driver.doesWebElementExist(xpath):
                    self.log("fill_sku_detail", f"填写字段 XPath={xpath}, 值={value}")
                    input_element = self.browser.find_element(By.XPATH, xpath)
                    input_element.clear()
                    input_element.send_keys(value)
                    self.wait_random_time()
        self.log("fill_sku_detail", "SKU详情填写完成")
        return True

    def otc_goods_spec(self, df):
        self.log("otc_goods_spec", "开始处理OTC销售规格")
        specs = self.get_spec_data(df)
        for index, spec in enumerate(specs):
            guige = spec["规格"]
            index = index + 1
            self.log("otc_goods_spec", f"填写第{index}条OTC规格: {guige}")
            self.driver.safe_type(
                f'//div[@class="sale-attr-wrap"]//div[@class="head" and contains(.,"规格")]/parent::*//div[@class="components-list"]//div[@class="shop-form-item-tips"][{index}]//input',
                guige,
            )
            self.wait_random_time()
            self.driver.clickBlankArea()
            self.wait_random_time()
            self.driver.safe_click(
                f'//div[@class="sale-attr-wrap"]//div[@class="head" and contains(.,"规格")]/parent::*//div[@class="components-list"]//div[@class="shop-form-item-tips"][{index}]//button'
            )
            self.wait_random_time()
        self.log("otc_goods_spec", "开始填写OTC SKU详情")
        if not self.fill_sku_detail(specs):
            self.log(
                "otc_goods_spec",
                f"fill_sku_detail 失败, error_message={self.error_message}",
            )
            return False
        self.wait_random_time()
        self.log("otc_goods_spec", "OTC销售规格处理完成")
        return True

    # 医药流程
    def handle_medical_process(self, df):
        common_name = df["通用名"]
        brand = df["品牌"]
        product_id = df["商品ID"]
        common_name_option_xpath = medical_select_option_xpath(common_name)
        select_empty_xpath = medical_select_empty_xpath()
        self.log(
            "handle_medical_process",
            f"开始处理医药流程: 通用名={common_name}, 品牌={brand}, 商品ID={product_id}",
        )
        self.log("handle_medical_process", "Step 1/10: 点击通用名输入框")
        self.driver.safe_click(
            '//form[@title="健康通用名"]//div[@class="shop-form-item-tips" and contains(.,"通用名")]//input'
        )
        self.wait_random_time()
        self.log("handle_medical_process", f"Step 2/10: 输入通用名关键词: {common_name}")
        self.driver.safe_type(
            '//form[@title="健康通用名"]//div[@class="shop-form-item-tips" and contains(.,"通用名")]//input',
            common_name,
        )
        self.wait_random_time()
        self.log("handle_medical_process", "Step 3/10: 等待通用名下拉结果或空结果")
        WebDriverWait(self.browser, 10).until(
            ec.any_of(
                ec.visibility_of_element_located(
                    (
                        By.XPATH,
                        common_name_option_xpath,
                    )
                ),
                ec.visibility_of_element_located(
                    (
                        By.XPATH,
                        select_empty_xpath,
                    )
                ),
            )
        )
        if self.driver.doesWebElementExist(select_empty_xpath):
            self.log("handle_medical_process", "Step 3/10: 通用名下拉为空，查询失败")
            self.error_message = "通用名查询失败"
            return False
        self.wait_random_time()
        self.log("handle_medical_process", f"Step 4/10: 选择通用名: {common_name}")
        self.driver.safe_click(common_name_option_xpath)
        self.wait_random_time()
        self.log("handle_medical_process", "Step 5/10: 点击品牌输入框")
        self.driver.safe_click(
            '//form[@title="健康通用名"]//div[@class="shop-form-item-tips" and contains(.,"品牌")]//input'
        )
        self.wait_random_time()
        self.log("handle_medical_process", f"Step 6/10: 输入品牌关键词: {brand}")
        self.driver.safe_type(
            '//form[@title="健康通用名"]//div[@class="shop-form-item-tips" and contains(.,"品牌")]//input',
            brand,
        )
        brand_option_xpath = medical_select_option_xpath(brand, exact=False)
        brand_highlighted_option_xpath = medical_select_highlighted_option_xpath(brand)
        self.wait_random_time()
        self.log("handle_medical_process", "Step 7/10: 等待品牌下拉结果或空结果")
        WebDriverWait(self.browser, 10).until(
            ec.any_of(
                ec.visibility_of_element_located(
                    (
                        By.XPATH,
                        brand_option_xpath,
                    )
                ),
                ec.visibility_of_element_located(
                    (
                        By.XPATH,
                        select_empty_xpath,
                    )
                ),
            )
        )
        if self.driver.doesWebElementExist(select_empty_xpath):
            self.log("handle_medical_process", "Step 7/10: 品牌下拉为空，不存在当前品牌")
            self.error_message = "不存在当前品牌"
            return False
        if not self.driver.doesWebElementExist(brand_highlighted_option_xpath):
            self.log(
                "handle_medical_process",
                "Step 7/10: 品牌候选存在，但未匹配到高亮品牌项",
            )
            self.error_message = "不存在当前品牌"
            return False
        self.wait_random_time()
        self.log("handle_medical_process", f"Step 8/10: 选择品牌: {brand}")
        self.driver.safe_click(brand_highlighted_option_xpath)
        self.wait_random_time()
        self.log("handle_medical_process", "Step 9/10: 点击“我知道了”并填写货号")
        self.driver.find_element('//button[.="我知道了"]').click()
        self.wait_random_time()
        self.driver.find_element('//div[@componentcode="WareItemnum"]//input').send_keys(product_id)
        self.wait_random_time()
        self.log("handle_medical_process", "Step 9.5/10: 填写关键描述(productTag)")
        self.fill_product_tag(product_id)
        self.wait_random_time()
        self.log("handle_medical_process", "Step 10/10: 开始填写基础信息")
        if not self.fill_basic_info(df):
            self.log(
                "handle_medical_process",
                f"Step 10/10: fill_basic_info 失败, error_message={self.error_message}",
            )
            return False
        self.log("handle_medical_process", "Step 10/10: 基础信息填写完成，开始处理规格")
        if not self.rx_goods_spec(df):
            self.log(
                "handle_medical_process",
                f"Step 10/10: rx_goods_spec 失败, error_message={self.error_message}",
            )
            return False
        self.log("handle_medical_process", "医药流程处理完成")
        return True

    def find_matching_standard_product(self, approver_number, product_spec):
        drawer_xpath = standard_product_drawer_xpath()
        eles = self.browser.find_elements(By.XPATH, drawer_xpath + "//tbody/tr")
        self.log("rx_goods_spec", f"标品候选行数: {len(eles)}")
        for ele in eles:
            common_name_text = ele.find_element(
                By.XPATH, './td[2]//div[@class="line2"]'
            ).text
            brand_text = ele.find_element(By.XPATH, "./td[3]").text
            approver_text = ele.find_element(By.XPATH, "./td[4]").text
            spec_text = ele.find_element(By.XPATH, "./td[5]").text
            self.log(
                "rx_goods_spec",
                f"检查标品候选: 通用名={common_name_text}, 品牌={brand_text}, 批准文号={approver_text}, 规格={spec_text}",
            )
            # if common_name_text == df['通用名'] and brand_text == df['品牌'] and
            if approver_number == approver_text and base.getSpecTotal(
                spec_text
            ) == base.getSpecTotal(product_spec):
                return ele
        return None

    def has_standard_product_next_page(self):
        drawer_xpath = standard_product_drawer_xpath()
        next_button_xpath = drawer_xpath + '//button[contains(@class,"btn-next")]'
        if not self.driver.doesWebElementExist(next_button_xpath):
            return False
        next_button = self.browser.find_element(By.XPATH, next_button_xpath)
        return (
            next_button.get_attribute("disabled") is None
            and next_button.get_attribute("aria-disabled") != "true"
        )

    def search_standard_product_by_spec(self, product_spec):
        drawer_xpath = standard_product_drawer_xpath()
        spec_input_xpath = (
            drawer_xpath
            + '//label[normalize-space()="规格"]/following-sibling::div//input'
        )
        query_button_xpath = drawer_xpath + '//button[.//span[normalize-space()="查询"]]'

        self.log("rx_goods_spec", f"第一页未匹配到标品，按规格查询: {product_spec}")
        input_element = self.browser.find_element(By.XPATH, spec_input_xpath)
        input_element.clear()
        input_element.send_keys(str(product_spec))
        self.wait_random_time()
        before_text = self.browser.find_element(
            By.XPATH, drawer_xpath + "//tbody"
        ).text
        self.driver.safe_click(query_button_xpath)
        WebDriverWait(self.browser, 10).until(
            lambda browser: (
                self.driver.doesWebElementExist(drawer_xpath + "//tbody/tr")
                and browser.find_element(By.XPATH, drawer_xpath + "//tbody").text
                != before_text
            )
            or self.driver.doesWebElementExist(
                drawer_xpath
                + '//*[contains(.,"暂无数据") or contains(.,"暂无匹配") or contains(.,"无数据")]'
            )
        )
        self.wait_random_time()
        return self.driver.doesWebElementExist(drawer_xpath + "//tbody/tr")

    def rx_goods_spec(self, df):
        self.log("rx_goods_spec", "开始处理处方药销售规格")
        specs = self.get_spec_data(df)
        approver_number = df["批准文号"]
        self.log(
            "rx_goods_spec",
            f"批准文号={approver_number}, 商品规格={df['商品规格']}, 规格数量={len(specs)}",
        )

        for index, spec in enumerate(specs):
            guige = spec["规格"]
            self.log("rx_goods_spec", f"处理第{index + 1}条规格: {guige}")
            self.driver.safe_click(medical_sales_attribute_input_xpath(index))
            self.driver.wait_for_element(standard_product_drawer_xpath())
            self.log("rx_goods_spec", "标品选择弹窗已打开")
            self.wait_random_time()
            matched_ele = self.find_matching_standard_product(
                approver_number, df["商品规格"]
            )
            if matched_ele is None:
                if self.has_standard_product_next_page():
                    if self.search_standard_product_by_spec(df["商品规格"]):
                        matched_ele = self.find_matching_standard_product(
                            approver_number, df["商品规格"]
                        )
                else:
                    self.log("rx_goods_spec", "无可用下一页，跳过规格查询")
            if matched_ele is None:
                self.error_message = "未匹配对应规格"
                self.log("rx_goods_spec", self.error_message)
                return False
            self.log("rx_goods_spec", "匹配到目标标品，准备勾选")
            matched_ele.find_element(By.XPATH, "./td[1]//input").click()
            self.wait_random_time()
            self.log("rx_goods_spec", "点击保存标品选择")
            self.driver.safe_click(
                standard_product_drawer_xpath() + '//button[.="保存"]'
            )
            self.wait_random_time()
            self.log("rx_goods_spec", f"填写标品设置规格值: {guige}")
            self.driver.safe_type(
                standard_product_setting_input_xpath(),
                str(guige),
            )
            self.wait_random_time()
            self.log("rx_goods_spec", "确认标品设置")
            self.driver.safe_click(
                standard_product_setting_dialog_xpath() + '//button[.="确定"]'
            )
            self.wait_random_time(2, 4)

        # sku详情
        self.log("rx_goods_spec", "开始填写处方药SKU详情")
        if not self.fill_sku_detail(specs):
            self.log(
                "rx_goods_spec",
                f"fill_sku_detail 失败, error_message={self.error_message}",
            )
            return False
        self.log("rx_goods_spec", "处方药销售规格处理完成")
        return True

    def fetch_product_tag(self, product_id):
        """调商品详情接口取 productTag（空格分隔的简短关键词）。

        GET http://service-gateway.internal.jianke.com/products/{productId}
        鉴权 Authorization: Basic base64(mall_app:JKapp.123)，与禁售校验同源。
        productTag 为顶层字符串，如 "Anchuyt 研春堂 氨甲环酸精华液"。
        """
        username = os.getenv("BANNED_CHANNEL_USERNAME", "mall_app")
        password = os.getenv("BANNED_CHANNEL_PASSWORD", "JKapp.123")
        credential = base64.b64encode(f"{username}:{password}".encode()).decode()
        response = requests.get(
            PRODUCT_TAG_API_URL + str(product_id),
            headers={"Authorization": f"Basic {credential}"},
            timeout=10,
        )
        response.raise_for_status()
        tag = (response.json() or {}).get("productTag")
        return str(tag).strip() if tag else ""

    def _find_search_keyword_input(self, timeout=5):
        """定位「…搜索关键词」输入框，找不到返回 None。

        真实 DOM（截图确认）：label 内 <span title="…搜索关键词">，与输入框
        同在 div.jd-form-item；外层容器 class 为 "shop-form-item tips"（空格分隔）。
        多候选依次尝试：span 的 title 最稳，其次 shop-form-item 容器，最后占位符。
        input 可能比相邻字段晚渲染（content 初始是 Vue 注释占位），故轮询等待，
        避免瞬时检查漏判；字段本就不存在时最多等 timeout 秒再跳过。
        """
        candidate_xpaths = (
            # 最稳：label 的 span 带 title="…搜索关键词"，上溯 jd-form-item 取 input
            '//span[contains(@title,"搜索关键词")]/ancestor::div[contains(@class,"jd-form-item")][1]//input',
            # 兜底1：shop-form-item(tips) 容器内含「搜索关键词」
            '//div[contains(@class,"shop-form-item") and contains(.,"搜索关键词")]//input',
            # 兜底2：渲染后 input 的占位符
            '//input[contains(@placeholder,"完整标题")]',
        )
        deadline = time.monotonic() + timeout
        while True:
            for xpath in candidate_xpaths:
                if self.driver.doesWebElementExist(xpath):
                    return self.browser.find_element(By.XPATH, xpath)
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.5)

    def fill_product_tag(self, product_id):
        """把商品详情接口的 productTag 填进「…搜索关键词」输入框。

        先看页面有没有这个输入框：没有（非药/某些类目不渲染）就直接跳过，
        不请求接口；有才调接口取 productTag 回填。接口失败只告警不中断。
        """
        input_element = self._find_search_keyword_input()
        if input_element is None:
            self.log("fill_product_tag", "页面无「搜索关键词」字段，跳过")
            return False
        try:
            tag = self.fetch_product_tag(product_id)
        except Exception as exc:
            self.log("fill_product_tag", f"获取 productTag 失败，跳过: {exc}")
            return False
        if not tag:
            self.log("fill_product_tag", f"商品 {product_id} 无 productTag，跳过")
            return False
        input_element.clear()
        self.wait_random_time()
        input_element.send_keys(tag)
        self.wait_random_time()
        self.log("fill_product_tag", f"已填写搜索关键词: {tag}")
        return True

    def transport(self, df):
        self.log("transport", "开始处理运费模板")
        self.driver.safe_click(
            '//div[@field="transportId"]//span[@class="rcd-input__suffix"]'
        )
        self.wait_random_time()
        self.log("transport", "运费模板处理完成")
        return True

    # 提交并上架
    def publish(self):
        self.log("publish", "开始执行提交并上架")
        self.wait_random_time()
        self.driver.find_element(
            '//div[@class="btn-box"]//button[.="提交并上架"]'
        ).click()
        # WebDriverWait(self.browser, 60).until(ec.visibility_of_element_located(
        #     (By.XPATH, '//div[@class="submit-dialog"]//button[contains(.,"继续发布")]')))
        # self.driver.find_element('//div[@class="submit-dialog"]//button[contains(.,"继续发布")]').click()]
        publishtime = 15
        while True:
            if "success" in self.browser.current_url:
                self.log("publish", f"提交成功，当前URL={self.browser.current_url}")
                self.wait_random_time()
                break
            else:
                self.log(
                    "publish",
                    f"等待发布结果，剩余轮询次数={publishtime}, 当前URL={self.browser.current_url}",
                )
                self.wait_random_time()
                publishtime = publishtime - 1
                if publishtime < 0:
                    self.log("publish", "提交超时，未跳转到success页面")
                    return False
        self.log("publish", "提交并上架流程完成")
        return True


if __name__ == "__main__":
    jd = JDDrug()
    try:
        jd.start()
    except Exception as e:
        print(e)
    finally:
        jd.browser.quit()

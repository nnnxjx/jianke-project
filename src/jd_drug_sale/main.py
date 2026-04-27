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
from common.utils import base
from common.utils.driver import Driver
from common.utils.driver import sincerely_detection, undriver_detection
from common.utils import crypto
import random


class JDDrug:
    # 初始化
    def __init__(self):
        self.dfs = None
        self.platform = 2
        self.browser = undriver_detection()
        self.excel = os.path.join(os.getcwd(), "data", "jd.xlsx")
        self.error_message = ""
        self.max_spec_num = 1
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

    # 开始
    def start(self):
        self.browser.get("https://shop.jd.com/jdm/home/")
        if not self.driver.wait_for_element('//div[@id="app"]', 120):
            print("请先登录京东再操作rpa")
            return

        dfs = base.readFiles(self.excel)
        # 添加结果列
        if "结果" not in dfs.columns:
            dfs["结果"] = ""
        for col in dfs.columns:
            if "." in col:
                parts = col.split(".")
                if len(parts) == 2 and parts[1].isdigit():
                    self.max_spec_num = max(self.max_spec_num, int(parts[1]))
        for index, df in dfs.iterrows():
            try:
                # 跳过已上传的商品
                if pd.notna(df["结果"]) and str(df["结果"]) not in ("", "nan"):
                    continue
                if self.single_process(df):
                    dfs.at[index, "结果"] = "上传成功"
                else:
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

                    dfs.at[index, "结果"] = f"上传失败, {message}"
            except Exception as e:
                dfs.at[index, "结果"] = f"系统错误, {str(e)}"
                print(e)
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
            if not self.catalog_choose(
                first_catalog, second_catalog, third_catalog, fourth_catalog
            ):
                return False
            success = False
            if "非处方药" in second_catalog:
                success = self.handle_otc_process(df)
            else:
                success = self.handle_rx_process(df)
            # category_handlers = {
            #     '非处方药': self.handle_otc_process,
            #     '': self.handle_rx_process,
            # }
            # for category_type, handler in category_handlers.items():
            #     if category_type in second_catalog:
            #         success = handler(df)
            #         break
            if not success:
                return False

            if not self.transport(df):
                return False

            if not self.publish():
                return False
        except Exception as e:
            print(e)
            return False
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
                return False
            if next_column_index is None:
                return True
            try:
                WebDriverWait(self.browser, 20).until(
                    lambda browser: (
                        lambda snapshot: snapshot
                        and snapshot.get("count", 0) > 0
                        and snapshot != next_column_snapshot
                    )(read_column_snapshot(next_column_index))
                )
                return True
            except Exception:
                self.error_message = (
                    f"{level_name}类目已点击，但{next_level_name}类目未加载"
                )
                return False

        # 打开商品发布页面
        self.browser.get("https://wares-jdm.jd.com/ware/categorySelectNew?source=1")
        # 判断页面是否有弹窗 如果有则点击确定来关闭弹窗
        if self.is_alert_present():
            self.browser.switch_to.alert.accept()
        # 等待一个特定的元素在页面上可见。它会等待最多60秒，直到页面上出现xpath为"//div[@class="ware-components__wrap"]"的元素。(类目选择框)
        WebDriverWait(self.browser, 60).until(
            ec.visibility_of_element_located(
                (By.XPATH, '//div[@class="vc-category-select__content"]')
            )
        )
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

    def handle_otc_process(self, df):
        product_spec = df["商品规格"].strip()
        product_id = df["商品ID"]
        approval_no = df["批准文号"].strip()
        WebDriverWait(self.browser, 60).until(
            ec.visibility_of_element_located((By.XPATH, '//div[@class="content-box"]'))
        )
        self.driver.find_element(
            '//label[contains(.,"批准文号")]/./following-sibling::div//input'
        ).send_keys(approval_no)
        self.wait_random_time()
        self.driver.find_element(
            '//label[contains(.,"规格信息")]/./following-sibling::div//div[contains( @class,"rcd-select")]'
        ).click()
        self.wait_random_time()
        specter = self.driver.find_element(
            '//ul[contains(@class,"rcd-select-dropdown__list")]/li[1]'
        ).text.strip()
        if specter == "无可选规格信息" or not self.driver.doesWebElementExist(
            '//ul[contains(@class,"rcd-select-dropdown__list")]/li[contains(.,"'
            + product_spec
            + '")]'
        ):
            self.error_message = "无可选规格信息"
            return False
        self.driver.find_element(
            '//ul[contains(@class,"rcd-select-dropdown__list")]/li[contains(.,"'
            + product_spec
            + '")]'
        ).click()
        self.wait_random_time()
        self.driver.find_element('//button[.="我知道了"]').click()
        self.wait_random_time()
        self.driver.find_element('//div[@title="货号"]//input').send_keys(product_id)
        self.wait_random_time()
        if not self.fill_basic_info(df):
            return False
        self.wait_random_time()
        if not self.otc_goods_spec(df):
            return False
        return True

    def fill_basic_info(self, df):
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
        property_fields = [
            ("使用剂量", "详见说明书", False),
            ("药品剂型", drug_dosage_form, True),
            ("国产/进口", country, True),
            ("剂型", dosage_form, True),
            ("商品类别", goods_type, True),
            ("药品分类", drug_type, True),
            ("库内是否按供应商管理", "是", True),
            ("库内是否按批号管理", "是", True),
        ]

        for field_name, field_value, is_dropdown in property_fields:
            xpath = f'//div[@title="商品属性"]//span[@title="{field_name}"]/parent::*/parent::*/div[@class="rcd-form-item__content"]'
            if self.driver.doesWebElementExist(xpath):
                content_element = self.browser.find_element(By.XPATH, xpath)
                if is_dropdown:
                    if self.driver.doesWebElementExist(
                        f'{xpath}//span[contains(@class,"is-has-model-value")]'
                    ):
                        current_value = content_element.find_element(
                            By.XPATH, './/span[contains(@class,"is-has-model-value")]'
                        ).text
                    else:
                        current_value = ""
                else:
                    current_value = content_element.find_element(
                        By.XPATH, ".//input"
                    ).get_attribute("value")
                if not current_value:
                    if is_dropdown:
                        content_element.find_element(
                            By.XPATH, './/div[@class="adv-select"]'
                        ).click()
                        self.wait_random_time()
                    else:
                        content_element.find_element(By.XPATH, ".//input").send_keys(
                            field_value
                        )
                    self.wait_random_time()
                    if is_dropdown:
                        self.driver.safe_click(
                            f'//div[@aria-hidden="false"]//div[@class="rcd-select-dropdown"]//li[.="{field_value}"]'
                        )
                        self.wait_random_time()

        # 解决系统默认用法用量超长问题
        if self.driver.doesWebElementExist(
            '//div[@title="商品属性"]//span[@title="用法用量"]/parent::*/parent::*/div[@class="rcd-form-item__content"]'
        ):
            useage_text = self.driver.find_element(
                '//div[@title="商品属性"]//span[@title="用法用量"]/parent::*/parent::*/div[@class="rcd-form-item__content"]//input'
            ).get_attribute("value")
            if len(useage_text) >= 25:
                self.driver.find_element(
                    '//div[@title="商品属性"]//span[@title="用法用量"]/parent::*/parent::*/div[@class="rcd-form-item__content"]//input'
                ).clear()
                self.wait_random_time()
                self.driver.find_element(
                    '//div[@title="商品属性"]//span[@title="用法用量"]/parent::*/parent::*/div[@class="rcd-form-item__content"]//input'
                ).send_keys("详情请见说明书，具体情况遵医嘱。")
        return True

    def get_spec_data(self, df):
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
                specs.append(spec_data)
        return specs

    def fill_sku_detail(self, specs):
        self.driver.safe_click('//div[@id="skuTable"]//button[contains(.,"其他信息")]')
        self.driver.wait_for_element(
            '//div[contains(@class,"rcd-popper")]//div[@class="column-item" and contains(.,"商家SKU")]'
        )
        self.wait_random_time()
        if not self.driver.doesWebElementExist(
            '//div[contains(@class,"rcd-popper")]//div[@class="column-item" and contains(.,"商家SKU")]//span[contains(@class,"is-checked")]'
        ):
            self.driver.safe_click(
                '//div[contains(@class,"rcd-popper")]//div[@class="column-item" and contains(.,"商家SKU")]//span[contains(@class,"rcd-checkbox__input")]'
            )
        self.wait_random_time()

        for index, spec in enumerate(specs):
            guige = spec["规格"]
            storage = spec["库存"]
            price = spec["价格"]
            skucode = spec["商家sku"]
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
                    input_element = self.browser.find_element(By.XPATH, xpath)
                    input_element.clear()
                    input_element.send_keys(value)
                    self.wait_random_time()
        return True

    def otc_goods_spec(self, df):
        specs = self.get_spec_data(df)
        for index, spec in enumerate(specs):
            guige = spec["规格"]
            index = index + 1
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
        if not self.fill_sku_detail(specs):
            return False
        self.wait_random_time()
        return True

    def handle_rx_process(self, df):
        common_name = df["通用名"]
        brand = df["品牌"]
        product_id = df["商品ID"]
        self.driver.safe_click(
            '//form[@title="健康通用名"]//div[@class="shop-form-item-tips" and contains(.,"通用名")]//input'
        )
        self.wait_random_time()
        self.driver.safe_type(
            '//form[@title="健康通用名"]//div[@class="shop-form-item-tips" and contains(.,"通用名")]//input',
            common_name,
        )
        self.wait_random_time()
        WebDriverWait(self.browser, 10).until(
            ec.any_of(
                ec.visibility_of_element_located(
                    (
                        By.XPATH,
                        f'//div[contains(@class,"rcd-popper") and @aria-hidden="false"]//ul[contains(@class,"rcd-select-dropdown__list")]/li[.="{common_name}"]',
                    )
                ),
                ec.visibility_of_element_located(
                    (
                        By.XPATH,
                        '//div[contains(@class,"rcd-popper") and @aria-hidden="false"]//div[@class="vc-select-empty"]',
                    )
                ),
            )
        )
        if self.driver.doesWebElementExist(
            '//div[contains(@class,"rcd-popper") and @aria-hidden="false"]//div[@class="vc-select-empty"]'
        ):
            self.error_message = "通用名查询失败"
            return False
        self.wait_random_time()
        self.driver.safe_click(
            f'//div[contains(@class,"rcd-popper") and @aria-hidden="false"]//ul[contains(@class,"rcd-select-dropdown__list")]/li[.="{common_name}"]'
        )
        self.wait_random_time()
        self.driver.safe_click(
            '//form[@title="健康通用名"]//div[@class="shop-form-item-tips" and contains(.,"品牌")]//input'
        )
        self.wait_random_time()
        self.driver.safe_type(
            '//form[@title="健康通用名"]//div[@class="shop-form-item-tips" and contains(.,"品牌")]//input',
            brand,
        )
        self.wait_random_time()
        WebDriverWait(self.browser, 10).until(
            ec.any_of(
                ec.visibility_of_element_located(
                    (
                        By.XPATH,
                        f'//div[contains(@class,"rcd-popper") and @aria-hidden="false"]//ul[contains(@class,"rcd-select-dropdown__list")]//li[contains(.,"{brand}")]',
                    )
                ),
                ec.visibility_of_element_located(
                    (
                        By.XPATH,
                        '//div[contains(@class,"rcd-popper") and @aria-hidden="false"]//p[@class="rcd-select-dropdown__empty"]',
                    )
                ),
            )
        )
        if self.driver.doesWebElementExist(
            '//div[contains(@class,"rcd-popper") and @aria-hidden="false"]//p[@class="rcd-select-dropdown__empty"]'
        ):
            self.error_message = "不存在当前品牌"
            return False
        if not self.driver.doesWebElementExist(
            f'//div[contains(@class,"rcd-popper") and @aria-hidden="false"]//ul[contains(@class,"rcd-select-dropdown__list")]//li//font[contains(., "{brand}") and @style="color:#3768FA"]'
        ):
            self.error_message = "不存在当前品牌"
            return False
        self.wait_random_time()
        self.driver.safe_click(
            f'//div[contains(@class,"rcd-popper") and @aria-hidden="false"]//ul[contains(@class,"rcd-select-dropdown__list")]//li//font[contains(., "{brand}") and @style="color:#3768FA"]/ancestor::li'
        )
        self.wait_random_time()
        self.driver.find_element('//button[.="我知道了"]').click()
        self.wait_random_time()
        self.driver.find_element('//div[@title="货号"]//input').send_keys(product_id)
        self.wait_random_time()
        if not self.fill_basic_info(df):
            return False
        if not self.rx_goods_spec(df):
            return False
        return True

    def rx_goods_spec(self, df):
        specs = self.get_spec_data(df)
        approver_number = df["批准文号"]

        for index, spec in enumerate(specs):
            guige = spec["规格"]
            self.driver.safe_click(
                f'//div[@title="健康销售属性"]//div[@class="rcd-row"]/div[{index + 1}]//input'
            )
            self.driver.wait_for_element(
                '//div[@class="rcd-overlay" and not(contains(@style,"display: none"))]//div[@aria-label="选择标品" and @aria-modal="true"]'
            )
            self.wait_random_time()
            eles = self.browser.find_elements(
                By.XPATH,
                '//div[@class="rcd-overlay" and not(contains(@style,"display: none"))]//div[@aria-label="选择标品" and @aria-modal="true"]//tbody/tr',
            )
            for ele in eles:
                common_name_text = ele.find_element(
                    By.XPATH, './td[2]//div[@class="line2"]'
                ).text
                brand_text = ele.find_element(By.XPATH, "./td[3]").text
                approver_text = ele.find_element(By.XPATH, "./td[4]").text
                spec_text = ele.find_element(By.XPATH, "./td[5]").text
                # if common_name_text == df['通用名'] and brand_text == df['品牌'] and
                if approver_number == approver_text and base.getSpecTotal(
                    spec_text
                ) == base.getSpecTotal(df["商品规格"]):
                    ele.find_element(By.XPATH, "./td[1]//input").click()
                    break
            else:
                self.error_message = "未匹配对应规格"
                return False
            self.wait_random_time()
            self.driver.safe_click(
                '//div[@class="rcd-overlay" and not(contains(@style,"display: none"))]//div[@aria-label="选择标品" and @aria-modal="true"]//button[.="保存"]'
            )
            self.wait_random_time()
            self.driver.safe_type(
                '//div[@class="rcd-overlay" and not(contains(@style,"display: none"))]//div[@aria-label="标品设置" and @aria-modal="true"]//table[@class="rcd-table__body"]//input[@class="rcd-input__inner"]',
                str(guige),
            )
            self.wait_random_time()
            self.driver.safe_click(
                '//div[@class="rcd-overlay" and not(contains(@style,"display: none"))]//div[@aria-label="标品设置" and @aria-modal="true"]//button[.="确定"]'
            )
            self.wait_random_time(2, 4)

        # sku详情
        if not self.fill_sku_detail(specs):
            return False
        return True

    def transport(self, df):
        self.driver.safe_click(
            '//div[@field="transportId"]//span[@class="rcd-input__suffix"]'
        )
        self.wait_random_time()
        return True

    # 提交并上架
    def publish(self):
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
                self.wait_random_time()
                break
            else:
                self.wait_random_time()
                publishtime = publishtime - 1
                if publishtime < 0:
                    return False
        return True


if __name__ == "__main__":
    jd = JDDrug()
    try:
        jd.start()
    except Exception as e:
        print(e)
    finally:
        jd.browser.quit()

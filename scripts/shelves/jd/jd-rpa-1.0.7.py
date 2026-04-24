import time

import pandas as pd
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as ec
from selenium.webdriver.support.ui import WebDriverWait


# 读取excel
def read_files(excel):
    # 使用 xlrd 库打开Excel文件。
    # encoding_override='utf-8' 参数确保读取的Excel文件使用UTF-8编码。
    # wb = xlrd.open_workbook(excel, encoding_override='utf-8')
    # 使用pandas的 read_excel 函数将Excel文件读取为DataFrame。
    # dtype=str 参数确保DataFrame中的所有数据都被读取为字符串类型。
    # header=0 参数指定Excel文件的第一行应该被用作列名。
    # dfs = pd.read_excel(wb, dtype=str, header=0)
    dfs = pd.read_excel(excel, dtype=str, header=0)
    return dfs


# 写回excel
def write_files(excel, dfs: pd.DataFrame):
    with pd.ExcelWriter(excel) as writer:
        dfs.to_excel(writer, index=False, header=True)


class JDDrug:
    # 初始化
    def __init__(self):
        self.dfs = None
        # 创建一个ChromeOptions对象，用于配置Chrome浏览器的设置
        chrome_options = webdriver.ChromeOptions()
        # 添加一个参数到ChromeOptions对象，用于禁用某些浏览器检测技术，以避免被检测到是自动化工具。
        chrome_options.add_argument("disable-blink-features=AutomationControlled")
        # 初始化一个Chrome浏览器实例，并传入之前创建的ChromeOptions对象。
        self.browser = webdriver.Chrome(options=chrome_options)
        # 打开一个名为stealth.min.js的文件。
        with open("./stealth.min.js", "r", encoding="utf-8") as f:
            # 读取JavaScript文件的内容。
            js_code = f.read()
        # 使用Chrome DevTools Protocol (CDP) 命令Page.addScriptToEvaluateOnNewDocument来在浏览器中执行JavaScript代码。
        # 这段代码将在每个新页面加载时执行，防止selenium被认出来,隐藏其特征
        self.browser.execute_cdp_cmd(
            "Page.addScriptToEvaluateOnNewDocument", {"source": js_code}
        )
        # 最大化浏览器窗口。
        self.browser.maximize_window()

    # 登录
    def login(self):
        # 访问京东商城的网址
        self.browser.get("https://shop.jd.com/")
        # 等待2秒，以便页面加载
        time.sleep(2)
        # 进入一个循环，直到当前URL中不包含 passport 字符串，即登录过程已经完成
        while "passport" in self.browser.current_url:
            time.sleep(1)
        else:
            time.sleep(2)
            return True

    # 切换到页面警告框，切换成功说明有警告框返回True，如果页面没有警告框会引发异常返回False
    def is_alert_present(self):
        try:
            # 切换到页面警告框
            self.browser.switch_to.alert
            return True
        except Exception as e:
            return False

    # 获取元素
    def find_element(self, xpath):
        try:
            element = WebDriverWait(self.browser, 30).until(
                ec.element_to_be_clickable((By.XPATH, xpath))
            )
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
                element,
            )
            time.sleep(1)
            return element
        except Exception as e:
            print(e)
            return None

    # 类目选择
    def catalog_choose(
        self,
        first_catalog_name,
        second_catalog_name,
        third_catalog_name,
        fourth_catalog_name,
    ):
        def category_item_xpath(column_index, catalog_name):
            return (
                f'(//div[@class="vc-category-select__content"]/div[contains(@class,"vc-category-column")])[{column_index}]'
                f'//div[contains(@class,"vc-category-column__name") and normalize-space()="{catalog_name}"]'
                '/ancestor::div[contains(@class,"vc-category-column__item")]'
            )

        # 打开商品发布页面
        self.browser.get("https://ware-jdm.jd.com/productlaunch/productIndex?source=1")
        # 判断页面是否有弹窗 如果有则点击确定来关闭弹窗
        if self.is_alert_present():
            self.browser.switch_to.alert.accept()
        # 等待一个特定的元素在页面上可见。它会等待最多60秒，直到页面上出现xpath为"//div[@class="ware-components__wrap"]"的元素。(类目选择框)
        WebDriverWait(self.browser, 60).until(
            ec.visibility_of_element_located(
                (By.XPATH, '//div[@class="ware-components__wrap"]')
            )
        )

        self.find_element(category_item_xpath(1, first_catalog_name)).click()
        time.sleep(0.5)
        self.find_element(category_item_xpath(2, second_catalog_name)).click()
        time.sleep(0.5)
        self.find_element(category_item_xpath(3, third_catalog_name)).click()
        time.sleep(0.5)
        if str(fourth_catalog_name) != "nan":
            self.find_element(category_item_xpath(4, fourth_catalog_name)).click()
            time.sleep(0.5)
        self.find_element('//button[contains(@class,"el-button--primary")]').click()

    # 元素是否存在
    def is_present(self, xpath):
        try:
            element = self.browser.find_element(By.XPATH, xpath)
            return True
        except Exception:
            return False

    # 1.商品信息
    def approval_choose(self, row, approval_no, product_spec):
        WebDriverWait(self.browser, 60).until(
            ec.visibility_of_element_located((By.XPATH, '//div[@class="content"]'))
        )
        self.find_element(
            '//label[contains(.,"批准文号")]/./following-sibling::div//input'
        ).send_keys(approval_no)
        time.sleep(1)
        self.find_element(
            '//label[contains(.,"规格信息")]/./following-sibling::div//div[contains( @class,"rcd-select")]'
        ).click()
        time.sleep(1)
        specter = self.find_element(
            '//ul[contains(@class,"rcd-select-dropdown__list")]/li[1]'
        ).text.strip()
        if specter == "无可选规格信息" or not self.is_present(
            '//ul[contains(@class,"rcd-select-dropdown__list")]/li[contains(.,"'
            + product_spec
            + '")]'
        ):
            self.dfs.loc[row, "备注"] = "无可选规格信息"
            write_files("jd.xlsx", self.dfs)
            return False
        time.sleep(1)
        self.find_element(
            '//ul[contains(@class,"rcd-select-dropdown__list")]/li[contains(.,"'
            + product_spec
            + '")]'
        ).click()
        self.find_element('//button[.="我知道了"]').click()
        return True

    # 填写货号
    def foundation_input(self, product_id):
        self.find_element(
            '//label[contains(.,"货号")]/./following-sibling::div//input'
        ).send_keys(product_id)

    # 填写[库内是否按批号管理]、[库内是否按批号管理]
    def warehouse_choose(self):
        # 商品属性-库内是否按批号管理
        if self.is_present('//label[contains(.,"库内是否按批号管理")]'):
            self.find_element(
                '//label[contains(.,"库内是否按批号管理")]/./following-sibling::div//div[contains( @class,"rcd-select")]'
            ).click()
            time.sleep(1)
            self.find_element(
                '//div[@aria-hidden="false"]//ul[contains(@class,"rcd-select-dropdown__list")]/li[contains(.,"是")]'
            ).click()
        if self.is_present('//label[contains(.,"库内是否按供应商管理")]'):
            # 商品属性-库内是否按供应商管理
            self.find_element(
                '//label[contains(.,"库内是否按供应商管理")]/./following-sibling::div//div[contains( @class,"rcd-select")]'
            ).click()
            time.sleep(1)
            self.find_element(
                '//div[@aria-hidden="false"]//ul[contains(@class,"rcd-select-dropdown__list")]/li[contains(.,"是")]'
            ).click()

    # 填写2.规格描述
    def price_input(self, jd_price, storage, product_id, second_catalog):
        # 销售属性-京东价(元)
        self.find_element('//div[@field="jdPrice"]//input').send_keys(jd_price)

        # 销售属性-规格
        if second_catalog == "非处方药":
            # 销售属性-颜色
            self.find_element(
                '//div[@field="skus"]//input[@class="rcd-input__inner"]'
            ).send_keys("1盒装")
            self.find_element('//span[contains(.,"销售属性")]').click()
        else:
            # 销售属性-颜色
            self.find_element(
                '//div[@field="skus"]//input[@class="rcd-input__inner"]'
            ).send_keys("1")
            # 销售属性-颜色-下拉框
            self.find_element(
                '//div[@field="skus"]//div[contains(@class, "rcd-select")]'
            ).click()
            # 销售属性-选择盒装
            self.find_element(
                '//ul[contains(@class,"rcd-select-dropdown__list")]/li[.="盒装"]'
            ).click()

        # 销售属性-复用SPU主图
        self.find_element('//div[@field="skus"]//button[.="复用SPU主图"]').click()

        # SKU详情-右上角其他信息
        self.find_element(
            '//div[@id="skuTable"]//button[contains(.,"其他信息")]'
        ).click()
        time.sleep(1)
        # SKU详情-右上角其他信息-勾选[商家SKU]
        self.find_element(
            '//label[@class="rcd-checkbox" and contains(.,"商家SKU")]'
        ).click()

        # SKU详情-京东价(元)
        self.find_element(
            '//div[contains(@class,"jd-pro-v-table-base")]//div[@class="shop-jd-price"]//input'
        ).send_keys(jd_price)
        # SKU详情-库存
        self.find_element(
            '//div[contains(@class,"jd-pro-v-table-base")]//div[@class="shop-inventory"]//input'
        ).send_keys(storage)
        # SKU详情-商家SKU
        self.find_element(
            '//div[contains(@class,"jd-pro-v-table-base")]//div[@class="shop-sku"]//input'
        ).send_keys(product_id)
        # 商品详情
        self.find_element(
            '//div[@field="productDesc"]//div[@contenteditable="true"]'
        ).send_keys("详见说明书")

    # 提交并上架
    def publish(self):
        time.sleep(1)
        self.find_element('//div[@class="btn-box"]//button[.="提交并上架"]').click()
        # WebDriverWait(self.browser, 60).until(ec.visibility_of_element_located(
        #     (By.XPATH, '//div[@class="submit-dialog"]//button[contains(.,"继续发布")]')))
        # self.find_element('//div[@class="submit-dialog"]//button[contains(.,"继续发布")]').click()]
        publishtime = 15
        while True:
            if "success" in self.browser.current_url:
                break
            else:
                time.sleep(1)
                publishtime = publishtime - 1
                if publishtime < 0:
                    break

    # 开始
    def start(self):
        self.login()
        self.dfs = read_files("jd.xlsx")
        for index, df in self.dfs.iterrows():
            try:
                first_catalog, second_catalog, third_catalog, fourth_catalog = (
                    df["一级类目"],
                    df["二级类目"],
                    df["三级类目"],
                    df["四级类目"],
                )
                product_id = df["商品ID"]
                common_title = df["通用名"]
                approval_no = df["批准文号"]
                product_spec = df["规格"]
                jd_price = df["价格"]
                storage = df["库存"]
                self.catalog_choose(
                    first_catalog, second_catalog, third_catalog, fourth_catalog
                )
                if not self.approval_choose(index, approval_no, product_spec):
                    continue
                self.foundation_input(product_id)
                self.warehouse_choose()
                self.price_input(jd_price, storage, product_id, second_catalog)
                self.publish()
            except Exception as e:
                print(e)

    def login(self):
        self.browser.get("https://work.jianke-inc.com/rpalogin")
        WebDriverWait(self.browser, 60 * 2).until(
            ec.visibility_of_element_located((By.XPATH, '//div[@class="login"]'))
        )
        self.checkDevTools()
        self.deleteEle('//span[@class="rcd-input__suffix"]')
        loginData = self.browser.execute_script(
            'return window.localStorage.getItem("rpaLogin");'
        )
        self.utils.find_element(
            '//div[contains(@class,"password__form-item")][1]//input',
            loginData["username"],
        )
        self.utils.find_element(
            '//div[contains(@class,"password__form-item")][2]//input',
            loginData["password"],
        )
        self.utils.find_element('//button[contains(@class,"password__submit")]').click()
        WebDriverWait(self.browser, 60 * 2).until(
            ec.visibility_of_element_located((By.XPATH, "//todo"))
        )
        self.start()

    def deleteEle(self, xpath):
        self.browser.execute_scrip(
            'var ele = document.evaluate("'
            + xpath
            + '",document).iterateNext();ele.parentNode.removeChild(ele);'
        )

    def checkDevTools(self):
        self.browser.execute_script(
            "document.oncontextmenu = function () {return false;};"
        )
        self.browser.execute_script(
            "document.onkeydown = function (e) {if (e.keyCode === 123) {return false;}};"
        )
        self.browser.execute_script(
            'setInterval(function () {if (typeof console.clear !== "undefined") {location.reload();}}, 1000);'
        )


if __name__ == "__main__":
    jd = JDDrug()
    jd.login()
    jd.browser.close()

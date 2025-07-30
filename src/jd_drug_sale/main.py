import sys
import os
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
from common.utils.driver import sincerely_detection
from common.utils import crypto

class JDDrug:
    # 初始化
    def __init__(self):
        self.dfs = None
        self.platform =2
        self.browser = sincerely_detection()
        self.excel = os.path.join(os.getcwd(), 'data', 'jd.xlsx')
        self.error_message = ''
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

    # 类目选择
    def catalog_choose(self, first_catalog_name, second_catalog_name, third_catalog_name, fourth_catalog_name):
        # 打开商品发布页面
        self.browser.get('https://ware-jdm.jd.com/productLauchNew/productLauchNew?source=1')
        # 判断页面是否有弹窗 如果有则点击确定来关闭弹窗
        if self.is_alert_present():
            self.browser.switch_to.alert.accept()
        # 等待一个特定的元素在页面上可见。它会等待最多60秒，直到页面上出现xpath为"//div[@class="ware-components__wrap"]"的元素。(类目选择框)
        WebDriverWait(self.browser, 60).until(
            ec.visibility_of_element_located((By.XPATH, '//div[@class="ware-components__wrap"]')))

        self.driver.find_element(
            '//div[@class="vc-category-select__content"]/div[1]//div[@class="vc-category-column__item" and .="' + first_catalog_name + '"]').click()
        time.sleep(0.5)
        self.driver.find_element(
            '//div[@class="vc-category-select__content"]/div[2]//div[@class="vc-category-column__item" and .="' + second_catalog_name + '"]').click()
        time.sleep(0.5)
        self.driver.find_element(
            '//div[@class="vc-category-select__content"]/div[3]//div[@class="vc-category-column__item" and .="' + third_catalog_name + '"]').click()
        time.sleep(0.5)
        if str(fourth_catalog_name) != 'nan':
            self.driver.find_element(
                '//div[@class="vc-category-select__content"]/div[4]//div[@class="vc-category-column__item" and .="' + fourth_catalog_name + '"]').click()
            time.sleep(0.5)
        self.driver.find_element('//button[contains(@class,"el-button--primary") and contains(.,"下一步")]').click()
        return True
    # 元素是否存在
    def is_present(self, xpath):
        try:
            element = self.browser.find_element(By.XPATH, xpath)
            return True
        except Exception:
            return False

    def handle_otc_process(self, df):
        product_spec = df['规格信息'].strip()
        WebDriverWait(self.browser, 60).until(ec.visibility_of_element_located((By.XPATH, '//div[@class="content-box"]')))
        self.driver.find_element('//label[contains(.,"批准文号")]/./following-sibling::div//input').send_keys(approval_no)
        time.sleep(1)
        self.driver.find_element(
            '//label[contains(.,"规格信息")]/./following-sibling::div//div[contains( @class,"rcd-select")]').click()
        time.sleep(1)
        specter = self.driver.find_element('//ul[contains(@class,"rcd-select-dropdown__list")]/li[1]').text.strip()
        if specter == '无可选规格信息' or not self.driver.doesWebElementExist(
                '//ul[contains(@class,"rcd-select-dropdown__list")]/li[contains(.,"' + product_spec + '")]'):
            self.error_message = '无可选规格信息'
            return False
        self.driver.find_element(
            '//ul[contains(@class,"rcd-select-dropdown__list")]/li[contains(.,"' + product_spec + '")]').click()
        time.sleep(1)
        self.driver.find_element('//button[.="我知道了"]').click()
        time.sleep(1)
        self.driver.find_element('//div[@title="货号"]//input').send_keys(product_id)
        time.sleep(1)
        if not self.fill_otc_basic_info(df):
            return False
        return True
        
    def fill_otc_basic_info(self, df):
        # 商品信息
        drug_dosage_form = df['药品剂型'].strip()
        country = df['国产/进口'].strip()
        dosage_form = df['剂型'].strip()
        goods_type = df['商品类别'].strip()
        drug_type = df['药品分类'].strip()
        property_fields = [
            ('药品剂型', drug_dosage_form, True),
            ('国产/进口', country, True),
            ('剂型', dosage_form, True),
            ('商品类别', goods_type, True),
            ('药品分类', drug_type, True),
        ]
        
        for field_name, field_value, is_dropdown in property_fields:
            xpath = f'//div[@title="属性信息"]//span[@title="{field_name}"]/parent::*/parent::*/div[@class="rcd-form-item__content"]//input'
            if self.driver.doesWebElementExist(xpath):
                input_element = self.browser.find_element(By.XPATH, xpath)
                current_value = input_element.get_attribute('value')
                if not current_value:
                    if is_dropdown:
                        input_element.click()
                        time.sleep(1)
                    input_element.send_keys(field_value)
                    time.sleep(1)
                    if is_dropdown:
                        self.driver.safe_click(f'//div[@aria-hidden="false"]//div[@class="rcd-select-dropdown"]//li[.="{field_value}"]')
                        time.sleep(1)

        return True
    # 填写货号
    def foundation_input(self, product_id):
        
        return True
    # 填写[库内是否按批号管理]、[库内是否按批号管理]
    def warehouse_choose(self):
        # 商品属性-库内是否按批号管理
        if self.is_present('//label[contains(.,"库内是否按批号管理")]'):
            self.driver.find_element(
                '//label[contains(.,"库内是否按批号管理")]/./following-sibling::div//div[contains( @class,"rcd-select")]').click()
            time.sleep(1)
            self.driver.find_element(
                '//div[@aria-hidden="false"]//ul[contains(@class,"rcd-select-dropdown__list")]/li[contains(.,"是")]').click()
        if self.is_present('//label[contains(.,"库内是否按供应商管理")]'):
            # 商品属性-库内是否按供应商管理
            self.driver.find_element(
                '//label[contains(.,"库内是否按供应商管理")]/./following-sibling::div//div[contains( @class,"rcd-select")]').click()
            time.sleep(1)
            self.driver.find_element(
                '//div[@aria-hidden="false"]//ul[contains(@class,"rcd-select-dropdown__list")]/li[contains(.,"是")]').click()

    # 填写2.规格描述
    def price_input(self, jd_price, storage, product_id, second_catalog):
        # 销售属性-京东价(元)
        self.driver.find_element('//div[@field="jdPrice"]//input').send_keys(jd_price)

        # 销售属性-规格
        if second_catalog == '非处方药':
            # 销售属性-颜色
            self.driver.find_element('//div[@field="skus"]//input[@class="rcd-input__inner"]').send_keys('1盒装')
            self.driver.find_element('//span[contains(.,"销售属性")]').click()
        else:
            # 销售属性-颜色
            self.driver.find_element('//div[@field="skus"]//input[@class="rcd-input__inner"]').send_keys('1')
            # 销售属性-颜色-下拉框
            self.driver.find_element('//div[@field="skus"]//div[contains(@class, "rcd-select")]').click()
            # 销售属性-选择盒装
            self.driver.find_element('//ul[contains(@class,"rcd-select-dropdown__list")]/li[.="盒装"]').click()

        # 销售属性-复用SPU主图
        self.driver.find_element('//div[@field="skus"]//button[.="复用SPU主图"]').click()

        # SKU详情-右上角其他信息
        self.driver.find_element('//div[@id="skuTable"]//button[contains(.,"其他信息")]').click()
        time.sleep(1)
        # SKU详情-右上角其他信息-勾选[商家SKU]
        self.driver.find_element('//label[@class="rcd-checkbox" and contains(.,"商家SKU")]').click()

        # SKU详情-京东价(元)
        self.driver.find_element(
            '//div[contains(@class,"jd-pro-v-table-base")]//div[@class="shop-jd-price"]//input').send_keys(jd_price)
        # SKU详情-库存
        self.driver.find_element(
            '//div[contains(@class,"jd-pro-v-table-base")]//div[@class="shop-inventory"]//input').send_keys(storage)
        # SKU详情-商家SKU
        self.driver.find_element('//div[contains(@class,"jd-pro-v-table-base")]//div[@class="shop-sku"]//input').send_keys(
            product_id)
        # 商品详情
        self.driver.find_element('//div[@field="productDesc"]//div[@contenteditable="true"]').send_keys('详见说明书')

    # 提交并上架
    def publish(self):
        time.sleep(1)
        self.driver.find_element('//div[@class="btn-box"]//button[.="提交并上架"]').click()
        # WebDriverWait(self.browser, 60).until(ec.visibility_of_element_located(
        #     (By.XPATH, '//div[@class="submit-dialog"]//button[contains(.,"继续发布")]')))
        # self.driver.find_element('//div[@class="submit-dialog"]//button[contains(.,"继续发布")]').click()]
        publishtime = 15
        while True:
            if 'success' in self.browser.current_url:
                break
            else:
                time.sleep(1)
                publishtime = publishtime - 1
                if(publishtime < 0 ):
                    break


    # 开始
    def start(self):
        self.browser.get('https://shop.jd.com/jdm/home/')
        if self.driver.wait_for_element('//div[@id="app"]', 120):
            print('请先登录京东再操作rpa')
            return
        
        dfs = base.readFiles(self.excel)
        for index, df in dfs.iterrows():
            try:
                if self.single_process(df):
                    dfs.at[index, '结果'] = '上传成功'
                else:
                    message = '未知错误'
                    if self.error_message:
                        message = self.error_message
                    dfs.at[index, '结果'] = f'上传失败, {message}'
            except Exception as e:
                dfs.at[index, '结果'] = f'系统错误, {str(e)}'
                print(e)
            dfs.to_excel(self.excel, index=False)

    def single_process(self, df):
        try:
            first_catalog, second_catalog, third_catalog, fourth_catalog = df['一级类目'], df['二级类目'], df[
                '三级类目'], df['四级类目']
            product_id = df['商品ID']
            common_title = df['通用名']
            approval_no = df['批准文号']
            product_spec = df['规格']
            jd_price = df['价格']
            storage = df['库存']
            if not self.catalog_choose(first_catalog, second_catalog, third_catalog, fourth_catalog):
                return False
            category_handlers = {
                'OTC': self.handle_otc_process,
                '处方': self.handle_rx_process,
            }
            if not self.foundation_input(product_id):
                return False
            if not self.warehouse_choose():
                return False
            if not self.price_input(jd_price, storage, product_id, second_catalog):
                return False
            if not self.publish():
                return False
        except Exception as e:
            print(e)
            return False
        return True

if __name__ == '__main__':
    jd = JDDrug()
    jd.start()
    jd.browser.quit()

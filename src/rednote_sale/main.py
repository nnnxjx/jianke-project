from contextlib import redirect_stderr
import sys
import os
curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)
from selenium.webdriver import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.keys import Keys
from common.utils import base
from common.service.service import getProduct
from common.utils.driver import sincerely_detection, Driver
import time
import pandas as pd

class RedNote_Sale:
    def __init__(self):
        self.browser = sincerely_detection()
        # 创建一个ChromeOptions对象，用于配置Chrome浏览器的设置
        self.driver = Driver(self.browser)
        self.excel = os.path.join(os.getcwd(), 'data', 'rednote.xlsx')

    def login():
        print('login')

    def upload_images(self, productData):
        self.driver.find_element('//div[@class="d-drawer-content"]//button[contains(.,"上传本地图片")]').click()
        itemimages = base.getItemImages(
            productData['images'], productData.get('product', {}).get('isRX', False)
        )
        for itemimage in itemimages:
            location_url = base.downloadImgByUrl(itemimage)
            self.browser.find_element(By.XPATH, '//input[@class="d-upload__input"]').send_keys(os.path.abspath(location_url))
            time.sleep(0.5)
            # self.browser.find_element('//div[@class="material-upload"]//button[contains(.,"继续上传")]').click()
        self.driver.find_element('//h6[.="本地上传"]/parent::*/parent::*//div[@class="d-drawer-footer"]//button[contains(.,"确认")]').click()
    
    
    
    def start(self):
        dfs = base.readFiles(self.excel)
        if '结果' not in dfs.columns:
            dfs['结果']= ''
        self.browser.get('https://ark.xiaohongshu.com/app-system/home')
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="root-menu-wrapper"]')), message='请先登录系统账号')
        self.driver.find_element('//div[@id="root-menu-wrapper"]//span[@class="menu-wrap" and .="发布商品"]').click()
        window_handles = self.browser.window_handles
        self.browser.switch_to.window(window_handles[-1])
        # WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="single-spa-itemark"]')), message='请先登录系统账号')
        for index, row in dfs.iterrows():
            try:
                self.browser.get('https://ark.xiaohongshu.com/app-item/good/create')
                WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="single-spa-itemark"]')), message='请先登录系统账号')
                if pd.notna(row['结果']) and str(row['结果']) not in ('', 'nan'):
                    continue
                productId = row['商品ID']
                productData = getProduct(productId)
                self.slave(row, productData)
                time.sleep(1)
                WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="BasicInfo"]')))
                self.basic_info(row, productData)
                time.sleep(0.5)
                self.price_storage(row, productData)
                time.sleep(2)
                # self.browser.execute_script("arguments[0].click();", self.driver.find_element('//div[@class="action-bar"]//button[contains(.,"提交商品")]'))
                self.driver.find_element('//div[@class="action-bar"]//button[contains(.,"提交商品")]').click()
                wait_for_submit = 0
                while(True):
                    if self.driver.doesWebElementExist('//div[@class="d-result"]//h6[contains(.,"商品发布成功")]'):
                        break
                    time.sleep(1)
                    wait_for_submit = wait_for_submit + 1
                    if wait_for_submit > 10:
                        break
                if wait_for_submit > 10:
                    error_message = self.driver.find_element('//div[@class="assistant-result-layout error"]').text if self.driver.doesWebElementExist('//div[@class="assistant-result-layout error"]') else '未知错误'
                    dfs.at[index, '结果'] = error_message
                else:
                    dfs.at[index, '结果'] = '成功'
                dfs.to_excel(self.excel, index=False)
            except Exception as e:
                error_message = self.driver.find_element('//div[@class="assistant-result-layout error"]').text if self.driver.doesWebElementExist('//div[@class="assistant-result-layout error"]') else e
                dfs.at[index, '结果'] = error_message
                dfs.to_excel(self.excel, index=False)



    def slave(self, df, productData):
        self.driver.find_element('//div[@class="upload-list"]//div[contains(@class, "upload-trigger_container")]').click()
        time.sleep(0.5)

        self.upload_images(productData)
        # product_name = productData['product']['productName']
        product_name = df['商品名称']
        self.driver.find_element('//div[@id="anchor-cell-itemName"]//input').send_keys(product_name)
        self.driver.element_blur()
        time.sleep(1)
        self.driver.find_element('//div[@class="action-bar"]//button').click()

        
    def basic_info(self, df ,productData):
        #类目属性
        self.driver.find_element('//div[@class="BasicInfo"]//div[@id="anchor-cell-properties-5e13258e4c893d000179d605"]//div[contains(@class,"d-select-wrapper")]').click()
        approval_number = productData['product']['approvalNumber']
        time.sleep(1)
        approval_input = self.driver.find_element('//input[@placeholder="请输入属性名称，回车即添加"]')
        time.sleep(0.5)
        approval_input.click()
        time.sleep(0.5)
        approval_input.send_keys(approval_number)
        time.sleep(0.5)
        approval_input.send_keys(Keys.ENTER)
        #货号
        self.driver.find_element('//div[@class="BasicInfo"]//div[@id="anchor-cell-properties-articleNo"]//input').send_keys(df['商品ID'])
        
        #详情页图片
        self.driver.find_element('//div[@class="ImageTextInfo"]//span[contains(., "从商品主图填入")]').click()

    def price_storage(self, df, productData):
        productId,price,marketprice ,storage =df['商品ID'] ,df['售价'], df['市场价'] ,df['库存']
        #规格
        self.driver.find_element('//div[@class="SaleInfo"]//div[@id="商品规格-规格"]//input[@class="d-text"]').send_keys('1盒装')
        self.driver.element_blur()
        #售价
        self.driver.find_element('//div[@class="SaleInfo"]//div[@id="anchor-cell-价格及库存-sku-2-售价"]//input').send_keys(price)
        #市场价
        self.driver.find_element('//div[@class="SaleInfo"]//div[@id="anchor-cell-价格及库存-sku-2-市场价"]//input').send_keys(marketprice)
        #库存
        self.driver.find_element('//div[@class="SaleInfo"]//div[@id="anchor-cell-价格及库存-sku-2-库存"]//input').send_keys(storage)
        #商家编码
        self.driver.find_element('//div[@class="SaleInfo"]//div[@id="anchor-cell-价格及库存-sku-2-商家编码"]//input').send_keys(productId)

        #运费
        self.driver.find_element('//div[@class="ServiceInfo"]//div[@id="anchor-cell-shippingTemplateId"]//div[contains(@class,"d-select-wrapper")]').click()
        time.sleep(0.5)
        self.driver.find_element('//div[@class="d-dropdown-wrapper"]//div[@class="d-grid-item" and .="默认运费"]').click()
        time.sleep(0.5)
        self.driver.find_element('//div[@id="anchor-cell-shippingGrossWeight"]//input').send_keys('1')
        time.sleep(0.5)
        self.driver.element_blur()

if __name__== '__main__':
    rednote = RedNote_Sale()
    rednote.start()
    rednote.browser.quit()
    # try:
    #     rednote.start()
    #     time.sleep(1000)
    # except Exception as e:
    #     print(f"发生错误: {e}")
    # finally:
    #     rednote.browser.quit()
 

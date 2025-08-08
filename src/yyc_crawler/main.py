import sys
import os
curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)
import time
import pandas as pd
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from common.utils import base
from common.utils.driver import Driver
from common.utils.driver import detection
from common.utils.price import Price_Util
import json
from common.service import price_service
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.keys import Keys

if getattr(sys, 'frozen', False):  # 如果是打包后的 exe
    base_path = sys._MEIPASS  # PyInstaller 的临时解压目录
    config_file_path = os.path.join(os.path.dirname(sys.executable), "config.json")
else:
    base_path = os.path.dirname(__file__)
    config_file_path = os.path.join(base_path, "config.json")
print(config_file_path)
# 读取配置文件函数
def read_config():
    try:
        with open(config_file_path, 'r', encoding='utf-8') as file:
            config = json.load(file)
            print("读取配置文件:", config)
            return config
    except Exception as e:
        print(f"读取配置文件失败: {e}")
        return None
#1药城
class YYC_Crawler:
    # 初始化
    def __init__(self):
        self.browser = detection('yycuser')

        # 创建一个ChromeOptions对象，用于配置Chrome浏览器的设置
        self.driver = Driver(self.browser)
        self.config = read_config()
        self.password = self.config.get('password')
        self.username = self.config.get('username')
        self.shardIndex = self.config.get('shardIndex')
        self.shardTotal = self.config.get('shardTotal')

        self.platform = '壹药城'
        self.stockTest = 10000
    
    def login(self):
        # self.browser.get('https://mall.yaoex.com/login')
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//input[@id="username"]')))
        self.driver.find_element('//input[@id="username"]').send_keys(self.username)
        self.driver.find_element('//input[@id="password"]').send_keys(self.password)
        time.sleep(1)
       #todo 验证码
        actions = ActionChains(self.browser)
        actions.move_to_element(self.driver.find_element('//*[@id="captcha-box"]')).click().perform() # 按下 Enter 键
        time.sleep(1)
        self.driver.find_element('//input[@id="login-btn"]').click()
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//input[@id="search2"]')))

    def start(self):
        self.browser.get('https://mall.yaoex.com/v2/pages/#/product/search?catId=8&catName=%E8%83%83%E8%82%A0%E9%81%93')
        time.sleep(2)
        if not self.driver.wait_for_element('//div[@class="search-container"]//input', 10):
            self.login()
            time.sleep(2)
            self.browser.get('https://mall.yaoex.com/v2/pages/#/product/search?catId=8&catName=%E8%83%83%E8%82%A0%E9%81%93')
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="search-container"]//input')))
        products = price_service.getWaitTaskProducts(self.platform, self.shardIndex, self.shardTotal)

        # searchXpath= '//input[@id="search2"]'
        # searchButtonXpath = '//div[@class="header-bg"]//button[@class="seach-img"]'
        for product in products:
            result = {
                'platform': self.platform, #平台名称
                'productCode':product['product_code'], #商品编码
                'taskid': product['id'], #任务id
                'productName': product['product_name'], #商品名称
                'brand': product['brand'], #品牌
                'packing': product['packing'], #规格
                'prices':[]
            }
            self.driver.closeMoreHandles()
            
            product['packing'] = product['packing'].replace('片', '').replace('丸', '')
            keywords =  product['brand'] + ' ' + product['product_name']
            # self.driver.find_element(searchXpath).clear()
            self.driver.find_element('//div[@class="search-container"]//input').send_keys(Keys.CONTROL+'a')
            self.driver.find_element('//div[@class="search-container"]//input').send_keys(keywords)
            self.driver.find_element('//div[@class="search-container"]//button').click()
            time.sleep(1)
            self.guide()
            self.list(result, product['brand'], product['product_name'], product['packing'])
            price_service.reportPriceData(result)
        # self.driver.find_element('//div[@class="operation-bar"]//label[contains(.,"价格")]').click()
        # time.sleep(1)
        # self.list()
        # self.driver.find_element('//div[@class="operation-bar"]//label[contains(.,"销量")]').click()
        # time.sleep(1)
        # self.list()

    def guide(self):
        return



    def list(self, result, brand, product_name, packing):
        time.sleep(1)
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="commodity-list"]')))
        drug_eles = self.browser.find_elements(By.XPATH, '//div[@class="pages-commodity-list"]/div')
        if drug_eles == None or len(drug_eles) == 0:
            return
        count = 0
        for drug_ele in drug_eles:
          if(count>=5):
              return
          title = drug_ele.find_element(By.XPATH,'.//div[@class="pages-commodity-card__title"]').text
          desc = drug_ele.find_element(By.XPATH, './/div[@class="pages-commodity-card__spec"]').text
          if Price_Util().durg_check(title + desc, brand, product_name, packing):
              count = count +1
              self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", drug_ele)
              drug_ele.find_element(By.XPATH, './/div[@class="pages-commodity-card__title"]').click()
              time.sleep(1)
              data = self.detailpage()
              window_handles = self.browser.window_handles
              self.browser.switch_to.window(window_handles[0])
              result['prices'].append(data)
  
    def detailpage(self):
      window_handles = self.browser.window_handles
      while len(window_handles)<2:
          time.sleep(1)
          window_handles = self.browser.window_handles
      self.browser.switch_to.window(window_handles[-1])
      data = {
          'purchasePrice': 0, #采购价
          'approvalNumber': '', #批准文号
          'packing': '', #规格
          'manufacturer':'', #生产厂家
          'massDate': '',  #有效期至
          'manufacturingDate': '', #生产日期
          'isStockLimit': True, #是否有库存上限
          'stock': 0, #库存
          'supplier': '', #供应商
          'url': '', #url
          'title': '' #标题
      }
      time.sleep(1)
      WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="yaoex-product-info_container"]')))
      data['purchasePrice'] = self.driver.find_element('//div[@class="cur-price"]//span[@class="ant-statistic-content-value"]').text if self.driver.doesWebElementExist('//div[@class="cur-price"]//span[@class="ant-statistic-content-value"]') else 0
      data['approvalNumber'] = self.driver.find_element('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"批准文号")]/div[2]').text if self.driver.doesWebElementExist('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"批准文号")]/div[2]') else ''
      data['packing'] = self.driver.find_element('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"规格")]/div[2]').text if self.driver.doesWebElementExist('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"规格")]/div[2]') else ''
      data['manufacturer'] = self.driver.find_element('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"生产厂家")]/div[2]').text if self.driver.doesWebElementExist('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"生产厂家")]/div[2]') else ''
      data['massDate'] = self.driver.find_element('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"有效期至")]/div[2]').text if self.driver.doesWebElementExist('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"有效期至")]/div[2]') else ''
      data['manufacturingDate'] = self.driver.find_element('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"生产日期")]/div[2]').text if self.driver.doesWebElementExist('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"生产日期")]/div[2]') else ''
      data['supplier'] = self.driver.find_element('//div[@class="yaoex-store-detail"]//div[@class="title"]').text if self.driver.doesWebElementExist('//div[@class="yaoex-store-detail"]//div[@class="title"]') else ''
      data['url'] = self.browser.current_url
      data['title'] = self.driver.find_element('//div[@class="yaoex-product-detail__title"]').text if self.driver.doesWebElementExist('//div[@class="yaoex-product-detail__title"]') else ''
      if self.driver.doesWebElementExist('//input[@role="spinbutton" and @disabled="disabled"]'):
        data['isStockLimit'] = True
        data['stock'] = 0
      else:
        self.driver.find_element('//input[@role="spinbutton"]').clear()
        self.driver.find_element('//input[@role="spinbutton"]').send_keys('0000')
        self.driver.clickBlankArea()
        time.sleep(0.5)
        #   self.driver.find_element('//div[@aria-label="Increase Value"]').click()
        data['stock'] = int(self.browser.execute_script('return document.querySelector(\'input[role="spinbutton"\').value'))
        if data['stock'] == self.stockTest:
            data['isStockLimit'] = False
            data['stock'] = 0
      self.browser.close()
      return data


if __name__ == '__main__':
    yyc = YYC_Crawler()
    try:
        yyc.start()
    except Exception as e:
        # time.sleep(600)
        print(e)
    finally:
        yyc.browser.quit()

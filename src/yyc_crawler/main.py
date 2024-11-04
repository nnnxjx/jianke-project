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
#1药城
class YYC_Crawler:
    # 初始化
    def __init__(self):
        self.browser = detection()
        # 创建一个ChromeOptions对象，用于配置Chrome浏览器的设置
        self.driver = Driver(self.browser)
        self.packing = '10g*9袋'
        self.name = '感冒灵颗粒'
        self.brand = '999'
        self.stockTest = 10000
        self.keywords = self.packing + ' ' + self.name + ' ' + self.brand
        self.result = []

    def start(self):
        self.browser.get('https://mall.yaoex.com/login')
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//input[@id="search2"]')))
        self.driver.find_element('//input[@id="search2"]').send_keys(self.keywords)
        self.driver.find_element('//div[@class="header-bg"]//button[@class="seach-img"]').click()
        time.sleep(1)
        self.guide()
        self.list()
        self.driver.find_element('//div[@class="operation-bar"]//label[contains(.,"价格")]').click()
        time.sleep(1)
        self.list()
        self.driver.find_element('//div[@class="operation-bar"]//label[contains(.,"销量")]').click()
        time.sleep(1)
        self.list()

    def guide(self):
        # if self.driver.doesWebElementExist('//div[contains(@class,"tip2")]//button'):
        #     self.driver.find_element('//div[contains(@class,"tip2")]//button').click()
        #     time.sleep(0.5)
        # if self.driver.doesWebElementExist('//div[contains(@class,"tip3")]//button'):
        #     self.driver.find_element('//div[contains(@class,"tip3")]//button').click()
        return

    
    def list(self):
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="pages-commodity-list"]')))
        drug_eles = self.browser.find_elements(By.XPATH, '//div[@class="pages-commodity-list"]/div')
        if drug_eles == None or len(drug_eles) == 0:
            return
        count = 0
        for drug_ele in drug_eles:
          count = count +1
          if(count>5):
              return
          title = drug_ele.find_element(By.XPATH,'.//div[@class="pages-commodity-card__title"]').text
          if self.durg_check(title):
              drug_ele.find_element(By.XPATH, './/div[@class="pages-commodity-card__title"]').click()
              time.sleep(1)
              self.detailpage()
  
    def detailpage(self):
      window_handles = self.browser.window_handles
      while len(window_handles)<2:
          time.sleep(1)
          window_handles = self.browser.window_handles
      self.browser.switch_to.window(window_handles[1])
      data = {
          'discountedPrice': 0, #折后价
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
      data['purchasePrice'] = self.driver.find_element('//div[@class="cur-price"]//span[@class="ant-statistic-content-value"]').text
      data['approvalNumber'] = self.driver.find_element('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"批准文号")]/div[2]').text if self.driver.doesWebElementExist('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"批准文号")]/div[2]') else ''
      data['packing'] = self.driver.find_element('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"规格")]/div[2]').text if self.driver.find_element('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"规格")]/div[2]') else ''
      data['manufacturer'] = self.driver.find_element('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"生产厂家")]/div[2]').text if self.driver.find_element('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"生产厂家")]/div[2]') else ''
      data['massDate'] = self.driver.find_element('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"有效期至")]/div[2]').text if self.driver.find_element('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"有效期至")]/div[2]') else ''
      data['manufacturingDate'] = self.driver.find_element('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"生产日期")]/div[2]').text if self.driver.find_element('//div[@class="yaoex-detail-product-desc"]//div[contains(.,"生产日期")]/div[2]') else ''
      data['supplier'] = self.driver.find_element('//div[@class="yaoex-store-detail"]//div[@class="title"]').text
      data['url'] = self.browser.current_url
      data['title'] = self.driver.find_element('//div[@class="yaoex-product-detail__title"]').text
      self.driver.find_element('//input[@role="spinbutton"]').clear()
      self.driver.find_element('//input[@role="spinbutton"]').send_keys('0000')
      self.driver.clickBlankArea()
    #   self.driver.find_element('//div[@aria-label="Increase Value"]').click()
      data['stock'] = int(self.browser.execute_script('return document.querySelector(\'input[role="spinbutton"\').value'))
      if data['stock'] == self.stockTest:
          data['isStockLimit'] = False
          data['stock'] = 0
      self.result.append(data)
      self.browser.close()
      self.browser.switch_to.window(window_handles[0])


  # 检查是否需要爬取数据
    def durg_check(self, title):
        if self.brand not in title or self.name not in title or self.packing not in title:
            return False
        return True

if __name__ == '__main__':
    yyc = YYC_Crawler()
    yyc.start()
    print(yyc.result)
    yyc.browser.close()

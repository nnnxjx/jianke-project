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
#药师帮
class YSB_Crawler:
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
        self.browser.get('https://dian.ysbang.cn/#/home')
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//input[@id="searchKey"]')))
        self.driver.find_element('//input[@id="searchKey"]').send_keys(self.keywords)
        self.driver.find_element('//span[@class="search-btn"]').click()
        time.sleep(1)
        self.guide()
        self.list()
        self.driver.find_element('//div[@class="condition"]//div[@class="item" and contains(.,"月销店数")]').click()
        time.sleep(1)
        self.list()
        self.driver.find_element('//div[@class="condition"]//div[@class="item" and contains(.,"销量")]').click()
        time.sleep(1)
        self.list()

    def guide(self):
        if self.driver.doesWebElementExist('//div[contains(@class,"tip2")]//button'):
            self.driver.find_element('//div[contains(@class,"tip2")]//button').click()
            time.sleep(0.5)
        if self.driver.doesWebElementExist('//div[contains(@class,"tip3")]//button'):
            self.driver.find_element('//div[contains(@class,"tip3")]//button').click()

    
    def list(self):
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="drug-list"]')))
        drug_eles = self.browser.find_elements(By.XPATH, '//div[@class="drug-list"]/div')
        if drug_eles == None or len(drug_eles) == 0:
            return
        count = 0
        for drug_ele in drug_eles:
          count = count +1
          if(count>5):
              return
          title = drug_ele.find_element(By.XPATH,'.//div[contains(@class,"goods-name")]').text
          if self.durg_check(title):
              drug_ele.find_element(By.XPATH, './/div[@class="goods-pic-wrapper"]').click()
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
      data['purchasePrice'] = self.driver.find_element('//span[contains(@class, "current-price")]').text
      data['discountedPrice'] = base.getFloatFromStr(self.driver.find_element('//div[@class="tooltip-content"]').text) if self.driver.doesWebElementExist('//div[@class="tooltip-content"]') else 0
      data['approvalNumber'] = self.driver.find_element('//div[@class="drug-info"]//div[contains(.,"批准文号")]/span[2]').text if self.driver.doesWebElementExist('//div[@class="drug-info"]//div[contains(.,"批准文号")]/span[2]') else ''
      data['packing'] = self.driver.find_element('//div[@class="drug-info"]//div[contains(.,"规格包装")]/span[2]').text if self.driver.find_element('//div[@class="drug-info"]//div[contains(.,"规格包装")]/span[2]') else ''
      data['manufacturer'] = self.driver.find_element('//div[@class="drug-info"]//div[contains(.,"生产厂家")]/span[2]').text if self.driver.find_element('//div[@class="drug-info"]//div[contains(.,"生产厂家")]/span[2]') else ''
      data['massDate'] = self.driver.find_element('//div[@class="drug-info"]//div[contains(.,"有效期至")]/span[2]').text if self.driver.find_element('//div[@class="drug-info"]//div[contains(.,"有效期至")]/span[2]') else ''
      data['manufacturingDate'] = self.driver.find_element('//div[@class="drug-info"]//div[contains(.,"生产日期")]/span[2]').text if self.driver.find_element('//div[@class="drug-info"]//div[contains(.,"生产日期")]/span[2]') else ''
      data['supplier'] = self.driver.find_element('//div[@class="store-full-name"]').text
      data['url'] = self.browser.current_url
      data['title'] = self.driver.find_element('//div[contains(@class,"drug-name")]').text

      self.driver.find_element('//input[@class="count"]').send_keys(str(self.stockTest))
      self.driver.find_element('//div[@class="add-wrap"]').click()
      data['stock'] = int(self.browser.execute_script('return document.getElementsByClassName("count")[0].value'))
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
    ysb = YSB_Crawler()
    ysb.start()
    print(ysb.result)
    ysb.browser.close()

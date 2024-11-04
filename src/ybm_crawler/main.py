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
#药帮忙
class YBM_Crawler:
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
        self.browser.get('https://www.ybm100.com/login/login.htm')
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//input[@id="search"]')))
        self.guide()
        self.driver.find_element('//input[@id="search"]').send_keys(self.keywords)
        self.driver.find_element('//a[@id="search-btn"]').click()
        self.list()
        self.driver.find_element('//div[@class="tableTop-left"]//button[contains(.,"销量")]').click()
        self.list()
        self.driver.find_element('//div[@class="tableTop-left"]//button[contains(.,"价格")]').click()
        self.list()

    def guide(self):
        time.sleep(1)
        try:
            if self.driver.doesWebElementExist('//div[@id="pushModal"]'):
                self.driver.find_element('//div[@id="pushModal"]//div[@class="modal-content"]/img').click()
        except:
            return

    
    def list(self):
        time.sleep(1)
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//ul[contains(@class,"templist")]')))
        time.sleep(1)
        drug_eles = self.browser.find_elements(By.XPATH, '//li[@class="templist-item"]')
        if drug_eles == None or len(drug_eles) == 0:
            return
        count = 0
        for drug_ele in drug_eles:
          count = count +1
          if(count>5):
              return
          title = drug_ele.find_element(By.XPATH,'.//div[@class="commonName"]').text
          if self.durg_check(title):
              drug_ele.find_element(By.XPATH, './/a').click()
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
      data['purchasePrice'] = self.driver.find_element('//span[@class="price"]').text
      data['approvalNumber'] = self.driver.find_element('//div[@class="tongyong-info"]//span[contains(.,"批准文号")]/following-sibling::*').text if self.driver.doesWebElementExist('//div[@class="tongyong-info"]//span[contains(.,"批准文号")]/following-sibling::*') else ''
      data['packing'] = self.driver.find_element('//div[@class="tongyong-info"]//span[contains(.,"规　　格")]/following-sibling::*').text if self.driver.find_element('//div[@class="tongyong-info"]//span[contains(.,"规　　格")]/following-sibling::*') else ''
      data['manufacturer'] = self.driver.find_element('//div[@class="tongyong-info"]//span[contains(.,"生产厂家")]/following-sibling::*').text if self.driver.find_element('//div[@class="tongyong-info"]//span[contains(.,"生产厂家")]/following-sibling::*') else ''
      data['massDate'] = self.driver.find_element('//div[@class="tongyong-info"]//span[contains(.,"效　　期")]/following-sibling::*').text if self.driver.find_element('//div[@class="tongyong-info"]//span[contains(.,"效　　期")]/following-sibling::*') else ''
      data['manufacturingDate'] = self.driver.find_element('//div[@class="tongyong-info"]//span[contains(.,"生产日期")]/following-sibling::*').text if self.driver.find_element('//div[@class="tongyong-info"]//span[contains(.,"生产日期")]/following-sibling::*') else ''
      data['supplier'] = self.driver.find_element('//div[@class="qy-title"]').text if self.driver.doesWebElementExist('//div[@class="qy-title"]') else '自营'
      data['url'] = self.browser.current_url
      data['title'] = self.driver.find_element('//div[@class="title"]').text
      if self.driver.doesWebElementExist('//div[@class="goumaibox"]//span[contains(.,"限购")]'):
            stockLimitStr = self.driver.find_element('//div[@class="goumaibox"]//span[contains(.,"限购")]').text
            data['stock'] = base.getFloatFromStr(stockLimitStr)
            data['isStockLimit'] = True
      else:
          data['stock'] = 0
          data['isStockLimit'] = False
      self.result.append(data)
      self.browser.close()
      self.browser.switch_to.window(window_handles[0])


  # 检查是否需要爬取数据
    def durg_check(self, title):
        if self.brand not in title or self.name not in title or self.packing not in title:
            return False
        return True

if __name__ == '__main__':
    ybm = YBM_Crawler()
    ybm.start()
    print(ybm.result)
    ybm.browser.close()

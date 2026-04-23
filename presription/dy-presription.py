import os
import time
from selenium.webdriver.common.keys import Keys
from selenium import webdriver
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
import re
import pandas as pd
import requests
import json
from datetime import datetime
from utils import utils
from service import Service
class PddPrescription:
  def __init__(self) -> None:
    USER_DIR=r"C:\Users\taosen\AppData\Local\Google\Chrome\User Data\Default"
    chrome_option = webdriver.ChromeOptions()
    chrome_option.add_argument("disable-blink-features=AutomationControlled")
    # chrome_option.add_argument("--user-data-dir={}".format(USER_DIR))
    self.browser =webdriver.Chrome(options=chrome_option)
    self.utils = utils(self.browser)
    self.service = Service()
    self.platform = '抖音'
    with open("stealth.min.js", "r", encoding="utf-8") as f:
      js_code = f.read()
  #防止selenium被认出来,隐藏其特征
    self.browser.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
      "source": js_code
    })
    self.browser.maximize_window()


  def datapick(self,count=0):
    try:
      self.utils.find_element('//input[@id="[prescriptionCreateTimeSec.startTimeSec, prescriptionCreateTimeSec.endTimeSec]"]').click()
      self.utils.find_element('//button[@class="auxo-picker-header-prev-btn"]').click()
      self.utils.find_element('//table[@class="auxo-picker-content"]//tr[1]/td[1]').click()
      self.utils.find_element('//li[@class="auxo-picker-ok"]/button').click()
      self.utils.find_element('//li[@class="auxo-picker-ok"]/button').click()
      self.utils.find_element('//button[@title="查询"]').click()
    except Exception as e:
      if self.utils.doesWebElementExist('//div[@class="ecom-guide-normal-actions"]'):
          self.utils.find_element('//div[@class="ecom-guide-normal-actions"]//button').click()
      count=count+1
      if(count>3):
        raise e
      self.datapick(count)
      
    time.sleep(1)

  def getpartnerMsg(self):
    userinfostr = self.browser.execute_script('return window.sessionStorage["initialUserInfo"]')
    userinfo = json.loads(userinfostr)
    return {
      "id": userinfo['data']['id'],
      "name": userinfo['data']['shop_name']
    }

  def start(self):
    self.browser.get('https://fxg.jinritemai.com/ffa/instant-retail-industry/medicine/prescription/list')
    WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//tbody[@class="auxo-table-tbody"]')))
    time.sleep(5)
    partner = self.getpartnerMsg()
    try:
      if self.utils.doesWebElementExist('//div[@class="ecom-guide-normal-actions"]'):
          self.utils.find_element('//div[@class="ecom-guide-normal-actions"]//button').click()
      self.datapick()
      while True:
        print('开始拉取处方，当前时间：{}'.format(datetime.now()))
        orderlist = self.service.getNoPresriptionOrders(partner['id'])
        for order in orderlist:
          #order
          self.utils.find_element('//input[@id="orderId"]').send_keys(order['thirdOrderCode'])
          self.utils.find_element('//button[@title="查询"]').click()
          time.sleep(1)
          WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//tbody[@class="auxo-table-tbody"]')))
          time.sleep(1)
          if self.utils.doesWebElementExist('//div[.="无搜索结果"]'):
            self.utils.find_element('//input[@id="orderId"]').send_keys(Keys.CONTROL+'a')
            continue
          prescriptionCode,imageUrl = self.getPresription()
          self.service.presriptionReport(order['orderCode'],prescriptionCode,imageUrl)
        time.sleep(60*10)
    except Exception as e:
      print(e)
      self.service.rpawxwebhook(self.platform, partner['name'])

  def getPresription(self):
    if self.utils.doesWebElementExist('//div[@class="auxo-empty-image"]'):
      return
    prescriptionCode = self.utils.find_element('//tbody/tr[2]/td[3]').text
    self.utils.find_element('//tbody/tr[2]//button[.="查看"]').click()
    time.sleep(1)
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//img[@title="prescriptionPic"]')))
    imageUrl = self.utils.find_element('//img[@title="prescriptionPic"]').get_attribute('src')
    self.browser.back()
    return prescriptionCode,imageUrl
    

if __name__ == '__main__':
  jd = PddPrescription()
  jd.start()
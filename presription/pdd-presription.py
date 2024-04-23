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
from common import utils
from service import Service
class PddPrescription:
  def __init__(self) -> None:
    USER_DIR=r"C:\Users\taosen\AppData\Local\Google\Chrome\User Data\Default"
    chrome_option = webdriver.ChromeOptions()
    chrome_option.add_argument("disable-blink-features=AutomationControlled")
    # chrome_option.add_argument("--user-data-dir={}".format(USER_DIR))
    self.browser =webdriver.Chrome(options=chrome_option)
    self.service = Service()
    self.utils = utils(self.browser)
    self.platform = '拼多多'
    with open("stealth.min.js", "r", encoding="utf-8") as f:
      js_code = f.read()
  #防止selenium被认出来,隐藏其特征
    self.browser.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
      "source": js_code
    })
    self.browser.maximize_window()


  def login(self):
    self.browser.get('https://mms.pinduoduo.com/login/')
    time.sleep(1)
    self.utils.find_element('//div[@class="tab-operate"]//div[.="账号登录"]').click()
    self.utils.find_element('//input[@id="usernameId"]').send_keys(self.username)
    self.utils.find_element('//input[@id="passwordId"]').send_keys(self.password)
    self.utils.find_element('//button[@data-testid="beast-core-button"]').click()
    time.sleep(1)

  def getpartnerMsg(self):
    
    userinfostr = self.browser.execute_script('return window.localStorage["new_userinfo"]')
    userinfo = json.loads(userinfostr)
    return {
      "id": userinfo['mall']['mall_id'],
      'name': userinfo['mall']['mall_name']
    }

  def start(self):
    # self.login()
    self.browser.get('https://mms.pinduoduo.com/orders/medicine')
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="_msfe_content"]')))
    time.sleep(1)
    partner = self.getpartnerMsg()
    try:
      while True:
        print('开始拉取处方，当前时间：{}'.format(datetime.now()))
        orderlist = self.service.getNoPresriptionOrders(partner['id'])
        for order in orderlist:
          #order
          self.utils.find_element('//div[@label="订单编号"]/following-sibling::div//input').send_keys(Keys.CONTROL+'a')
          self.utils.find_element('//div[@label="订单编号"]/following-sibling::div//input').send_keys(order['thirdOrderCode'])
          self.utils.find_element('//button[.="查询"]').click()
          time.sleep(1)
          WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//table[contains(@class,"tableWrapper")]')))
          if self.utils.doesWebElementExist('//div[.="暂无数据"]'):
            continue
          prescriptionCode, imageUrl = self.getPresription()
          self.service.presriptionReport(order['orderCode'], prescriptionCode, imageUrl)
        time.sleep(60*10)
    except Exception as e:
      print(e)
      self.service.rpawxwebhook(self.platform,partner['name'])

  def getPresription(self):
    prescriptionCode = self.utils.find_element('//tbody[@data-testid="beast-core-table-middle-tbody"]/tr[1]/td[3]').text
    self.utils.find_element('//tbody[@data-testid="beast-core-table-middle-tbody"]/tr[1]//a[.="查看"]').click()
    window_handles = self.browser.window_handles
    self.browser.switch_to.window(window_handles[1])
    time.sleep(1)
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="detail-container"]')))
    imageUrl = self.utils.find_element('//img[@alt="处方单原图"]').get_attribute('src')
    self.browser.close()
    self.browser.switch_to.window(window_handles[0])
    return prescriptionCode,imageUrl



if __name__ == '__main__':
  jd = PddPrescription()
  jd.start()
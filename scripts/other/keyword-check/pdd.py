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
class PddPrescription:
  startDate = str(datetime.now().date())
  endDate = str(datetime.now().date())
  print(startDate)
  def __init__(self) -> None:
    USER_DIR=r"C:\Users\taosen\AppData\Local\Google\Chrome\User Data\Default"
    chrome_option = webdriver.ChromeOptions()
    chrome_option.add_argument("disable-blink-features=AutomationControlled")
    # chrome_option.add_argument("--user-data-dir={}".format(USER_DIR))
    self.browser =webdriver.Chrome(options=chrome_option)
    self.utils = utils(self.browser)
    self.loadConfig()
    with open("stealth.min.js", "r", encoding="utf-8") as f:
      js_code = f.read()
  #防止selenium被认出来,隐藏其特征
    self.browser.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
      "source": js_code
    })
    self.browser.maximize_window()

  def loadConfig(self):
    loginConfig = self.utils.readJson('pdd.json')
    self.username = loginConfig['username']
    self.password = loginConfig['password']
    self.cookieFile = "pddcookies.json"


  def login(self):
    self.browser.get('https://mms.pinduoduo.com/login/')
    time.sleep(1)
    self.utils.find_element('//div[@class="tab-operate"]//div[.="账号登录"]').click()
    self.utils.find_element('//input[@id="usernameId"]').send_keys(self.username)
    self.utils.find_element('//input[@id="passwordId"]').send_keys(self.password)
    self.utils.find_element('//button[@data-testid="beast-core-button"]').click()
    time.sleep(30)
    bcookies = self.browser.get_cookies() #获取登录后的cookie，进行循环取值添加到自定义字典里面
    self.utils.writeJson( self.cookieFile, bcookies)

  def cookie(self):
    if os.path.exists(self.cookieFile):#判断这个文件是否存在
      cookies_pickle = self.utils.readJson(self.cookieFile)
      url='https://mms.pinduoduo.com/goods/goods_list?activeKeyNew=key_0'
      self.browser.get(url)
      time.sleep(2)
      for cookie in cookies_pickle:#把cookie值加入到浏览器里面
        # if cookie['domain'] is not '.pinduoduo.com':
        #   cookie['domain'] = '.pinduoduo.com'
        self.browser.add_cookie(cookie)  # "expires": None
      self.browser.get(url)#这个是再次刷新这不不可少
      time.sleep(3)
      try:
          if self.browser.find_element(By.XPATH, '//div[@class="login-info-section"]'):#判断登录存在，执行登录
              print('cookie失效重新登录')
              return False
      except:
          print('使用cookie登录成功')
          return True
    else:
      return False

  def start(self):
    # if not self.cookie():
    # self.login()
      if os.path.exists('pdd.csv'):
        new_df = pd.read_csv('pdd.csv', usecols=[0])
      else:
        new_df = pd.DataFrame(columns=['关键字','标题'])
      # page = 1
      # if len(new_df) and new_df.iloc[-1]['页码'] >0:
      #   page = new_df['页码']
      self.browser.get('https://mms.pinduoduo.com/goods/goods_list?activeKeyNew=key_0')
      while True:
        try:
          WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="goods-list-content"]')))
          time.sleep(2)
          if self.utils.find_element('//input[@data-testid="beast-core-select-htmlInput"]').get_attribute('value') != '100':
            self.utils.find_element('//input[@data-testid="beast-core-select-htmlInput"]').click()
            time.sleep(1)
            self.utils.find_element('//div[@data-testid="beast-core-portal-main"]//ul/li[.="100"]').click()
            time.sleep(5)
          plist = self.browser.find_elements(By.XPATH, '//div[@class="goods-info-wrap"]')
          if len(plist)==0:
            continue
          text = ''
          for p in plist:
            text = text + p.text
          for keyword in self.utils.keywords:
            if keyword in text:
              for p in plist:
                if keyword in p.text:
                  row = { '标题': p.text, '关键字': keyword}
                  new_df = new_df.append(row,ignore_index=True)
          new_df.to_csv('pdd.csv', index=False)
          self.utils.find_element('//li[@data-testid="beast-core-pagination-next"]').click()
        except Exception as e:
          print(e)
        # page = page + 1





if __name__ == '__main__':
  pdd = PddPrescription()
  pdd.start()
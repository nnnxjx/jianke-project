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
from datetime import datetime,timedelta
from common import utils
class JdPrescription:
  username = '技术测试3'
  password = 'jianke123'
  startDate = str(datetime.now().date()- timedelta(days=1))
  endDate = str(datetime.now().date()- timedelta(days=1))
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
    loginConfig = self.utils.readJson('jd.json')
    self.username = loginConfig['username']
    self.password = loginConfig['password']
    self.cookieFile = "jdcookies.json"
    self.resultcsv = 'jd.csv'

  def login(self):
    self.browser.get('https://shop.jd.com/jdm/ware/manage/list/OnsaleWare?_JDMOMID_=1303,1302')
    time.sleep(1)
    self.utils.find_element('//div[@class="login-dialog"]//div[@data-tab-id="form"]').click()
    self.browser.switch_to.frame('loginFrame')
    self.utils.find_element('//input[@id="loginname"]').send_keys(self.username)
    self.utils.find_element('//input[@id="nloginpwd"]').send_keys(self.password)
    self.utils.find_element('//input[@id="paipaiLoginSubmit"]').click()
    time.sleep(1)
    if self.utils.doesWebElementExist('//div[contains(@class,"JDJRV-slide")]'):
      # todo  暂时人工操作
      time.sleep(10)
    self.browser.switch_to.default_content()
    bcookies = self.browser.get_cookies() #获取登录后的cookie，进行循环取值添加到自定义字典里面
    self.utils.writeJson( self.cookieFile, bcookies)

  def cookie(self):
    if os.path.exists(self.cookieFile):#判断这个文件是否存在
      cookies_pickle = self.utils.readJson(self.cookieFile)
      url='https://shop.jd.com/jdm/ware/manage/list/OnsaleWare?_JDMOMID_=1303,1302'
      self.browser.get(url)
      time.sleep(2)
      for cookie in cookies_pickle:#把cookie值加入到浏览器里面
        self.browser.add_cookie(cookie)  # "expires": None
      self.browser.get(url)#这个是再次刷新这不不可少
      time.sleep(3)
      try:
          if self.browser.find_element(By.XPATH, '//iframe[@id="loginFrame"]'):#判断登录存在，执行登录
              print('cookie失效重新登录')
              return False
      except:
          print('使用cookie登录成功')
          return True
    else:
      return False

  def start(self):
    if not self.cookie():
      self.login()
    try:
      if os.path.exists(self.resultcsv):
        new_df = pd.read_csv(self.resultcsv, usecols=[0])
      else:
        new_df = pd.DataFrame(columns=['页码'])
      page = 1
      if len(new_df) and new_df.iloc[-1]['页码'] >0:
        page = new_df['页码']
      self.browser.get('https://shop.jd.com/jdm/ware/manage/list/OnsaleWare?_JDMOMID_=1303,1302')
      while True:
        WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="goods-list-content"]')))
        time.sleep(2)
        if self.utils.find_element('//span[@class="el-pagination__sizes"]//input').get_attribute('value') != '40条/页':
          self.utils.find_element('//input[@data-testid="beast-core-select-htmlInput"]').click()
          time.sleep(1)
          self.utils.find_element('//div[@class="el-select-dropdown"]//ul/li[.="40条/页"]').click()
          time.sleep(5)
        text = self.utils.find_element(By.XPATH, '//div[@ref="eLeftContainer"]').text
        for keyword in self.utils.keywords:
          if keyword in text:
              row = { '页码': page, '标题': text, '关键字': keyword}
              new_df = new_df.append(row,ignore_index=True)
          new_df = new_df.append({ '页码': page, '标题': '', '关键字': ''},ignore_index=True)
          new_df.to_csv('jd.csv', index=False)
          page = page + 1
        self.utils.find_element('//button[@class="btn-next"]').click()

    except Exception as e:
      print(e)
    new_df.to_csv(self.resultcsv, index=False)


if __name__ == '__main__':
  jd = JdPrescription()
  jd.start()
import os
import time
from selenium.webdriver.common.keys import Keys
from selenium import webdriver
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
import re
import pandas as pd
import requests
import json
from datetime import datetime,timedelta
from utils import utils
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
    if 'startDate' in loginConfig:
      self.startDate = loginConfig['startDate']
    if 'endDate' in loginConfig:
      self.endDate = loginConfig['endDate']

  def login(self):
    self.browser.get('https://passport.shop.jd.com/login/index.action')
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

  def start(self):
    self.login()
    try:
      self.browser.get('https://rx.shop.jd.com/rx/rxInfo_list.action')
      # self.browser.switch_to.frame('jdm-legacy-iframe')
      WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="fe-fm-table"]')))
      time.sleep(1)
      self.utils.find_element('//input[@id="sstardate"]').send_keys(self.startDate)
      self.utils.find_element('//input[@id="senddate"]').send_keys(self.endDate)
      self.utils.find_element('//form[@id="formQuery"]/parent::*/tbody/tr[6]//a[1]').click()
      while True:
        self.getListImage()
        if self.utils.doesWebElementExist('//span[@class="next-disabled"]'):
          break
        else:
          self.utils.find_element('//div[@class="pagin"]//a[@class="next"]').click()
    except Exception as e:
      print(e)
  
  def getListImage(self):
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//ul[@id="rxInfoTable"]')))
    time.sleep(1)
    trList = self.browser.find_elements(By.XPATH,'//li[@class="fe-ul-td"]')
    data = []
    for tr in trList:
      tr.find_element(By.XPATH, './/a[.="查看处方"]').click()
      ordercode = tr.find_element(By.XPATH,'.//div[@class="fut-base"]//span[contains(.,"订单号")]/span').text
      imageUrl = self.utils.find_element('//div[@id="showRxPicDiv"]//img').get_attribute('src')
      self.utils.clickBlankArea()
      print(imageUrl)
      data.append({ 
          "otherOrderCode": ordercode,
          "prescriptionImageList": [imageUrl],
      })
    self.utils.uplaodImg(data)





if __name__ == '__main__':
  jd = JdPrescription()
  jd.start()
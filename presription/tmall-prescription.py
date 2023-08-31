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
import xlrd
from datetime import datetime,timedelta
from requests.auth import HTTPBasicAuth
from utils import utils
class TmallPrescription:
  
  username = '健客方舟大药房旗舰店'
  password = 'jkfz06001Yy'
  startDate = str(datetime.now().date()- timedelta(days=1))
  endDate = str(datetime.now().date()- timedelta(days=1))
  def __init__(self) -> None:
    USER_DIR=r"C:\Users\taosen\AppData\Local\Google\Chrome\User Data\Default"
    chrome_option = webdriver.ChromeOptions()
    chrome_option.add_argument("disable-blink-features=AutomationControlled")
    # chrome_option.add_argument("--user-data-dir={}".format(USER_DIR))
    self.browser =webdriver.Chrome( chrome_options=chrome_option)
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
    loginConfig = self.utils.readJson('tmall.json')
    self.username = loginConfig['username']
    self.password = loginConfig['password']
    if 'startDate' in loginConfig:
      self.startDate = loginConfig['startDate']
    if 'endDate' in loginConfig:
      self.endDate = loginConfig['endDate']


  def login(self):
    self.browser.get('https://login.tmall.com/')
    self.browser.switch_to.frame('J_loginIframe')
    time.sleep(1)
    self.utils.find_element('//input[@name="fm-login-id"]').send_keys(self.username)
    self.utils.find_element('//input[@name="fm-login-password"]').send_keys(self.password)
    self.utils.find_element('//div[@class="fm-btn"]/button[contains(@class,"password-login")]').click()
    self.browser.switch_to.default_content()

  def start(self):
    self.login()
    try:
      self.browser.get('https://alihealth.taobao.com/b2c_sellercenter/citybuy/prescriptionlist')
      WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="icestarkNode"]')))
      time.sleep(1)
      self.utils.find_element('//div[@id="sendPrescriptionTime"]/div').click()
      self.utils.find_element('//td[contains(@class,"next-disabled")]//preceding-sibling::*[1]').click()
      self.utils.find_element('//td[contains(@class,"next-disabled")]//preceding-sibling::*[1]').click()
      time.sleep(1)
      self.utils.find_element('//div[@class="next-date-picker-panel-footer"]//button[.="确定"]').click()
      self.utils.find_element('//input[@id="status"]').click()
      self.utils.find_element('//ul[@role="listbox"]//li[@title="已使用"]').click()

      time.sleep(1)
      self.utils.find_element('//div[@class="searchbtn"]/button').click()
      while True:
        self.getListImage()
        if self.utils.doesWebElementExist('//button[contains(@class,"next-next") and @disabled]'):
          break
        else:
          self.utils.find_element('//button[contains(@class,"next-next")]').click()
    except Exception as e:
      print(e)
  
  def getListImage(self):
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="tablebox"]')))
    trList = self.browser.find_elements(By.XPATH,'//tbody[@class="next-table-body"]//tr')
    data = []
    for tr in trList:
      otherOrdercode = tr.find_element(By.XPATH, './/td[@data-next-table-col="2"]').text
      tr.find_element(By.XPATH, './/td[contains(@class,"last")]//button').click()
      WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@role="dialog"]')))
      time.sleep(1)
      imageUrl = self.utils.find_element('//div[@role="dialog"]//img').get_attribute('src')
      self.utils.find_element('//div[@role="dialog"]//a[@aria-label="关闭"]').click()
      print(imageUrl)
      otherOrdercodeList = otherOrdercode.split(' ')
      for order in otherOrdercodeList:
        data.append({ 
          "otherOrderCode": order,
          "prescriptionImageList": [imageUrl],
        })
    self.utils.uplaodImg(data)




if __name__ == '__main__':
  tmall = TmallPrescription()
  tmall.start()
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
    if 'startDate' in loginConfig:
      self.startDate = loginConfig['startDate']
    if 'endDate' in loginConfig:
      self.endDate = loginConfig['endDate']

  def login(self):
    self.browser.get('https://mms.pinduoduo.com/login/')
    time.sleep(1)
    self.utils.find_element('//div[@class="tab-operate"]//div[.="账号登录"]').click()
    self.utils.find_element('//input[@id="usernameId"]').send_keys(self.username)
    self.utils.find_element('//input[@id="passwordId"]').send_keys(self.password)
    self.utils.find_element('//button[@data-testid="beast-core-button"]').click()
    time.sleep(1)

  def start(self):
    self.login()
    try:
      self.browser.get('https://mms.pinduoduo.com/orders/medicine')
      WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="_msfe_content"]')))
      time.sleep(1)
      #time 
      self.utils.find_element('//div[@data-testid="beast-core-rangePicker-input"]').click()
      time.sleep(1)
      yestdayEle = self.find_element('//div[@data-testid="beast-core-rangePicker-dropdown-contentRoot"]//td[contains(@class,"RPR_today")]/preceding-sibling::*[1]')
      yestdayEle.click()
      yestdayEle.click()
      self.utils.find_element('//div[@data-testid="beast-core-rangePicker-dropdown-contentRoot"]//a[.="全天"]').click()
      self.utils.find_element('//div[@data-testid="beast-core-rangePicker-dropdown-contentRoot"]//button[.="确认"]').click()
      self.utils.find_element('//button[.="查询"]').click()
      time.sleep(1)
      while True:
        WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//table[contains(@class,"tableWrapper")]')))
        self.getListImage()
        if self.utils.doesWebElementExist('//li[contains(@class, "PGT_disabled") and contains(@class, "PGT_next") ]'):
          break
        else:
          self.utils.find_element('//li[contains(@class, "PGT_next")]').click()
    except Exception as e:
      print(e)

  def getListImage(self):
    trlist = self.browser.find_elements(By.XPATH, '//tr[@data-testid="beast-core-table-body-tr"]')
    data= []
    for trEle in trlist:
      ordercode = trEle.find_element(By.XPATH,'./td[3]').text
      trEle.find_element(By.XPATH, './/a[.="查看"]').click()
      window_handles = self.browser.window_handles
      self.browser.switch_to.window(window_handles[1])
      time.sleep(1)
      WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="detail-container"]')))
      imageUrl = self.utils.find_element('//img[@alt="处方单原图"]').get_attribute('src')
      print(imageUrl)
      self.browser.close()
      self.browser.switch_to.window(window_handles[0])
      data.append({ 
          "otherOrderCode": ordercode,
          "prescriptionImageList": [imageUrl],
      })
    self.utils.uplaodImg(data)





if __name__ == '__main__':
  jd = PddPrescription()
  jd.start()
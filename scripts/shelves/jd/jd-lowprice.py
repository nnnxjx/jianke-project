import os
import time
from selenium.webdriver.common.keys import Keys
from selenium import webdriver
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
import random
import pandas as pd
import requests
import json
import xlrd
class JDLowprice:
  def __init__(self):
    USER_DIR=r"C:\Users\taosen\AppData\Local\Google\Chrome\User Data\Default"
    chrome_option = webdriver.ChromeOptions()
    chrome_option.add_argument("disable-blink-features=AutomationControlled")
    self.browser =webdriver.Chrome( chrome_options=chrome_option)
    with open("../stealth.min.js", "r", encoding="utf-8") as f:
      js_code = f.read()
  #防止selenium被认出来,隐藏其特征
    self.browser.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
      "source": js_code
    })
    self.browser.maximize_window()

  def readFiles(self, excel):
    wb = xlrd.open_workbook(excel, encoding_override='utf-8')
    dfs = pd.read_excel(wb, dtype=str, header=0)
    return dfs

  def writeFiles(self, excel, dfs: pd.DataFrame):
      with pd.ExcelWriter(excel) as writer:
        dfs.to_excel(writer,index = False, header= True)

  def isAlertPersent(self, driver):
    try:
      driver.switch_to.alert
      return True
    except Exception as e:
      return False
  def find_element(self, xpath):
    try:
      element = WebDriverWait(self.browser, 30).until(EC.element_to_be_clickable((By.XPATH, xpath)))
      self.browser.execute_script("arguments[0].scrollIntoView();", element)
      # time.sleep(0.5)
      return element
    except Exception as e:
      print(e)
      return None



  def readPrice(self, df, row):
    self.browser.get('https://health.jd.com/')
    self.find_element('//input[@id="key"]').send_keys(df[0])
    self.find_element('//div[@id="search-2014"]//button').click()
    time.sleep(random.randint(2,5))
    self.find_element('//div[@class="f-sort"]//a[contains(.,"价格")]').click()
    time.sleep(random.randint(4,7))
    sku = self.find_element('//div[@id="J_goodsList"]//ul/li[1]').get_attribute('data-sku')
    price = self.find_element('//div[@id="J_goodsList"]//ul/li[1]//div[@class="p-price"]//i').text
    self.dfs.loc[row, '价格'] = price
    self.dfs.loc[row, '京东sku'] = sku
    self.writeFiles('price.xlsx', self.dfs)
  def start(self):
    self.dfs = self.readFiles('price.xlsx')
    row = -1
    for df in self.dfs.values:
      row = row + 1
      self.readPrice(df, row)
if __name__ == '__main__':
  jd = JDLowprice() 
  jd.start()
  driver.close()
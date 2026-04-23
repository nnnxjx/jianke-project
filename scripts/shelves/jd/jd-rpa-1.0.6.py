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
class JDDrug:
  def __init__(self):
    chrome_option = webdriver.ChromeOptions()
    chrome_option.add_argument("disable-blink-features=AutomationControlled")
    self.browser =webdriver.Chrome(options=chrome_option)
    with open("./stealth.min.js", "r", encoding="utf-8") as f:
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

  def isAlertPersent(self):
    try:
      self.browser.switch_to.alert
      return True
    except Exception as e:
      return False
  def find_element(self, xpath):
    try:
      element = WebDriverWait(self.browser, 30).until(EC.element_to_be_clickable((By.XPATH, xpath)))
      self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", element)
      # self.browser.execute_script('window.scrollBy(0,-300);')
      time.sleep(1)
      return element
    except Exception as e:
      print(e)
      return None
  def isPresent(self, xpath):
    try:
      element = self.browser.find_element(By.XPATH,xpath)
      return True
    except Exception:
      return False

  def catalogChoose(self, firstName, secondName, thirdName, forthName):
    self.browser.get('https://ware-jdm.jd.com/productlaunch/productIndex?source=1')
    if self.isAlertPersent():
      self.browser.switch_to.alert.accept()
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="ware-components__wrap"]')))

    
    # searchText = forthName if str(forthName) != 'nan' else thirdName
    # self.find_element('//input[contains(@class,"el-input__inner")]').send_keys(searchText)
    # print(searchText)
    # WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[contains(@class,"category-select-drop")]')))
    # matchText = firstName + secondName + thirdName
    # if(str(forthName) != 'nan'):
    #   matchText = matchText + forthName
    # time.sleep(1)
    # self.find_element('//div[contains(@class,"category-select-drop")]//ul[@class="el-dropdown-menu"]//li[.="'+ matchText +'"]').click()

    self.find_element('//div[@class="vc-category-select__content"]/div[1]//div[@class="vc-category-column__item" and .="'+ firstName +'"]').click()
    time.sleep(0.5)
    self.find_element('//div[@class="vc-category-select__content"]/div[2]//div[@class="vc-category-column__item" and .="'+ secondName +'"]').click()
    time.sleep(0.5)
    self.find_element('//div[@class="vc-category-select__content"]/div[3]//div[@class="vc-category-column__item" and .="'+ thirdName +'"]').click()
    time.sleep(0.5)
    if(str(forthName) != 'nan'):
      self.find_element('//div[@class="vc-category-select__content"]/div[4]//div[@class="vc-category-column__item" and .="'+ forthName +'"]').click()
      time.sleep(0.5)
    self.find_element('//button[contains(@class,"el-button--primary")]').click()

  def approvalChoose(self, row, approvalNo,productspec):
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="content"]')))
    self.find_element('//label[contains(.,"批准文号")]/./following-sibling::div//input').send_keys(approvalNo)
    time.sleep(1)
    self.find_element('//label[contains(.,"规格信息")]/./following-sibling::div//div[contains( @class,"rcd-select")]').click()
    time.sleep(1)
    spectext = self.find_element('//ul[contains(@class,"rcd-select-dropdown__list")]/li[1]').text.strip()
    if spectext == '无可选规格信息' or not self.isPresent('//ul[contains(@class,"rcd-select-dropdown__list")]/li[contains(.,"'+ productspec +'")]'):
        self.dfs.loc[row, '备注'] = '无可选规格信息'
        self.writeFiles('jd.xlsx', self.dfs)
        return False
    time.sleep(1)
    self.find_element('//ul[contains(@class,"rcd-select-dropdown__list")]/li[contains(.,"'+ productspec +'")]').click()
    self.find_element('//button[.="我知道了"]').click()
    return True

  def fundationInput(self, id):
      self.find_element('//label[contains(.,"货号")]/./following-sibling::div//input').send_keys(id)


  def priceInput(self, jdprice, storage, id):
    self.find_element('//div[@field="jdPrice"]//input').send_keys(jdprice)
    self.find_element('//div[@field="skus"]//input[@class="rcd-input__inner"]').send_keys(1)
    self.find_element('//div[@field="skus"]//div[contains(@class, "rcd-select")]').click()
    self.find_element('//ul[contains(@class,"rcd-select-dropdown__list")]/li[.="盒装"]').click()
    self.find_element('//div[@field="skus"]//button[.="复用SPU主图"]').click()

    self.find_element('//div[@id="skuTable"]//button[contains(.,"其他信息")]').click()
    time.sleep(1)
    self.find_element('//label[@class="rcd-checkbox" and .="商家SKU"]').click()
    
    self.find_element('//div[contains(@class,"jd-pro-v-table-base")]//div[@class="shop-jd-price"]//input').send_keys(jdprice)
    self.find_element('//div[contains(@class,"jd-pro-v-table-base")]//div[@class="shop-inventory"]//input').send_keys(storage)
    self.find_element('//div[contains(@class,"jd-pro-v-table-base")]//div[@class="shop-sku"]//input').send_keys(id)
    
    self.find_element('//div[@field="productDesc"]//div[@contenteditable="true"]').send_keys('详见说明书')


  def publish(self):
    time.sleep(1)
    # WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="btn-box"]//button[.="提交并上架"]')))
    self.find_element('//div[@class="btn-box"]//button[.="提交并上架"]').click()
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="submit-dialog"]//button[contains(.,"继续发布")]')))
    self.find_element('//div[@class="submit-dialog"]//button[contains(.,"继续发布")]').click()
    while True:
      if 'success' in self.browser.current_url:
        break
      else:
        time.sleep(1)

  def login(self):
    self.browser.get('https://shop.jd.com/')
    time.sleep(2)
    while 'passport' in self.browser.current_url:
      time.sleep(1)
    else:
      time.sleep(2)
      return True


  def start(self):
    self.login()
    self.dfs = self.readFiles('jd.xlsx')
    for index, df in self.dfs.iterrows():
      try:
        firstCatalog, secondCatalog, thirdCatalog, fourthCatalog = df['一级类目'], df['二级类目'], df['三级类目'], df['四级类目']
        id = df['商品ID']
        commonTitle = df['通用名']
        approvalNo, productspec= df['批准文号'], df['规格']
        jdprice, storage = df['价格'], df['库存']
        self.catalogChoose(firstCatalog,secondCatalog, thirdCatalog, fourthCatalog)
        if not self.approvalChoose(index, approvalNo, productspec):
          continue
        self.fundationInput(id)
        self.priceInput(jdprice, storage, id)
        self.publish()
      except Exception as e:
        print(e)

if __name__ == '__main__':
  jd = JDDrug() 
  jd.start()
  jd.browser.close()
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
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="ware-components__wrap"]')))
    # time.sleep(3)
    # self.browser.execute_script("Array.from(document.querySelector('[com-name=\"categoryList\"]').shadowRoot.querySelectorAll('div.vc-category-column:nth-child(1) div.vc-category-column__item')).find(el=>el.textContent=='"+ firstName +"').click()")
    # time.sleep(2)
    # self.browser.execute_script("Array.from(document.querySelector('[com-name=\"categoryList\"]').shadowRoot.querySelectorAll('div.vc-category-column:nth-child(2) div.vc-category-column__item')).find(el=>el.textContent=='"+ secondName +"').click()")
    # time.sleep(2)
    # if (str(thirdName) != 'nan'):
    #   self.browser.execute_script("Array.from(document.querySelector('[com-name=\"categoryList\"]').shadowRoot.querySelectorAll('div.vc-category-column:nth-child(3) div.vc-category-column__item')).find(el=>el.textContent=='"+ thirdName +"').click()")
    #   time.sleep(2)
    # if (str(forthName) != 'nan'):
    #   self.browser.execute_script("Array.from(document.querySelector('[com-name=\"categoryList\"]').shadowRoot.querySelectorAll('div.vc-category-column:nth-child(4) div.vc-category-column__item')).find(el=>el.textContent=='"+ forthName +"').click()")
    #   time.sleep(2)
    
    searchText = forthName if str(forthName) != 'nan' else thirdName
    self.find_element('//input[contains(@class,"el-input__inner")]').send_keys(searchText)
    print(searchText)
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[contains(@class,"category-select-drop")]')))
    matchText = firstName + secondName + thirdName
    if(str(forthName) != 'nan'):
      matchText = matchText + forthName
    time.sleep(1)
    self.find_element('//div[contains(@class,"category-select-drop")]//ul[@class="el-dropdown-menu"]//li[.="'+ matchText +'"]').click()
    self.find_element('//button[contains(@class,"el-button--primary")]').click()

  def approvalChoose(self, row, approvalNo,productspec):
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="new-r"]')))
    self.find_element('//label[contains(.,"请输入批准文号")]/./following-sibling::div//input').send_keys(approvalNo)
    self.find_element('//span[.="查询"]').click()
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//label[contains(.,"请选择规格")]')))
    self.find_element('//label[contains(.,"请选择规格信息")]/./following-sibling::div//div[@class="pop-select-selection"]').click()
    spectext = self.find_element('//ul[@class="pop-select-dropdown-list"]/li[1]').text
    if spectext == '无可选规格信息' or not self.isPresent('//ul[@class="pop-select-dropdown-list"]/li[.="'+ productspec +'"]'):
        self.dfs.loc[row, '备注'] = '无可选规格信息'
        self.writeFiles('jd.xlsx', self.dfs)
        return False
    self.find_element('//ul[@class="pop-select-dropdown-list"]/li[.="'+ productspec +'"]').click()
    self.find_element('//span[.="一键导入"]').click()
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[.="药品库信息覆盖提示"]')))
    self.find_element('//div[.="药品库信息覆盖提示"]//parent::*//button/span[.="是"]').click()
    return True

  def fundationInput(self, title, brand, id):
    self.find_element('//input[@name="title"]').clear()
    self.find_element('//input[@name="title"]').send_keys(title)
    brandTxt = self.find_element('//label[contains(.,"品牌")]/following-sibling::*//div[@class="ware-radiolist"]//input').text
    if brandTxt == '':
      self.find_element('//label[contains(.,"品牌")]/following-sibling::*//div[@class="ware-radiolist"]/div').click()
      WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="radio-search__wrapper"]')))
      self.find_element('//div[@class="radio-search__wrapper"]//input[@class="radio-search__input"]').send_keys(brand)
      self.find_element('//div[@class="radio-search__wrapper"]//div[@class="radio-search__button"]').click()
      self.find_element('//div[@class="pop-modal-body"]//div[@class="pop-radio-group"]/label[1]').click()
      self.find_element('//button[contains(@class,"radio-search__operation") and contains(.,"确定")]').click()
      self.find_element('//label[contains(.,"货号")]/./following-sibling::div//input').send_keys(id)
      #无理由退货
      if(self.isPresent('//label[contains(.,"无理由退货")]/following-sibling::*//div[@class="pop-select-selection"]')):
          self.find_element('//label[contains(.,"无理由退货")]/following-sibling::*//div[@class="pop-select-selection"]').click()
          self.find_element('//label[contains(.,"无理由退货")]/following-sibling::*//ul[@class="pop-select-dropdown-list"]/li[.="不支持7天无理由退货"]')
      #库内是否按批号管理
      if(self.isPresent('//div[@name="attrNames"]//label[contains(.,"库内是否按批号管理")]/following-sibling::*//div[@class="pop-select-selection"]')):
          self.find_element('//div[@name="attrNames"]//label[contains(.,"库内是否按批号管理")]/following-sibling::*//div[@class="pop-select-selection"]').click()
          self.find_element('//div[@name="attrNames"]//label[contains(.,"库内是否按批号管理")]/following-sibling::*//ul[@class="pop-select-dropdown-list"]/li[.="是"]').click()

      #库内是否按供应商管理
      if(self.isPresent('//div[@name="attrNames"]//label[contains(.,"库内是否按供应商管理")]/following-sibling::*//div[@class="pop-select-selection"]')):
          self.find_element('//div[@name="attrNames"]//label[contains(.,"库内是否按供应商管理")]/following-sibling::*//div[@class="pop-select-selection"]').click()
          self.find_element('//div[@name="attrNames"]//label[contains(.,"库内是否按供应商管理")]/following-sibling::*//ul[@class="pop-select-dropdown-list"]/li[.="是"]').click()

  def priceInput(self, jdprice, marketprice, storage, id):
    self.find_element('//li[@id="nav-5"]//label[contains(.,"京东价")]/./following-sibling::div//input').send_keys(jdprice)
    self.find_element('//li[@id="nav-5"]//label[contains(.,"市场价")]/./following-sibling::div//input').send_keys(marketprice)
    self.find_element('//tbody[@id="attr-sku-container"]//input[@data-field="jdPrice"]').send_keys(jdprice)
    self.find_element('//tbody[@id="attr-sku-container"]//input[@data-field="stockNum"]').send_keys(storage)
    self.find_element('//tbody[@id="attr-sku-container"]//input[@data-field="outerId"]').send_keys(id)
    time.sleep(2)
    self.find_element('//li[@id="nav-10"]//label[contains(.,"发货地")]/./following-sibling::*//div[@class="pop-select-selection"]').click()
    self.find_element('//li[@id="nav-10"]//label[contains(.,"发货地")]/./following-sibling::*//ul[@class="pop-select-dropdown-list"]/li[.="广东"]').click()
    self.find_element('//li[@id="nav-10"]//label[contains(.,"发货地")]/./following-sibling::*/div[@class="pop-row"]/div[2]//div[@class="pop-select-selection"]').click()
    self.find_element('//li[@id="nav-10"]//label[contains(.,"发货地")]/./following-sibling::*/div[@class="pop-row"]/div[2]//ul[@class="pop-select-dropdown-list"]/li[.="广州市"]').click()
    self.find_element('//li[@id="nav-12"]//label[contains(.,"支付方式限制")]/following-sibling::*//label[1]').click()
    self.find_element('//li[@class="container-layout" and contains(.,"发票限制")]//div[@class="pop-checkbox-group"]//label[1]/span').click()
    self.find_element('//div[@class="editor-common-opt"]//button[contains(.,"开始销售")]').click()

  def publish(self):
    time.sleep(3)
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="stroneModel"]//div[@slot="footer"]//button[contains(.,"发布商品")]')))
    self.find_element('//div[@class="stroneModel"]//div[@slot="footer"]//button[contains(.,"发布商品")]').click()
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="stroneModel"]//div[@slot="footer"]//button[contains(.,"直接发布")]')))
    self.find_element('//div[@class="stroneModel"]//div[@slot="footer"]//button[contains(.,"直接发布")]').click()
    time.sleep(10)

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
    row= -1
    for df in self.dfs.values:
      try:
        print("row="+ str(row))
        row = row + 1
        firstCatalog, secondCatalog, thirdCatalog, fourthCatalog = df[2], df[3], df[4], df[5]
        id, title = df[0],df[1]
        approvalNo, productspec= df[6], df[7]
        jdprice, marketprice, spec, storage = df[8], df[9], df[10], df[11]
        brand = df[12]
        self.catalogChoose(firstCatalog,secondCatalog, thirdCatalog, fourthCatalog)
        if not self.approvalChoose(row, approvalNo, productspec):
          continue
        self.fundationInput(title,brand, id)
        self.priceInput(jdprice,  marketprice, storage, id)
        self.publish()
      except Exception as e:
        print(e)

if __name__ == '__main__':
  jd = JDDrug() 
  jd.start()
  jd.browser.close()
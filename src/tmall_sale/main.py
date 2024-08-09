import sys
import os
import time
curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)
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
from common.utils import base
from common.utils.driver import Driver
from common.utils.driver import detection
from common.utils import crypto

class TmallShelve():
  def __init__(self):
        self.platform = 1
        self.browser = detection()
        self.excel_file = os.path.join(os.getcwd(), 'data', 'tmall.xlsx')
        # 创建一个ChromeOptions对象，用于配置Chrome浏览器的设置
        self.driver = Driver(self.browser)
  
  def start(self):
    dfs = base.readFiles(self.excel_file)
    row= -1
    for df in dfs.values:
      try:
        print("row="+ str(row))
        row = row + 1
        self.browser.get('https://sell.publish.tmall.com/tmall/standard/category.htm')
        if self.driver.isAlertPersent():
          self.browser.switch_to.alert.accept()
        self.browser.execute_script('window.onbeforeunload = function() {};')
        WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//input[@role="combobox"]')))
        id, title, spec, approvalNumber, barcode,price, storage = df[0],df[1], df[2],df[3], df[4], df[5], df[6]
        time.sleep(1)
        if(self.driver.doesWebElementExist('//*[@id="driver-popover-item"]')): 
          self.browser.find_element(By.XPATH, '//button[@class="driver-close-btn"]').click()
        time.sleep(1)
        self.browser.find_element(By.XPATH, '//input[@role="combobox"]').send_keys(barcode)
        time.sleep(1)
        self.browser.find_element(By.XPATH, '//button[contains(@class,"sell-spu-search-btn")]').click()
        WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[contains(@class, "next-overlay-wrapper")]')))
        time.sleep(2)
        if not self.driver.doesWebElementExist('//div[contains(@class,"next-overlay-wrapper")]//div[@class="item-title-content"]/span[@class="item-title"]'):
          dfs.loc[row, '备注'] = '查无此商品'
          base.writeFiles(self.excel_file, dfs)
          continue
        self.browser.find_element(By.XPATH, '//div[contains(@class,"next-overlay-wrapper")]//div[@class="item-title-content"]/span[@class="item-title"]').click()
        self.browser.find_element(By.XPATH, '//button[@name="spuPublishButton"]').click()
        time.sleep(0.5)
        WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="product-card"]')))
        time.sleep(1)
        self.browser.execute_script('window.onbeforeunload = function() {};')
        self.browser.execute_script('window.scrollBy(0,300);')
        #商品属性
        #净含量
        if self.driver.doesWebElementExist('//div[@id="struct-itemProp"]//span[contains(@class,"sell-o-measurement-operand")]/input'):
          self.driver.find_element('//div[@id="struct-itemProp"]//span[contains(@class,"sell-o-measurement-operand")]/input').send_keys('0.01')

        #销售信息

        if '产品名称' in self.driver.find_element('//div[@id="sale-card"]//div[@id="struct-saleProp"]').text:
          self.driver.find_element('//div[@id="sale-card"]//div[@id="struct-saleProp"]//span[contains(@class,"next-select-single")]').click()
          time.sleep(0.5)
          self.driver.find_element('//div[@class="sell-o-select-options"]//div[@class="options-item"][1]').click()
          self.driver.find_element('//div[@id="sale-card"]//div[@id="struct-saleProp"]//div[contains(@class,"sell-measurement-sale-props-item")]//div[@class="overlay"]').click()
          time.sleep(0.5)
          self.driver.find_element('//div[@class="sell-info overlay-info"]//input').send_keys('1')
          self.driver.find_element('//div[@class="sell-info overlay-info"]//span[contains(@class,"next-select-single")]').click()
          self.driver.find_element('//div[@class="sell-o-select-options"]//div[@class="options-item" and @title="盒"]').click()
          
        #一口价
        self.driver.find_element('//div[@id="struct-price"]//input').send_keys(str(price))

        self.driver.find_element('//td[@id="0-skuOuterId"]//input').send_keys(str(id))

        self.driver.find_element('//td[@id="0-skuStock"]//input').send_keys(Keys.CONTROL+'a')
        self.driver.find_element('//td[@id="0-skuStock"]//input').send_keys(str(storage))
        self.driver.find_element('//div[@id="struct-outerId"]//input').send_keys(str(id))

        #物流信息
        time.sleep(1)
        self.browser.execute_script('window.scrollBy(0,300);')
        time.sleep(1)
        self.driver.find_element('//div[@id="struct-itemSizeWeight"]//label[.="物流重量"]/parent::*/parent::*/parent::*//input').send_keys('0.01')
        time.sleep(1)
        self.browser.execute_script('window.scrollBy(0,300);')
        provinceEle =self.browser.find_element(By.XPATH, '//div[@id="struct-location"]//div[@class="area"]//div[@class="item"][1]//input')
        self.browser.execute_script("arguments[0].click();", provinceEle)
        self.driver.find_element('//div[@class="sell-o-select-options"]//div[@class="options-item" and @title="广东"]').click()

        # self.browser.find_element(By.XPATH,'//div[@id="struct-tmExtractWay"]//input[@type="checkbox" and @value="2"]').click()
        if self.driver.doesWebElementExist('//div[@id="struct-tmExtractWay"]//input[@type="checkbox" and @value="2" and @aria-checked="false"]'):
          youjiEle = self.browser.find_element(By.XPATH,'//div[@id="struct-tmExtractWay"]//input[@type="checkbox" and @value="2" and @aria-checked="false"]')
          self.browser.execute_script("arguments[0].click();", youjiEle)
        # self.browser.execute_script('document.evaluate(\'//div[@id="struct-tmExtractWay"]//input[@type="checkbox" and @value="2"]\',document).iterateNext().click()')
        time.sleep(1)
        self.browser.execute_script('document.evaluate(\'//div[@id="struct-tmExtractWay"]//span[.="买家承担运费"]/parent::*//input\',document).iterateNext().click()')
        # self.browser.find_element(By.XPATH,'//div[@id="struct-tmExtractWay"]//span[.="买家承担运费"]/parent::*//input').click()
        time.sleep(0.5)
        self.browser.execute_script('document.evaluate(\'//div[@id="struct-tmExtractWay"]//span[.="使用运费模板"]/parent::*//input\',document).iterateNext().click()')
        # self.browser.find_element(By.XPATH,'//div[@id="struct-tmExtractWay"]//span[.="使用运费模板"]/parent::*//input').click()
        time.sleep(0.5)
        kuaidiElement = self.browser.find_element(By.XPATH,'//div[@id="struct-tmExtractWay"]//span[@class="next-select-trigger-search"]//input[@role="combobox"]')
        self.browser.execute_script('arguments[0].click()', kuaidiElement)
        self.driver.find_element('//ul[@role="listbox"]//li[@title="快递"]').click()
        #商品描述
        self.browser.find_element(By.XPATH, '//div[@id="struct-title"]//input').send_keys(title)
        self.browser.execute_script('window.scrollBy(0,300);')
        #图片
        product = self.service.getProduct(id)
        images = product['images']
        itemImgs = base.getItemImages(images)
        self.browser.execute_script('document.getElementsByClassName("sell-image")[0].click()')
        WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="media-img-plug"]')))
        # self.browser.execute_script('document.querySelector("body > div.next-overlay-wrapper.v2.opened > div > div > div > iframe").id = "imageframe"')
        self.browser.execute_script('document.evaluate(\'//div[@class="media-img-plug"]/iframe\',document).iterateNext().id="imageframe"')
        time.sleep(1)
        self.browser.switch_to.frame('imageframe')
        WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="container"]//div[@class="list"]//div[contains(.,"上传图片") and contains(@class, "btn")]')))
        time.sleep(2)
        imgcount = 0
        for image in itemImgs:
          try:
            imgcount = imgcount + 1
            if imgcount>=6:
              break
            self.browser.find_element(By.XPATH, '//div[@id="container"]//div[@class="list"]//div[contains(.,"上传图片") and contains(@class, "btn")]').click()
            filePath = base.downloadImgByUrl(image)
            time.sleep(1)
            self.browser.find_element(By.XPATH, '//div[@class="drop-inner"]//input').send_keys(filePath)
            time.sleep(2)
          except Exception as e:
            print(e)
        self.browser.switch_to.default_content()
        self.browser.execute_script('window.scrollBy(0,300);')
        webdriver.ActionChains(self.browser).move_by_offset(0,0).click().perform()
        self.driver.find_element('//div[@id="struct-guideImageGroup"]//div[@class="sell-image"]').click()
        # self.browser.execute_script('document.querySelector("#struct-whiteBgImage > div.next-loading.next-loading-inline > div > ul > li > div").click()')
        time.sleep(1)
        self.browser.execute_script('document.evaluate(\'//div[@class="media-img-plug"]/iframe\',document).iterateNext().id="imageframe"')
        time.sleep(1)
        self.browser.switch_to.frame('imageframe')
        WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="container"]//div[@class="list"]//div[contains(.,"上传图片") and contains(@class, "btn")]')))
        try:
            self.browser.find_element(By.XPATH, '//div[@id="container"]//div[@class="list"]//div[contains(.,"上传图片") and contains(@class, "btn")]').click()
            filePath = base.downloadImgByUrl(itemImgs[0])
            time.sleep(1)
            self.browser.find_element(By.XPATH, '//div[@class="drop-inner"]//input').send_keys(filePath)
            time.sleep(2)
        except Exception as e:
            print(e)
        self.browser.switch_to.default_content()
        webdriver.ActionChains(self.browser).move_by_offset(0,0).click().perform()
        time.sleep(2)
        #电脑端描述
        self.browser.execute_script('window.scrollBy(0,700);')
        time.sleep(1)
        wapManualHtml = product['product']['wapManual']
        wapManual = base.getwapManual(wapManualHtml)
        wapManual = wapManual[:1]
        self.browser.find_element(By.XPATH, '//div[@id="struct-tmDescription"]//div[@class="info-content"]//div[contains(@class,"ks-editor-toolbar-button") and contains(.,"本地上传图片")]').click()
        time.sleep(1)
        WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="media-img-plug"]')))
        # self.browser.execute_script('document.querySelector("body > div.next-overlay-wrapper.opened > div.next-overlay-inner.sell-o-simple-dialog > div > div > div > iframe").id = "imageframe"')
        self.browser.execute_script('document.evaluate(\'//div[@class="media-img-plug"]/iframe\',document).iterateNext().id="imageframe"')
        time.sleep(1)
        self.browser.switch_to.frame('imageframe')
        for wapurl in wapManual:
          time.sleep(1)
          WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="container"]//button[@id="uploadBtn"]')))
          filePath = base.downloadImgByUrl(wapurl)
          self.browser.find_element(By.XPATH, '//div[@class="drop-zoom"]//input').send_keys(filePath)
          time.sleep(2)
          WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="container"]//div[@id="uploadNew"]')))
          time.sleep(2)
          self.browser.find_element(By.XPATH, '//div[@id="container"]//div[@id="uploadNew"]').click()
        time.sleep(1)
        self.browser.find_element(By.XPATH, '//a[@class="next-dialog-close"]').click()
        self.browser.switch_to.default_content()
        #售后及其他
        self.browser.execute_script('window.scrollBy(0,1500);')
        time.sleep(1)
        kucunEle =self.browser.find_element(By.XPATH, '//div[@id="struct-tmallSubStock"]//span[.="是" and @class="radio-item"]//input')
        self.browser.execute_script("arguments[0].click();", kucunEle)
        self.browser.find_element(By.XPATH, '//div[@id="struct-shelfTime"]//span[.="放入仓库" and @class="radio-item"]//input').click()
        time.sleep(1)
        self.browser.find_element(By.XPATH, '//div[@id="struct-buttons"]//button[@_id="button-submit"]').click()
        time.sleep(10)
      except Exception as e:
        print(e)

  # def login(self):
  #   self.browser.get('https://work.jianke-inc.com/rpalogin')
  #   WebDriverWait(self.browser, 60 * 2).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="login"]')))
  #   self.checkDevTools()
  #   self.deleteEle('//div[@class="password-look-btn"]')
  #   loginData =self.browser.execute_script('return window.localStorage.getItem("rpaLogin");')
  #   self.driver.find_element('//input[@id="fm-login-id"]', loginData['username'])
  #   self.driver.find_element('//input[@id="fm-login-password"]', loginData['password'])
  #   self.driver.find_element('//button[.="登录"]').click()
  #   WebDriverWait(self.browser, 60 * 2).until(EC.visibility_of_element_located((By.XPATH, '//todo')))
  #   self.start()

  def login(self):
      account_token = base.getParamsToken(self.browser.current_url, 'redirectURL')
      self.driver.checkDevTools()
      username , password = crypto.getLoginData(account_token)
      self.driver.coverEle('//div[@class="password-look-btn"]', '#f3f6f8')
      self.driver.not_remember_password('//input[@id="fm-login-password"]')
      self.driver.find_element('//input[@id="fm-login-id"]').clear()
      self.driver.find_element('//input[@id="fm-login-id"]').send_keys(username)
      self.driver.find_element('//input[@id="fm-login-password"]').clear()
      self.driver.find_element('//input[@id="fm-login-password"]').send_keys(password)
      # self.driver.deleteEle('//div[@class="password-look-btn"]')
      self.driver.find_element('//button[.="登录"]').click()
      WebDriverWait(self.browser, 60 * 2).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="icestark-container"]')))

  def checklogin(self):
      self.browser.get('http://rpa-ui.internal.jianke.com/?platform={}'.format(self.platform))
      self.driver.waitThirdplatform('taobao', 60 * 2)
      time.sleep(3)
      if not self.driver.doesWebElementExist('//div[@id="icestark-container"]'):
          self.login()
      self.start()

if __name__ == '__main__':

  tmall = TmallShelve()
  tmall.checklogin()
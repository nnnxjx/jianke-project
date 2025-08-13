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
from selenium.webdriver import ActionChains
from common.utils import base
from common.utils.driver import Driver
from common.utils.driver import sincerely_detection
from common.utils import crypto
from common.service.service import getProduct
import pandas as pd
import random

class TmallShelve():
  def __init__(self):
        self.platform = 1
        self.browser = sincerely_detection()
        self.excel = os.path.join(os.getcwd(), 'data', 'tmall.xlsx')
        # 创建一个ChromeOptions对象，用于配置Chrome浏览器的设置
        self.driver = Driver(self.browser)
        self.error_message = ''
        self.image_list = []


  
  def start(self):
    self.browser.get('https://myseller.taobao.com/home.htm/QnworkbenchHome/')
    WebDriverWait(self.browser, 60 * 2).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="icestark-container"]')))
    dfs = base.readFiles(self.excel)
    if '结果' not in dfs.columns:
      dfs['结果']= ''
    for index, df in dfs.iterrows():
      try:
                        # 跳过已上传的商品
        if pd.notna(df['结果']) and str(df['结果']) not in ('', 'nan'):
            continue
        if  self.single_handle(df):
                    dfs.at[index, '结果'] = '上传成功'
                    print(f"商品 {df['商品名称']} 上传成功")
        else:
            message = '未知错误'
            if self.error_message:
                message = self.error_message
            elif self.driver.doesWebElementExist('//div[@class="error-content-detail"]'):
                message = self.driver.find_element('//div[@class="error-content-detail"]').text
            elif self.driver.doesWebElementExist('//div[@class="sell-component-info-wrapper-message-wrap"]'):
                message = self.driver.find_element('//div[@class="sell-component-info-wrapper-message-wrap"]').text
            elif self.driver.doesWebElementExist('//div[@class="error-content-title"]'):
                message = self.driver.find_element('//div[@class="error-content-title"]').text
            dfs.at[index, '结果'] = f'上传失败,{message}'
            print(f"商品 {df['商品名称']} 上传失败")
        
        # 保存结果
        dfs.to_excel(self.excel, index=False)
        
      except Exception as e:
          print(f"处理商品时出错: {e}")
          dfs.at[index, '结果'] = f'上传失败,系统错误: {str(e)}'
          dfs.to_excel(self.excel, index=False)


        


  def single_handle(self, df):
    self.error_message = ''
    if not self.search(df):
      return False
    time.sleep(1)
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="base-card"]')))
    time.sleep(1)
    self.browser.execute_script('window.onbeforeunload = function() {};')
    id = df['商品编码']
    type = df['类型']
    productData = getProduct(id)
    if not self.basic_info(df, productData):
      return False
    time.sleep(1)
    if not self.sale_info(df):
      return False
    time.sleep(1)
    if not self.transfer_info(df):
      return False
    time.sleep(1)
    if not self.image_info(df):
      return False
    if not self.submit():
      return False
    return True


  def basic_info(self, df, productData):
    id= df['商品编码']
    title = df['商品名称']
    if not self.upload_images(productData):
      return False
    self.driver.clickBlankArea()
    time.sleep(1)
    self.browser.find_element(By.XPATH, '//div[@id="struct-title"]//input').click()
    self.browser.find_element(By.XPATH, '//div[@id="struct-title"]//input').send_keys(title)
    self.driver.element_blur()
    time.sleep(1)
    return True

  def sale_info(self, df):
    id = df['商品编码']
    type = df['类型']
    barcode = df['条码']
    price = df['价格']
    self.browser.execute_script('window.scrollBy(0,300);')
    element = self.browser.find_element(By.XPATH, '//div[@id="sale-card"]')
    self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", element)
    if not '处方' in type:
      # self.driver.find_element('//div[@id="struct-saleProp"]//span[@class="next-select-trigger-search"]//input').click()
      # time.sleep(0.5)
      # self.driver.find_element('//div[@class="sell-o-select-options"]//div[@class="options-item"][1]').click()
      self.driver.find_element('//div[@id="sale-card"]//div[@id="struct-saleProp"]//span[contains(@class,"next-select-single")]').click()
      time.sleep(1)
      self.driver.find_element('//div[@class="sell-o-select-options"]//div[@class="options-item"][1]').click()
      # self.driver.find_element('//div[@id="sale-card"]//div[@id="struct-saleProp"]//div[contains(@class,"sell-measurement-sale-props-item")]//div[@class="overlay"]').click()
      # time.sleep(1)
      # self.driver.find_element('//div[@class="sell-info overlay-info"]//input').send_keys('1')
      # self.driver.find_element('//div[@class="sell-info overlay-info"]//span[contains(@class,"next-select-single")]').click()
      # time.sleep(0.5)
      # self.driver.find_element('//div[@class="sell-o-select-options"]//div[@class="options-item" and @title="盒"]').click()
      # self.driver.clickBlankArea()
      self.driver.find_element('//input[@placeholder="盒数(必选)"]').click()
      time.sleep(1)
      self.driver.safe_click('//div[@class="sell-o-select-options"]//div[@class="options-item" and @title="1盒"]')
    time.sleep(1)
    self.driver.find_element('//div[@id="struct-saleProp"]//input[@placeholder="备注(可选)"]').click()
    self.driver.find_element('//div[@id="struct-saleProp"]//input[@placeholder="备注(可选)"]').send_keys('【正品保障】')
    self.driver.find_element('//tr[@class="sku-table-row"]/td[2]//input').send_keys(str(price))
    self.driver.find_element('//tr[@class="sku-table-row"]/td[4]//input').send_keys(str(id))
    if not '处方' in type:
        self.driver.find_element('//td[@id="0-skuCombineContent"]//button').click()
        time.sleep(0.5)
        self.driver.find_element('//div[@class="next-drawer-body"]//button[contains(.,"添加")]').click()
        time.sleep(0.5)
        self.driver.find_element('//div[@class="next-drawer-body"]//input[@placeholder="请输入条形码或关键词"]').send_keys(barcode)
        WebDriverWait(self.browser, 20).until(EC.visibility_of_element_located((By.XPATH, f'//div[@class="sell-component-o-sku-combine-table-select-popup"]//div[@class="item-block"][1]//div[@class="barcode" and contains(.,"{barcode}")]')))
        time.sleep(1)
        self.driver.find_element('//div[@class="sell-component-o-sku-combine-table-select-popup"]//div[@class="item-block"][1]').click()
        time.sleep(0.5)
        self.driver.find_element('//div[@class="next-drawer-body"]//button[contains(.,"确定")]').click()
        time.sleep(0.5)
    self.driver.find_element('//div[@id="struct-price"]//input').send_keys(str(price))
    self.driver.find_element('//div[@id="struct-outerId"]//input').send_keys(str(id))
    kucunEle =self.browser.find_element(By.XPATH,'//div[@id="struct-tmallSubStock"]//span[.="拍下减库存" and @class="radio-item"]//input')
    self.browser.execute_script("arguments[0].click();", kucunEle)
    return True

  def transfer_info(self, df):
    element = self.browser.find_element(By.XPATH, '//div[@id="deliver-card"]')
    self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", element)
    if self.driver.doesWebElementExist('//div[@id="struct-tmExtractWay"]//input[@type="checkbox" and @value="2" and @aria-checked="false"]'):
      youjiEle = self.browser.find_element(By.XPATH,'//div[@id="struct-tmExtractWay"]//input[@type="checkbox" and @value="2" and @aria-checked="false"]')
      self.browser.execute_script("arguments[0].click();", youjiEle)
    time.sleep(1)
    self.browser.execute_script('document.evaluate(\'//div[@id="struct-tmExtractWay"]//span[.="买家承担运费"]/parent::*//input\',document).iterateNext().click()')
    time.sleep(0.5)
    self.browser.execute_script('document.evaluate(\'//div[@id="struct-tmExtractWay"]//span[.="使用运费模板"]/parent::*//input\',document).iterateNext().click()')
    time.sleep(0.5)
    kuaidiElement = self.browser.find_element(By.XPATH,'//div[@id="struct-tmExtractWay"]//span[@class="next-select-trigger-search"]//input[@role="combobox"]')
    self.browser.execute_script('arguments[0].click()', kuaidiElement)
    self.driver.find_element('//ul[@role="listbox"]//li[@title="快递"]').click()
    time.sleep(1)
    if self.driver.doesWebElementExist('//div[@id="deliver-card"]//span[@class="action-btns" and .="展开"]'):
      expend_ele = self.browser.find_element(By.XPATH, '//div[@id="deliver-card"]//span[@class="action-btns" and .="展开"]')
      self.browser.execute_script("arguments[0].click();", expend_ele)
    time.sleep(0.5)
    self.driver.find_element('//div[@id="struct-itemVolume"]//input').send_keys('0.01')
    self.driver.find_element('//div[@id="struct-itemWeight"]//input').send_keys('0.01')
    return True


  def image_info(self, df):
    element = self.browser.find_element(By.XPATH, '//div[@id="desc-card"]')
    self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", element)
    id = df['商品编码']
    image_first = self.image_list[0]
    image_first = image_first.split('.')[0]
    self.browser.execute_script('window.scrollBy(0,1500);')
    self.driver.find_element('//div[@id="struct-guideImageGroup"]//div[@class="image-empty"]').click()
    self.browser.switch_to.frame('image-v2')
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="container"]')))
    time.sleep(random.randint(1, 2))
    self.driver.find_element('//div[@id="container"]//div[@class="list"]//div[@class="key filter"]//input').send_keys(image_first)
    time.sleep(random.randint(1, 2))
    ActionChains(self.browser).send_keys(Keys.ENTER).perform()
    WebDriverWait(self.browser, 10).until(EC.visibility_of_element_located((By.XPATH, f'//div[@id="container"]//div[@id="items"]/div[contains(.,"{image_first}")]')))
    time.sleep(random.randint(1, 2))
    self.driver.find_element(f'//div[@id="container"]//div[@id="items"]/div[contains(.,"{image_first}")]').click()
    time.sleep(random.randint(1, 2))
    self.browser.switch_to.default_content()
    time.sleep(random.randint(1, 2))
    # 宝贝详情
    self.driver.find_element('//div[@id="struct-descRepublicOfSell"]//div[@data-type="pic"]').click()
    baby_frame = self.browser.find_element(By.XPATH, '//div[@role="dialog"]//iframe')
    self.browser.switch_to.frame(baby_frame)
    WebDriverWait(self.browser, 10).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="ice-container"]')))
    for image in self.image_list:
      image = image.split('.')[0]
      self.driver.find_element('//div[@id="ice-container"]//input[@role="searchbox"]').send_keys(Keys.CONTROL+'a')
      self.driver.find_element('//div[@id="ice-container"]//input[@role="searchbox"]').send_keys(image)
      time.sleep(random.randint(1, 2))
      ActionChains(self.browser).send_keys(Keys.ENTER).perform()
      WebDriverWait(self.browser, 10).until(EC.visibility_of_element_located((By.XPATH, f'//div[@id="sucai_tu_selector_scrollMain"]/div[1][contains(.,"{image}")]')))
      # self.driver.find_element(f'//div[@id="sucai_tu_selector_scrollMain"]//div[@id="items"]/div[contains(.,"{image}")]//input[@type="checkbox"]').click()
      time.sleep(random.randint(1, 2))
      checkbox_ele = self.browser.find_element( By.XPATH, f'//div[@id="sucai_tu_selector_scrollMain"]/div[1][contains(.,"{image}")]//input[@type="checkbox"]')
      self.browser.execute_script("arguments[0].click();", checkbox_ele)
      time.sleep(random.randint(1, 2))
    self.driver.find_element('//div[@id="ice-container"]//button[contains(.,"确定")]').click()
    self.browser.switch_to.default_content()
    return True

  def submit(self):
    self.driver.find_element('//button[@_id="button-submit"]').click()
    wait_time = 15
    while wait_time > 0:
      if 'success' in self.browser.current_url:
        return True
      if self.driver.doesWebElementExist('//div[@role="dialog" and @label="风险确认"]'):
         self.driver.find_element('//div[@role="dialog" and @label="风险确认"]//button[contains(.,"确认提交")]').click()
      wait_time -= 1
      time.sleep(1)
    time.sleep(10)
    return False

  def search(self, df):
        self.browser.get('https://sell.publish.tmall.com/tmall/ai/category.htm')
        if self.driver.isAlertPersent():
          self.browser.switch_to.alert.accept()
        self.browser.execute_script('window.onbeforeunload = function() {};')
        WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//span[contains(@class,"header-search")]//input')))
        barcode = df['条码']

        time.sleep(1)
        if(self.driver.doesWebElementExist('//*[@id="driver-popover-item"]')): 
          self.browser.find_element(By.XPATH, '//button[@class="driver-close-btn"]').click()
        time.sleep(1)
        self.browser.find_element(By.XPATH, '//span[contains(@class,"header-search")]//input').send_keys(barcode)
        time.sleep(1)
        self.browser.find_element(By.XPATH, '//span[contains(@class,"next-input-group-addon")]//button').click()
        WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="sell-component-general-category-search-result"]')))
        time.sleep(2)
        if not self.driver.doesWebElementExist('//div[@class="sell-component-general-category-search-result"]//div[contains(@class,"sell-component-general-category-result-spu")]'):
          self.error_message = '此条码没有对应的标品'
          return False
        # self.browser.find_element(By.XPATH, '//div[contains(@class,"next-overlay-wrapper")]//div[@class="item-title-content"]/span[@class="item-title"]').click()
        self.browser.find_element(By.XPATH, '//div[@class="sell-component-general-category-footer"]//div[@class="right-bar"]//button').click()
        return True

  def upload_images(self, productData):
    self.image_list = []
    images = productData['images']
    productCode = productData['product']['productCode']
    itemImgs = base.getItemImages(images)
    self.driver.find_element('//div[@class="image-list"]//div[@class="drag-item"]').click()
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="images-v2-media-popup-content"]')))
    self.browser.switch_to.frame('mainImagesGroup')
    self.driver.find_element('//div[@id="sucai-tu-selector"]//button[.="本地上传"]').click()
    time.sleep(0.5)
    itemImgs = itemImgs[:5]
    for index, image in  enumerate(itemImgs):
      try:
        image_url = f'{productCode}-{index+1}.jpg'
        filePath = base.downloadImgByUrl(image, image_url)
        time.sleep(1)
        self.browser.find_element(By.XPATH, '//form[@role="grid"]//input[@type="file"]').send_keys(filePath)
        time.sleep(1)
        self.image_list.append(image_url)
      except Exception as e:
        print(e)
        return False
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//form[@role="grid"]//button[.="完成"]')))
    self.browser.find_element(By.XPATH, '//form[@role="grid"]//button[.="完成"]').click()
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="sucai_tu_selector_scrollWrap"]')))
    for image in self.image_list:
      image = image.split('.')[0]
      self.driver.find_element('//div[@id="ice-container"]//input[@role="searchbox"]').send_keys(Keys.CONTROL+'a')
      self.driver.find_element('//div[@id="ice-container"]//input[@role="searchbox"]').send_keys(image)
      time.sleep(1) # 等待输入完成后再发送 Enter 键
      ActionChains(self.browser).send_keys(Keys.ENTER).perform()
      WebDriverWait(self.browser, 10).until(EC.visibility_of_element_located((By.XPATH, f'//div[@id="sucai_tu_selector_scrollMain"]/div[1][contains(.,"{image}")]')))
      time.sleep(1)
      checkbox_ele = self.browser.find_element( By.XPATH, f'//div[@id="sucai_tu_selector_scrollMain"]/div[1][contains(.,"{image}")]//input[@type="checkbox"]')
      self.browser.execute_script("arguments[0].click();", checkbox_ele)
      time.sleep(1)
    self.browser.switch_to.default_content()
    return True

if __name__ == '__main__':

  tmall = TmallShelve()
  tmall.start()
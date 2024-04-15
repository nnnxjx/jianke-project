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

__version__ = '1.1.0'
def readFiles(excel):
  wb = xlrd.open_workbook(excel, encoding_override='utf-8')
  dfs = pd.read_excel(wb, dtype=str, header=0)
  return dfs

def writeFiles(excel, dfs: pd.DataFrame):
    with pd.ExcelWriter(excel) as writer:
      dfs.to_excel(writer,index = False, header= True)

def isAlertPersent(driver):
  try:
    driver.switch_to.alert
    return True
  except Exception as e:
    return False

def getProduct(productId):
  data = requests.get('https://fe-acgi.jianke.com/v3/products/'+str(productId))
  content = data.content.decode('utf-8')
  jsonData = json.loads(content)
  return jsonData

def doesWebElementExist(driver: WebDriver, xpath: str):
  try:
    driver.find_element(By.XPATH, xpath)
    return True
  except Exception as e:
    return False
def downloadImgByUrl(url):
  dir_name = './product'
  if not os.path.exists(dir_name):
    os.makedirs(dir_name)
  smallUrl = url.split('?')[0]
  imageName = re.findall(r'[^/]+(?!.*\/)', smallUrl)[0]
  if('.jpg' not in imageName):
    imageName = imageName.split('.')[0]+ '.jpg'
  if os.path.exists(dir_name + '/'+imageName):
    return os.path.join(os.getcwd(),dir_name, imageName)
  r = requests.get(url)
  with open(dir_name + '/'+imageName, 'wb') as f:
    f.write(r.content)
  return os.path.join(os.getcwd(),dir_name, imageName)

def init(driver: WebDriver):
  dfs = readFiles('tmall.xlsx')
  row= -1
  for df in dfs.values:
    try:
      print("row="+ str(row))
      row = row + 1
      driver.get('https://sell.publish.tmall.com/tmall/standard/category.htm')
      if isAlertPersent(driver):
        driver.switch_to.alert.accept()
      driver.execute_script('window.onbeforeunload = function() {};')
      WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.XPATH, '//input[@role="combobox"]')))
      id, title,barcode,spec,price,catalog,isdrug = df[0],df[1], df[2], df[3],df[4],df[5], df[6]
      netWeight, weight = df[7], df[8]
      time.sleep(1)
      if(doesWebElementExist(driver, '//*[@id="driver-popover-item"]')): 
        driver.find_element(By.XPATH, '//button[@class="driver-close-btn"]').click()
      time.sleep(1)
      driver.find_element(By.XPATH, '//input[@role="combobox"]').send_keys(barcode)
      time.sleep(1)
      driver.find_element(By.XPATH, '//button[contains(@class,"sell-spu-search-btn")]').click()
      WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[contains(@class, "next-overlay-wrapper")]')))
      time.sleep(2)
      if not doesWebElementExist(driver, '//div[contains(@class,"next-overlay-wrapper")]//div[@class="item-title-content"]/span[@class="item-title"]'):
        dfs.loc[row, '备注'] = '查无此商品'
        writeFiles('tmall.xlsx', dfs)
        continue
      # elif len(driver.find_elements(By.XPATH, '//div[contains(@class,"next-overlay-wrapper")]//div[@class="item-title-content"]/span[@class="item-title"]')) > 1:
      #   dfs.loc[row, '备注'] = '条形码对应商品过多，请手动上架'
      #   writeFiles('tmall.xlsx', dfs)
      #   continue
      driver.find_element(By.XPATH, '//div[contains(@class,"next-overlay-wrapper")]//div[@class="item-title-content"]/span[@class="item-title"]').click()
      driver.find_element(By.XPATH, '//button[@name="spuPublishButton"]').click()
      time.sleep(0.5)
      WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="product-card"]')))
      time.sleep(1)
      driver.execute_script('window.onbeforeunload = function() {};')
      driver.execute_script('window.scrollBy(0,300);')
      #商品属性
      #净含量
      if doesWebElementExist(driver,'//div[@id="struct-itemProp"]//span[contains(@class,"sell-o-measurement-operand")]/input'):
        driver.find_element(By.XPATH, '//div[@id="struct-itemProp"]//span[contains(@class,"sell-o-measurement-operand")]/input').send_keys(netWeight)

      #销售信息
      driver.find_element(By.XPATH, '//div[@id="struct-price"]//input').send_keys(str(price))
      driver.find_element(By.XPATH, '//td[@id="0-skuOuterId"]//input').send_keys(str(id))
      driver.find_element(By.XPATH, '//div[@id="struct-outerId"]//input').send_keys(str(id))
      #物流信息
      time.sleep(1)
      driver.execute_script('window.scrollBy(0,300);')
      time.sleep(1)
      driver.find_element(By.XPATH, '//div[@id="struct-itemSizeWeight"]//label[.="物流重量"]/parent::*/parent::*/parent::*//input').send_keys(weight)
      time.sleep(1)
      driver.execute_script('window.scrollBy(0,500);')
      time.sleep(1)
      driver.find_element(By.XPATH, '//div[@id="struct-tmExtractWay"]//span[.="买家承担运费"]/parent::*//input').click()
      time.sleep(0.5)
      driver.find_element(By.XPATH, '//div[@id="struct-tmExtractWay"]//span[.="使用运费模板"]/parent::*//input').click()
      time.sleep(0.5)
      driver.find_element(By.XPATH, '//div[@id="struct-tmExtractWay"]//span[@class="next-select-trigger-search"]').click()
      driver.find_element(By.XPATH, '//ul[@role="listbox"]//li[@title="快递"]').click()
      #商品描述
      driver.find_element(By.XPATH, '//div[@id="struct-title"]//input').send_keys(title)
      driver.execute_script('window.scrollBy(0,300);')
      #图片
      productInfo = getProduct(id)
      images = productInfo['mainData']['images']
      smaImageList = list(map(lambda image: image['smaImageUrl'].replace('img750','img800'), images))
      driver.execute_script('document.getElementsByClassName("sell-image")[0].click()')
      # driver.find_element(By.XPATH, '//div[@id="struct-images"]//div[@class="sell-image"]').click()
      WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="media-img-plug"]')))
      driver.execute_script('document.querySelector("body > div.next-overlay-wrapper.v2.opened > div > div > div > iframe").id = "imageframe"')
      time.sleep(1)
      driver.switch_to.frame('imageframe')
      WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="container"]//div[@class="list"]//div[contains(.,"上传图片") and contains(@class, "btn")]')))
      time.sleep(2)
      imgcount = 0
      for image in smaImageList:
        try:
          imgcount = imgcount + 1
          if imgcount>=6:
            break
          driver.find_element(By.XPATH, '//div[@id="container"]//div[@class="list"]//div[contains(.,"上传图片") and contains(@class, "btn")]').click()
          filePath = downloadImgByUrl(image)
          time.sleep(1)
          driver.find_element(By.XPATH, '//div[@class="drop-inner"]//input').send_keys(filePath)
          time.sleep(2)
        except Exception as e:
          print(e)
      driver.switch_to.default_content()
      driver.execute_script('window.scrollBy(0,300);')
      webdriver.ActionChains(driver).move_by_offset(0,0).click().perform()
      driver.execute_script('document.querySelector("#struct-whiteBgImage > div.next-loading.next-loading-inline > div > ul > li > div").click()')
      time.sleep(1)
      driver.execute_script('document.querySelector("body > div.next-overlay-wrapper.v2.opened > div > div > div > iframe").id = "imageframe"')
      time.sleep(1)
      driver.switch_to.frame('imageframe')
      WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="container"]//div[@class="list"]//div[contains(.,"上传图片") and contains(@class, "btn")]')))
      firstimage = smaImageList[0].split('?')[0]
      firstimageid = re.findall(r'[^/]+(?!.*\/)', firstimage)[0]
      driver.find_element(By.XPATH, '//div[@id="container"]//div[@class="search-bar"]//div[@class="key filter"]//input').send_keys(firstimageid)
      webdriver.ActionChains(driver).key_down(Keys.ENTER).perform()
      time.sleep(2)
      driver.find_element(By.XPATH, '//div[@id="list-items"]//div[@id="items"]/div').click()
      driver.switch_to.default_content()
      webdriver.ActionChains(driver).move_by_offset(0,0).click().perform()
      time.sleep(2)
      #电脑端描述
      driver.execute_script('window.scrollBy(0,700);')
      time.sleep(1)
      topWapManual = list(productInfo['mainData']['product']['topWapManual'])
      wapManual = list(productInfo['mainData']['product']['wapManual'])
      topWapManual.extend(wapManual)
      driver.find_element(By.XPATH, '//div[@id="struct-tmDescription"]//div[@class="info-content"]//div[contains(@class,"ks-editor-toolbar-button") and contains(.,"本地上传图片")]').click()
      time.sleep(1)
      WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="media-img-plug"]')))
      driver.execute_script('document.querySelector("body > div.next-overlay-wrapper.opened > div.next-overlay-inner.sell-o-simple-dialog > div > div > div > iframe").id = "imageframe"')
      time.sleep(1)
      driver.switch_to.frame('imageframe')
      for wapurl in topWapManual:
        time.sleep(1)
        WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="container"]//button[@id="uploadBtn"]')))
        filePath = downloadImgByUrl(wapurl)
        driver.find_element(By.XPATH, '//div[@class="drop-zoom"]//input').send_keys(filePath)
        time.sleep(2)
        WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="container"]//div[@id="uploadNew"]')))
        time.sleep(2)
        driver.find_element(By.XPATH, '//div[@id="container"]//div[@id="uploadNew"]').click()
      time.sleep(1)
      driver.find_element(By.XPATH, '//a[@class="next-dialog-close"]').click()
      driver.switch_to.default_content()
      #售后及其他
      driver.execute_script('window.scrollBy(0,1500);')
      time.sleep(1)
      driver.find_element(By.XPATH, '//div[@id="struct-tmallSubStock"]//span[.="是" and @class="radio-item"]//input').click()
      driver.find_element(By.XPATH, '//div[@id="struct-shelfTime"]//span[.="放入仓库" and @class="radio-item"]//input').click()
      time.sleep(1)
      driver.find_element(By.XPATH, '//div[@id="struct-buttons"]//button[@_id="button-submit"]').click()
      time.sleep(10)
    except Exception as e:
      print(e)




if __name__ == '__main__':
  USER_DIR=r"C:\Users\taosen\AppData\Local\Google\Chrome\User Data\Default"
  chrome_option = webdriver.ChromeOptions()
  chrome_option.add_argument("disable-blink-features=AutomationControlled")
  # chrome_option.add_argument("--user-data-dir={}".format(USER_DIR))
  driver =webdriver.Chrome( chrome_options=chrome_option)
  with open("stealth.min.js", "r", encoding="utf-8") as f:
    js_code = f.read()
#防止selenium被认出来,隐藏其特征
  driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
    "source": js_code
  })
  driver.maximize_window()
  init(driver)
  driver.close()
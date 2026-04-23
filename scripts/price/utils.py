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
from selenium.webdriver.common.action_chains import ActionChains
class utils:
  # def __init__(self, driver) -> None:
  #   self.browser = driver

  def detection(self):
    chrome_option = webdriver.ChromeOptions()
    chrome_option.add_argument("disable-blink-features=AutomationControlled")
    self.browser =webdriver.Chrome(options=chrome_option)
    print(os.curdir)
    print(os.getcwd())
    with open("./stealth.min.js", "r", encoding="utf-8") as f:
      js_code = f.read()
  #防止selenium被认出来,隐藏其特征
    self.browser.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
      "source": js_code
    })
    self.browser.maximize_window()

  def isAlertPersent(self):
    try:
      self.browser.switch_to.alert
      return True
    except Exception as e:
      return False

  def find_element(self, xpath):
    try:
      element = WebDriverWait(self.browser, 10).until(EC.element_to_be_clickable((By.XPATH, xpath)))
      self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", element)
      time.sleep(1)
      return element
    except Exception as e:
      print(e)
      return None

  def doesWebElementExist(self, xpath: str):
    try:
      self.browser.find_element(By.XPATH, xpath)
      return True
    except Exception as e:
      return False

  def clickBlankArea(self):
    action = ActionChains(self.browser)
    action.move_by_offset(0,0).click().perform()

  def downloadImgByUrl(self, url):
    dir_name = './images'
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

  def chinese_to_arabic(self, chinese_number): 
    # 创建一个字典，将中文数字映射到阿拉伯数字  
    chinese_to_arabic_map = {  
        '一': 1, '二': 2, '两': 2, '三': 3, '四': 4,  
        '五': 5, '六': 6, '七': 7, '八': 8,  
        '九': 9 , '十': 10
    }  
      
    # 检查输入的中文数字是否在字典中 
    if chinese_number in chinese_to_arabic_map: 
        return chinese_to_arabic_map[chinese_number] 
    else:  
        return None  # 或者抛出一个异常，表示输入的不是有效的中文数字  
  
  def getNumber(self, number):
    if self.is_number(number):
      return float(number)
    else:
      return self.chinese_to_arabic(number)

  def is_number(self,s):
      try:
        float(s)
        return True
      except ValueError:
        return False

  def readJson(self, file):
    result={}
    with open(file, 'r') as f:
      result = json.load(f)
    return result

  def writeJson(self, file, content):
    with open(file, 'w') as f:
      json.dump(content, f)

  def readFiles(self,excel):
    wb = xlrd.open_workbook(excel)
    dfs = pd.read_excel(wb, dtype=str, header=0)
    return dfs

  def writeFiles(self, excel, dfs: pd.DataFrame):
      with pd.ExcelWriter(excel) as writer:
        dfs.to_excel(writer,index = False, header= True)

  def getItemImages(self, images):
    useimages = list(filter(lambda image: ('isAppDisplay' not in image or image['isAppDisplay'] !=1) and ('imageUsage' not in image or image['imageUsage'] !=3 and image['imageUsage'] !=4 and image['imageUsage'] !=5), images))
    return list(map(lambda image: image['imageUrl'] if 'http' in image['imageUrl'] else 'https://img.jianke.com'+image['imageUrl'], useimages))

  



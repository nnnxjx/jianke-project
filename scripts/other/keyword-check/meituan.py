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
from common import utils
from urllib.parse import unquote
import uuid
class MeituanPrescription:
  cookieFile = 'mcookies.json'
  startDate = str(datetime.now().date()- timedelta(days=1))
  endDate = str(datetime.now().date()- timedelta(days=1))
  def __init__(self) -> None:
    USER_DIR=r"C:\Users\taosen\AppData\Local\Google\Chrome\User Data"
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
    loginConfig = self.utils.readJson('meituan.json')
    self.username = loginConfig['username']
    self.password = loginConfig['password']
    if 'startDate' in loginConfig:
      self.startDate = loginConfig['startDate']
    if 'endDate' in loginConfig:
      self.endDate = loginConfig['endDate']

  def login(self):
    # cookies = self.checkLoginStatus()
    # if len(cookies) > 0:
    #   self.browser.get('https://waimaie.meituan.com/new_fe/login_gw#/login')
    #   self.browser.delete_all_cookies()
    #   for cookie in cookies:
    #     if cookie['domain'] == '.meituan.com':
    #       self.browser.add_cookie(cookie)
    #   self.browser.get('https://yiyao.meituan.com/main/frame#/page/medicine/e/b2cOrder/#/home')
    #   for cookie in cookies:
    #     if cookie['domain'] == 'yiyao.meituan.com':
    #       self.browser.add_cookie(cookie)
    # else:
      self.browser.get('https://waimaie.meituan.com/new_fe/login_gw#/login')
      time.sleep(1)
      self.utils.find_element('//input[@id="login"]').send_keys(self.username)
      self.utils.find_element('//input[@id="password"]').send_keys(self.password)
      self.utils.find_element('//label[@for="checkbox"]').click()
      self.utils.find_element('//button[contains(@class,"ep-login_btn")]').click()
      # cookies = self.browser.get_cookies()
      # self.utils.writeJson(self.cookieFile, cookies)
      time.sleep(5)

  def checkLoginStatus(self):
    if os.path.exists(self.cookieFile):
      cookies = self.utils.readJson(self.cookieFile)
      if self.checkCookiesExpire(cookies):
        return cookies
      return {}
    return {}
  def checkCookiesExpire(self, cookies):
    infoUrl = 'https://yiyao.meituan.com/health/center/pc/home?region_id={}&region_version={}'.format(self.getItem('region_id'), self.getItem('region_version'))
    data = requests.get(infoUrl, headers= self.getHeaders('fe_com.sankuai.yiyao.shangjia.main'), cookies= self.getRequestCookie(cookies))
    content = data.content.decode('utf-8')
    jsonContent = json.loads(content)
    if jsonContent['code'] == 0:
      return True
    return False

  def start(self):
    self.login()
    try:
      self.browser.get('https://yiyao.meituan.com/main/frame#/page/medicine/e/b2cOrder/#/home')
      time.sleep(1)
      # self.browser.switch_to.frame('hashframe')
      # WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="order-list"]')))
      time.sleep(1)
      page = 1
      cursor = ''
      while True:
        data = self.getList(page, cursor)
        self.getListImage(data)
        page = page + 1
        cursor = data['data']['cursor']
        if page > data['data']['totalPage']:
          break
    except Exception as e:
      print(e)

  def getListImage(self, data):
    requestData = []
    window_handles = self.browser.window_handles
    for order in data['data']['content']:
      try:
        ordercode = order['orderResult']['orderViewId']
        poiId=order['orderResult']['poiId']
        hasPrescriptionDetail = order['orderResult']['hasPrescriptionDetail']
        isRxOrder = order['orderResult']['isRxOrder']
        if hasPrescriptionDetail and isRxOrder: #处方药
          detailUrl = 'https://yiyao.meituan.com/main/frame#/page/ysorder#/detail?orderViewId={}&poiId={}&isFromOrder=b2cOrder'.format(ordercode, poiId)
          self.browser.execute_script('window.open("'+ detailUrl +'")')
          window_handles = self.browser.window_handles
          self.browser.switch_to.window(window_handles[1])
          time.sleep(1)
          self.browser.switch_to.frame('hashframe')
          WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="boo-carousel-list"]')))
          time.sleep(1)
          imageUrl = self.utils.find_element('//div[@class="boo-carousel-list"]//img').get_attribute('src')
          requestData.append({
            "otherOrderCode": ordercode,
            "prescriptionImageList": [imageUrl],
          })
      except Exception as e:
        print(e)
      finally:
        if len(window_handles)>1:
            self.browser.close()
            window_handles.pop()
            self.browser.switch_to.window(window_handles[0])
    self.utils.uplaodImg(requestData)

  def getItem(self, name):
    cookies = self.browser.get_cookies()
    for cookie in cookies:
        if (cookie['name']==name):
            return cookie['value']
    
    return ""
  def getTraceId(self):
    try:
      randomid = str(uuid.uuid1()).replace("-", "")
      pre = randomid[0:16]
      next= randomid[16:]
      arrays = []
      for i in range(0,16):
        arrays.append(format(int(pre[15 - i], 16) ^ int(next[15 - i], 16), 'X'))
      result = ''.join(arrays)
      return str(int(result,16))
    except Exception as e:
      print(e)
      return ''

  def getRequestCookie(self, cookies):
    login_cookies = {}
    for cookie in cookies:
      login_cookies[cookie['name']] = cookie['value']
    return login_cookies

  def getList(self, page, cursor):
    data = {
      "token": self.getItem('token'),
      "acctId": self.getItem('acctId'),
      "wmPoiId": self.getItem('wmPoiId'),
      "bsid": self.getItem('bsid'),
      "appType": 3,
      "orderViewIdOrDaySeq": "",
      "itemName": "",
      "upc": "",
      "recipientName": "",
      "recipientPhone": "",
      "orderStartDate": self.startDate,
      "orderEndDate": self.endDate,
      "spPkgNum": "",
      "orderTag": "",
      "page": page,
      "size": 20,
      "ascOrder": False
    }
    if cursor!='':
      data['cursor'] = cursor
    headers = self.getHeaders('fe_com.sankuai.yiyaobb2cpf.merchant')
    result = requests.post('https://yiyao.meituan.com/health/pc/order/list/query?ignoreSetRouterProxy=true'
    , data=json.dumps(data), headers= headers, cookies= self.getRequestCookie(self.browser.get_cookies()))
    content = result.content.decode('utf-8')
    return json.loads(content)

  def getHeaders(self, appkey):
    headers = {
      'Host': 'yiyao.meituan.com',
      'M-APPKEY': appkey,
      'M-TRACEID': self.getTraceId(),
      'Origin': 'https://yiyao.meituan.com',
      'Referer': 'https://yiyao.meituan.com/page/medicine/e/b2cOrder/',
      'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0.0.0 Safari/537.36',
      'sec-ch-ua':'"Not/A)Brand";v="99", "Google Chrome";v="115", "Chromium";v="115"',
      'sec-ch-ua-mobile':'?0',
      'sec-ch-ua-platform':'"Windows"',
      'Sec-Fetch-Dest':'empty',
      'Sec-Fetch-Mode':'cors',
      'Sec-Fetch-Site': 'same-origin',
      'Pragma':'no-cache',
      'Content-Type': 'application/json;charset=UTF-8',
      'Connection': 'keep-alive',
      'Cache-Control':'no-cache',
      'Accept-Language':'zh-CN,zh;q=0.9,en;q=0.8,und;q=0.7',
      'Accept-Encoding':'gzip, deflate, br',
      'Accept':'application/json, text/plain, */*',
    }
    return headers
if __name__ == '__main__':
  tmall = MeituanPrescription()
  tmall.start()
import os
import time
from selenium.webdriver.common.keys import Keys
from selenium import webdriver
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
from requests.auth import HTTPBasicAuth
from common import utils
import pandas as pd
import pickle
class TmallPrescription:
  


  def __init__(self) -> None:
    USER_DIR=r"C:\Users\taosen\AppData\Local\Google\Chrome\User Data"
    chrome_option = webdriver.ChromeOptions()
    chrome_option.add_argument("disable-blink-features=AutomationControlled")
    # chrome_option.add_argument("--user-data-dir={}".format(USER_DIR))
    # chrome_option.add_argument('--no-sandbox')  # fix:DevToolsActivePort file doesn't exist
    # chrome_option.add_argument('--disable-gpu')  # fix:DevToolsActivePort file doesn't exist
    # chrome_option.add_argument('--disable-dev-shm-usage')  # fix:DevToolsActivePort file doesn't exist
    # chrome_option.add_argument('--remote-debugging-port=9222')  # fix:DevToolsActivePort file doesn't
    self.browser =webdriver.Chrome( chrome_options=chrome_option)
    self.utils = utils(self.browser)
    self.cookieFile = "tmallcookies.json"
    self.loadConfig()
    with open("stealth.min.js", "r", encoding="utf-8") as f:
      js_code = f.read()
  #防止selenium被认出来,隐藏其特征
    self.browser.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
      "source": js_code
    })
    self.browser.maximize_window()

  def loadConfig(self):
    loginConfig = self.utils.readJson('./tmall.json')
    self.username = loginConfig['username']
    self.password = loginConfig['password']



  def login(self):
    self.browser.get('https://loginmyseller.taobao.com/')
    self.browser.switch_to.frame('alibaba-login-box')
    time.sleep(1)
    self.utils.find_element('//input[@name="fm-login-id"]').send_keys(self.username)
    self.utils.find_element('//input[@name="fm-login-password"]').send_keys(self.password)
    self.utils.find_element('//div[@class="fm-btn"]/button[contains(@class,"password-login")]').click()
    self.browser.switch_to.default_content()
    # bcookies = self.browser.get_cookies() #获取登录后的cookie，进行循环取值添加到自定义字典里面
    # self.utils.writeJson( self.cookieFile, bcookies)
    # time.sleep(3)
    # print('登录获取cookie成功')

  def cookie(self):
    if os.path.exists("tmallcookies.json"):#判断这个文件是否存在
      cookies_pickle = self.utils.readJson(self.cookieFile)
      url='https://myseller.taobao.com/home.htm/SellManage/all?current=1&pageSize=20'
      self.browser.get(url)
      time.sleep(2)
      for cookie in cookies_pickle:#把cookie值加入到浏览器里面
        if cookie['domain'] is not '.taobao.com':
          cookie['domain'] = '.taobao.com'
        self.browser.add_cookie(cookie)  # "expires": None
      self.browser.get(url)#这个是再次刷新这不不可少
      time.sleep(3)
      try:
          if self.browser.find_element(By.XPATH, '//div[@class="login-page"]'):#判断登录存在，执行登录
              print('cookie失效重新登录')
              return False
      except:
          print('使用cookie登录成功')
          return True
    else:
      return False

  def start(self):
    # if not self.cookie():
    # self.login()
    time.sleep(3)
    if os.path.exists('tmall.csv'):
      new_df = pd.read_csv('tmall.csv', usecols=[0])
    else:
      new_df = pd.DataFrame(columns=['页码'])
    page = 1
    try:
      while True:
        self.browser.get('https://myseller.taobao.com/home.htm/SellManage/all?current='+ str(page) +'&pageSize=20')
        WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//table[@role="table"]')))
        time.sleep(3)
        plist = self.browser.find_elements(by= By.XPATH, value= '//div[@class="product-desc"]')
        if len(plist)==0:
          continue
        text = ''
        for product in plist:
          text = text + product.text
        for keyword in utils.keywords:
          if keyword in text:
            for product in plist:
              if keyword in product.text:
                row = { '页码': page, '标题': product.text, '关键字': keyword}
            new_df = new_df.append(row,ignore_index=True)
        new_df = new_df.append({ '页码': page, '标题': '', '关键字': ''},ignore_index=True)
        new_df.to_csv('tmall.csv', index=False)
        page = page + 1

    except Exception as e:
      print(e)
    new_df.to_csv('tmall.csv', index=False)
  

if __name__ == '__main__':
  tmall = TmallPrescription()
  tmall.start()
import os
import sys
curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)
import time
from selenium.webdriver.common.keys import Keys
from selenium import webdriver
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
import pandas as pd
import json
from datetime import datetime
from common.utils.driver import detection
from common.utils.driver import Driver
from common.service import service
from chardet.universaldetector import UniversalDetector
import gzip


if getattr(sys, 'frozen', False):  # 如果是打包后的 exe
    base_path = sys._MEIPASS  # PyInstaller 的临时解压目录
    config_file_path = os.path.join(os.path.dirname(sys.executable), "config.json")
else:
    base_path = os.path.dirname(__file__)
    config_file_path = os.path.join(base_path, "config.json")
print(config_file_path)
# 读取配置文件函数
def read_config():
    try:
        with open(config_file_path, 'r', encoding='utf-8') as file:
            config = json.load(file)
            print("读取配置文件:", config)
            return config
    except Exception as e:
        print(f"读取配置文件失败: {e}")
        return None

class PddPrescription:
  def __init__(self, account, watch_folder) -> None:
        username = account.get('username')
        self.browser = detection(f'pdd_prescription_{username}')
        self.driver = Driver(self.browser)
        self.account = account
        self.watch_folder = watch_folder


  def login(self, username, password):
    self.browser.get('https://mms.pinduoduo.com/login/')
    time.sleep(1)
    self.driver.find_element('//div[@class="tab-operate"]//div[.="账号登录"]').click()
    self.driver.find_element('//input[@id="usernameId"]').send_keys(username)
    self.driver.find_element('//input[@id="passwordId"]').send_keys(password)
    self.driver.find_element('//button[@data-testid="beast-core-button"]').click()
    time.sleep(2)
    if self.driver.doesWebElementExist('//div[@class="vertify-code"]'):
        print(f'检测到短信验证码，等待60s手动处理...')
        WebDriverWait(self.browser, 60).until_not(EC.presence_of_element_located((By.XPATH, '//div[@class="vertify-code"]')))
  
  def logout(self):
    # self.driver.find_element('//div[@class="user-info-top"]/div[@class="user-name"]').click()
    self.browser.execute_script("document.evaluate('//div[@class=\"user-info-bottom\"]//div[@class=\"logout\"]',document).iterateNext().click()")
    # self.browser.find_element(By.XPATH, '//div[@class="user-info-bottom"]//div[@class="logout"]').click()


  def start(self):
    shop = self.account.get('shopName')
    print(f'开始处理店铺: {shop}')
    self.browser.get('https://mms.pinduoduo.com/orders/medicine/exportList')
    time.sleep(2)
    if 'login' in self.browser.current_url:
        print(f'店铺 {shop} 需要登录')
        self.login(self.account.get('username'), self.account.get('password'))
        time.sleep(3)
    self.downloadReport()
  def stop(self):
     print('拉取pdd处方签信息结束，关闭app')
     self.browser.quit()
    #  sys.exit()

  # 检查下载文件夹有没有今天的下载文件
  def checkTodayReport(self):
    today = datetime.today().strftime('%Y-%m-%d')
    latest_file = max(
      (os.path.join(self.watch_folder, f) for f in os.listdir(self.watch_folder) if f.endswith(('.gz', '.csv'))),
        key=os.path.getmtime,
        default=None
      )
    if today in latest_file:
       return True
    return False

  #检查下载页有没有可下载的资源
  def downloadReport(self):
     today = datetime.today().strftime('%Y-%m-%d')
     self.browser.get('https://mms.pinduoduo.com/orders/medicine/exportList')
     WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="download-item"]')))
     first_item = self.driver.find_element('//div[@class="download-item"][1]')
     first_item_report_time =  first_item.find_element(By.XPATH, './/div[.="报表生成时间"]/following-sibling::div').text
     if today not in first_item_report_time:
        self.generateReport()
        return
     while '下载报表' not in  self.browser.find_element(By.XPATH, '//div[@class="download-item"][1]//button').text:
        time.sleep(60) #5分钟刷新
        self.downloadReport()
        return
     self.browser.find_element(By.XPATH, '//div[@class="download-item"][1]//button').click()
     time.sleep(10)
     return True

  
  def generateReport(self):
    self.browser.get('https://mms.pinduoduo.com/orders/medicine/export')
    WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//button[.="生成报表"]')))
    time.sleep(2)
    self.driver.find_element('//button[.="生成报表"]').click()
    time.sleep(2)
    self.downloadReport()

if __name__ == '__main__':
  config = read_config()
  accounts = config.get('accounts', [])
  watch_folder = config.get('watch_folder')
  for account in accounts:
    pdd = PddPrescription(account, watch_folder)
    try:
      pdd.start()
    except Exception as e:
      print(f"店铺 {account.get('shopName')} 处理失败: {e}")
    finally:
      pdd.stop()
__version__ = '1.0.3'
import rpa as r
import pandas as pd
import time
from selenium.webdriver.common.keys import Keys
from selenium import webdriver
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select
class CmsArticle:

  def __init__(self) -> None:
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
  
  def waitForEle(self,ele, timeout=10):
    while True:
      if r.exist(ele):
        return True
      time.sleep(1)
      timeout = timeout - 1
      if timeout < 0:
        return False

  def read_excel(self, excel):
    df = pd.read_excel(excel)
    return df


  def isAlertPersent(self):
    try:
      self.browser.switch_to.alert
      return True
    except Exception as e:
      return False
    
  def start(self):
    # r.url('http://cms.jianke.com/SiteManage/ArticleList.aspx?clsId=779')
    # df = self.read_excel('data.xlsx')
    # r.select('//*[@id="SearchKey"]', 'Id')
    # r.wait(1)
    # r.click('//input[@id="SearchAll"]')
    # for index, row in df.iterrows():
    #   id = row['id']
    #   r.type('//input[@id="tbSearch"]' ,str(id))
    #   r.wait(1)
    #   r.click('//*[@id="btnSearch"]')
    #   r.wait(1)
    #   r.click('//*[@id="gvList_ImageButton1_0"]')
    #   r.keyboard('[enter]')
    #   r.wait(5)
    self.browser.get('http://cms.jianke.com/Security/userlogin.aspx?returnurl=http://cms.jianke.com/default.aspx')
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="menu"]')))
    self.browser.get('http://cms.jianke.com/SiteManage/ArticleList.aspx?clsId=779')
    time.sleep(1)
    df = self.read_excel('data_1.xlsx')
    select = Select(self.browser.find_element_by_id('SearchKey'))
    select.select_by_value('Id')
    self.browser.find_element_by_xpath('//input[@id="SearchAll"]').click()
    for index, row in df.iterrows():
      id = row['id']
      print(id)
      self.browser.find_element_by_xpath('//input[@id="tbSearch"]').clear()
      self.browser.find_element_by_xpath('//input[@id="tbSearch"]').send_keys(str(id))
      time.sleep(1)
      self.browser.find_element_by_xpath('//*[@id="btnSearch"]').click()
      time.sleep(1)
      self.browser.find_element_by_xpath('//*[@id="gvList_ImageButton1_0"]').click()
      time.sleep(1)
      timealert = self.browser.switch_to.alert
      timealert.accept()
      r.wait(8)
    
if __name__== "__main__":
   print('开始执行')
   cms = CmsArticle()
   cms.start()
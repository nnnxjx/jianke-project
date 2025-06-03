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
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.chrome.service import Service
from common.utils import base
from webdriver_manager.chrome import ChromeDriverManager
def detection():
    chrome_option = webdriver.ChromeOptions()
    chrome_option.add_argument("disable-blink-features=AutomationControlled")
    browser =webdriver.Chrome(service=Service(ChromeDriverManager().install()),options=chrome_option)
    stealthpath = base.get_resource_path('./resources/stealth.min.js')
    with open(stealthpath, "r", encoding="utf-8") as f:
      js_code = f.read()
  #防止selenium被认出来,隐藏其特征
    browser.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
      "source": js_code
    })
    browser.maximize_window()
    return browser

class Driver:
  def __init__(self, driver: WebDriver) -> None:
    self.browser = driver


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
      return element
    except Exception as e:
      print(e)
      return None

  def closeMoreHandles(self):
    window_handles = self.browser.window_handles
    while len(window_handles)>1:
        self.browser.switch_to.window(window_handles[-1])
        self.browser.close()
        window_handles = self.browser.window_handles
    self.browser.switch_to.window(window_handles[0])

  def doesWebElementExist(self, xpath: str):
    try:
      self.browser.find_element(By.XPATH, xpath)
      return True
    except Exception as e:
      return False

  def clickBlankArea(self):
    # action = ActionChains(self.browser)
    # action.move_by_offset(0,0).click().perform()
    self.browser.execute_script("arguments[0].blur();", self.browser.switch_to.active_element)

  def waitThirdplatform(self, keywordinurl, timeout = 120):
    while(True):
        if  keywordinurl in  self.browser.current_url:
            return True
        timeout = timeout - 1
        time.sleep(1)
        if timeout < 0:
            return False
        
  def checkDevTools(self):
    self.browser.execute_script('document.oncontextmenu = function () {return false;};')
    self.browser.execute_script('document.onkeydown = function (e) {if (e.keyCode === 123) {return false;}};')

  def deleteEle(self, xpath):
      self.browser.execute_script('var ele = document.evaluate(\''+ xpath +'\',document).iterateNext();ele.parentNode.removeChild(ele);')

  def not_remember_password(self, xpath):
     self.browser.execute_script('document.evaluate(\'{}\',document).iterateNext().setAttribute("autocomplete", "new-password");'.format(xpath))

  def coverEle(self, xpath, color="white"):
      js ='''
        var coverDiv = document.createElement("div");
        coverDiv.style.position = "absolute";
        coverDiv.style.top = 0;coverDiv.style.left = 0;
        coverDiv.style.width = "100%";
        coverDiv.style.height = "100%";
        coverDiv.style.backgroundColor = "{}";
        coverDiv.style.zIndex = 1000;
        var ele = document.evaluate(\'{}\',document).iterateNext();
        ele.style.position="relative";
        ele.appendChild(coverDiv);
        '''.format(color, xpath)
      self.browser.execute_script(js)
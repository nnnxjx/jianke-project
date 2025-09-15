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
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from common.utils import base
from webdriver_manager.chrome import ChromeDriverManager
from selenium.common.exceptions import TimeoutException, NoSuchElementException
import undetected_chromedriver as uc
def detection(userdatapath):
    local_appdata = os.environ.get('LOCALAPPDATA')
    local_program_files = os.environ.get('PROGRAMFILES')
    chrome_path = os.path.join(local_program_files, 'Google', 'Chrome', 'Application', 'chrome.exe')
    if not os.path.exists(chrome_path):
      raise FileNotFoundError("请安装chrome浏览器")
    userdatapath = userdatapath if userdatapath else 'UserDataRPA'

    userdata_path = os.path.join(local_appdata, 'Google', 'Chrome', userdatapath)
    chrome_option = webdriver.ChromeOptions()
    chrome_option.binary_location = chrome_path  # 指定Chrome浏览器的路径
    chrome_option.add_argument("start-maximized")
    chrome_option.add_argument("--user-data-dir=" + userdata_path)  # 指定用户数据目录
    chrome_option.add_argument("--disable-blink-features=AutomationControlled")  # 禁用Blink相关的自动化标志
    chrome_option.add_experimental_option("excludeSwitches", ["enable-automation"])
    chrome_option.add_experimental_option('useAutomationExtension', False)
    service = Service(executable_path=base.get_resource_path("./resources/chromedriver139.exe")) 
    browser =webdriver.Chrome(options=chrome_option,service=service)
    stealthpath = base.get_resource_path('./resources/stealth.min.js')
    with open(stealthpath, "r", encoding="utf-8") as f:
      js_code = f.read()
  #防止selenium被认出来,隐藏其特征
    browser.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
      "source": js_code
    })
  #   browser.maximize_window()
    return browser

def edge_detection(userdatapath):
    local_appdata = os.environ.get('LOCALAPPDATA')
    local_program_files = os.path.join('C:', 'Program Files (x86)')
    edge_path = os.path.join(local_program_files, 'Microsoft', 'Edge', 'Application', 'msedge.exe')
    if not os.path.exists(edge_path):
      raise FileNotFoundError("请安装edge浏览器")
    # userdatapath = userdatapath if userdatapath else 'UserDataRPA'
    edge_option = webdriver.EdgeOptions()
    edge_option.binary_location = edge_path  # 指定Edge浏览器的路径
    edge_option.add_argument("start-maximized")
    # edge_option.add_argument("--user-data-dir=" + userdatapath)  # 指定用户数据目录
    edge_option.add_argument("--disable-blink-features=AutomationControlled")  # 禁用Blink相关的自动化标志
    edge_option.add_experimental_option("excludeSwitches", ["enable-automation"])
    edge_option.add_experimental_option('useAutomationExtension', False)
    service = Service(executable_path=base.get_resource_path("./resources/msedgedriver140.exe")) 
    browser =webdriver.Edge(options=edge_option,service=service)
    return browser

def undriver_detection():
  chrome_option = uc.ChromeOptions()
  local_appdata = os.environ.get('LOCALAPPDATA')
  chromium_path = os.path.join(local_appdata, 'Chromium', 'Application', 'chrome.exe')
  if not os.path.exists(chromium_path):
    raise FileNotFoundError("未安装sincerely，请先安装sincerely")
  userdata_path = os.path.join(local_appdata, 'Chromium', 'User Data')
  # chrome_option.add_argument("start-maximized")
  chrome_option.binary_location = chromium_path  # 指定Chrome浏览器的路径
  chrome_option.add_argument("--user-data-dir=" + userdata_path)  # 指定用户数据目录
  chrome_option.add_argument("--profile-directory=Default") 
  # chrome_option.add_argument("--disable-blink-features=AutomationControlled")  # 禁用Blink相关的自动化标志
  # chrome_option.add_experimental_option("excludeSwitches", ["enable-automation"])
  # chrome_option.add_experimental_option('useAutomationExtension', False)

  browser = uc.Chrome(options=chrome_option
  , driver_executable_path=base.get_resource_path("./resources/chromedriver134.exe"),
    use_subprocess=True)
  browser.maximize_window()
  return browser

def sincerely_detection():
    local_appdata = os.environ.get('LOCALAPPDATA')
    chromium_path = os.path.join(local_appdata, 'Chromium', 'Application', 'chrome.exe')
    if not os.path.exists(chromium_path):
      raise FileNotFoundError("未安装sincerely，请先安装sincerely")
    userdata_path = os.path.join(local_appdata, 'Chromium', 'User Data')
    service = Service(executable_path=base.get_resource_path("./resources/chromedriver134.exe")) 
    # 创建一个ChromeOptions对象，用于配置Chrome浏览器的设置
    options = webdriver.ChromeOptions()
    options.binary_location = chromium_path  # 指定Chrome浏览器的路径
    options.add_argument("--user-data-dir=" + userdata_path)  # 指定用户数据目录
    options.add_argument("--disable-blink-features=AutomationControlled")  # 禁用Blink相关的自动化标志
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option('useAutomationExtension', False)
    browser = webdriver.Chrome(options=options, service=service)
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
    action = ActionChains(self.browser)
    action.move_by_offset(0,0).click().perform()

  def element_blur(self):
    self.browser.execute_script("arguments[0].blur();", self.browser.switch_to.active_element)

  def element_focus(self, element):
    self.browser.execute_script("arguments[0].focus();", element)
    self.browser.execute_script("arguments[0].click();", element)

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

  def wait_for_element(self, xpath, timeout=10):
        """等待元素出现"""
        try:
            element = WebDriverWait(self.browser, timeout).until(
                EC.presence_of_element_located((By.XPATH, xpath))
            )
            return element
        except TimeoutException:
            return None
    
  def wait_for_clickable(self, xpath, timeout=10):
      """等待元素可点击"""
      try:
          element = WebDriverWait(self.browser, timeout).until(
              EC.element_to_be_clickable((By.XPATH, xpath))
          )
          return element
      except TimeoutException:
          return None
  
  def safe_click(self, xpath, timeout=10):
      """安全点击元素"""
      element = self.wait_for_clickable(xpath, timeout)
      if element:
          self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", element)
          try:
              element.click()
              return True
          except Exception:
              # 如果普通点击失败，尝试JS点击
              self.browser.execute_script("arguments[0].click();", element)
              return True
      return False
  
  def safe_type(self, xpath, text, clear=True, timeout=10):
      """安全输入文本"""
      element = self.wait_for_element(xpath, timeout)
      if element:
          self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", element)
          if clear:
              element.clear()
          element.send_keys(text)
          return True
      return False
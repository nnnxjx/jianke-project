import rpa as r
from selenium import webdriver
import time
def rpa_init():
  r.init()
  r.url('http://test.jianke.com/a.html')
  r.dom('document.getElementsByTagName("iframe")[0].id = "test"')
  #r.dom('document.domain="jianke.com"')
  switch = r.frame('test')
  r.wait(1)
  print(switch)
  r.type('//*[@id="app"]//input', 'test')
  print(r.present('//*[@id="app"]'))

def selenium_init():
    driver = webdriver.Chrome()
    driver.maximize_window()
    driver.get('http://test.jianke.com/a.html')
    driver.execute_script('document.getElementsByTagName("iframe")[0].id = "test"')
    driver.switch_to.frame('test')
    driver.find_element_by_xpath('//*[@id="app"]//input').send_keys('test')
    print(1)
    time.sleep(60)
    print(2)
rpa_init()

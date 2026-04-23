import time
from selenium import webdriver
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By

def init(driver: WebDriver):
  driver.get('http://sjcm.jianke-inc.com/BIReport')
  time.sleep(5)
  login(driver)
  time.sleep(5)
  try:
    driver.get('http://sjcm.jianke-inc.com/BIReport')
    WebDriverWait(driver, 10).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="BI"]')))
    driver.find_element(By.XPATH,'//div[@class="BI"]//span[@title="平台运营部"]').click()
    time.sleep(1)
    driver.find_element(By.XPATH,'//div[@class="BI"]//span[@title="用户数据"]').click()
    time.sleep(1)
    driver.find_element(By.XPATH,'//div[@class="BI"]//span[@title="搜索数据"]').click()
    time.sleep(1)
    driver.find_element(By.XPATH,'//div[@class="BI"]//span[@title="关键词搜索统计"]').click()
    time.sleep(5)
    driver.execute_script('document.getElementsByTagName("iframe")[0].id = "keyword"')
    driver.switch_to.frame('keyword')
    WebDriverWait(driver, 120).until(EC.visibility_of_element_located((By.XPATH, '//span[@value="关键词搜索结果统计"]')))
    time.sleep(5)
    driver.find_element(By.XPATH,'//span[@value="关键词搜索结果统计"]').click()
    time.sleep(60)
  except Exception as e:
    print('关键词搜索结果'+ str(e))


def login(driver: WebDriver):
  driver.find_element(By.ID,'userName').send_keys('fulinglin')
  driver.find_element(By.ID,'password').send_keys('fll2017400181fll')
  driver.find_element(By.XPATH,'//button[@type="submit"]').click()

if __name__ == '__main__':
  driver = webdriver.Chrome()
  driver.maximize_window()
  init(driver)
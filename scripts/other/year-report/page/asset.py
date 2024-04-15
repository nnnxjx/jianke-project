import time
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.remote.webdriver import WebDriver
from reportenum import errorEnum
from selenium.webdriver.support.ui import Select
class Asset():
  def page(driver: WebDriver):
      WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.ID, 'zcform')))
      time.sleep(1)
      #clear
      driver.find_element_by_id('assetsTotalAmount').clear()
      driver.find_element_by_id('equityAmount').clear()
      driver.find_element_by_id('salesAmount').clear()
      driver.find_element_by_id('businessAmount').clear()
      driver.find_element_by_id('profitsAmount').clear()
      driver.find_element_by_id('netProfitAmount').clear()
      driver.find_element_by_id('taxAmount').clear()
      driver.find_element_by_id('liabilitiesAmount').clear()

      #set
      driver.find_element_by_id('assetsTotalAmount').send_keys(str(0))
      driver.find_element_by_id('equityAmount').send_keys(str(0))
      driver.find_element_by_id('salesAmount').send_keys(str(0))
      driver.find_element_by_id('businessAmount').send_keys(str(0))
      driver.find_element_by_id('profitsAmount').send_keys(str(0))
      driver.find_element_by_id('netProfitAmount').send_keys(str(0))
      driver.find_element_by_id('taxAmount').send_keys(str(0))
      driver.find_element_by_id('liabilitiesAmount').send_keys(str(0))

      driver.find_element_by_xpath('//*[@id="assetsIsShow2"]').click()
      driver.find_element_by_xpath('//*[@id="equityIsShow2"]').click()
      driver.find_element_by_xpath('//*[@id="liabilitiesIsShow2"]').click()
      driver.find_element_by_xpath('//*[@id="salesIsShow2"]').click()
      driver.find_element_by_xpath('//*[@id="businessIsShow2"]').click()
      driver.find_element_by_xpath('//*[@id="profitsIsShow2"]').click()
      driver.find_element_by_xpath('//*[@id="netProfitIsShow2"]').click()
      driver.find_element_by_xpath('//*[@id="taxIsShow2"]').click()

      driver.find_element_by_xpath('//div[@class="table-bottom"]/input[@type="button"]').click()
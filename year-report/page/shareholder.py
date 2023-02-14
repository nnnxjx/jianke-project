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
class Shareholder():
  def page(driver: WebDriver, leRep, ):
    WebDriverWait(driver, 60).until(EC.presence_of_element_located((By.ID, 'infoDivCzqk')))
    time.sleep(1)
    driver.find_element_by_xpath('//*[@id="infoDivCzqk"]/div[3]/input[2]').click()
    WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.ID, 'iframeCzqk')))
    time.sleep(1)
    driver.switch_to.frame('iframeCzqk')
    driver.find_element_by_xpath('//*[@id="userName"]').send_keys(leRep)
    driver.find_element_by_xpath('//*[@id="capShould"]').send_keys(str(0))
    driver.find_element_by_xpath('//*[@id="capShouldDate"]').send_keys('2050-07-01')
    driver.find_element_by_xpath('//*[@id="capShouldType_C"]').click()
    driver.find_element_by_xpath('//*[@id="capReal"]').send_keys(str(0))
    driver.find_element_by_xpath('//*[@id="capDate"]').send_keys('2050-07-01')
    driver.find_element_by_xpath('//*[@id="capType_C"]').click()
    driver.find_element_by_xpath('//*[@id="czid"]').click()
    time.sleep(1)
    driver.switch_to.default_content()
    WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.ID, 'table_2')))
    time.sleep(1)
    driver.find_element_by_xpath('//div[@class="table-bottom"]/input[@type="button"][2]').click()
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
class Partybuilding():
  def page(driver: WebDriver):
    WebDriverWait(driver, 10).until(EC.visibility_of_element_located((By.ID, 'partyform')))
    time.sleep(1)
    #clear
    driver.find_element_by_id('numParM').clear()
    #set
    driver.find_element_by_id('numParM').send_keys(str(0))
                                  
    driver.find_element_by_xpath('//*[@id="parIns4"]').click()
    driver.find_element_by_xpath('//*[@id="resParMSign2"]').click()
    driver.find_element_by_xpath('//*[@id="resParSecSign2"]').click()
    driver.find_element_by_id('partySaveNormal').click()
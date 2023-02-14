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
class SpecialEquipment():
  def page(driver: WebDriver):
    try:
      WebDriverWait(driver, 5).until(EC.alert_is_present())
      time.sleep(1)
      driver.switch_to.alert.accept()
      time.sleep(1)
    except Exception as e:
      print(0)
    try:
      WebDriverWait(driver, 10).until(EC.presence_of_element_located((By.ID, 'SpeEquipmentSaveNormal')))
      time.sleep(1)
      #clear
      driver.find_element_by_id('SPEEQUIPMENTUSAGE').clear()
      driver.find_element_by_id('SPEEQUIPMENTVALID').clear()
      #set
      driver.find_element_by_id('SPEEQUIPMENTUSAGE').send_keys(str(0))
      driver.find_element_by_id('SPEEQUIPMENTVALID').send_keys(str(0))
      driver.find_element_by_id('SpeEquipmentSaveNormal').click()
    except Exception as e:
      print(0)
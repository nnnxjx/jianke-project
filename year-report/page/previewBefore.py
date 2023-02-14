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
class PreviewBefore():
  def page(driver: WebDriver):
    WebDriverWait(driver, 10).until(EC.visibility_of_element_located((By.ID, 'submitReportButton')))
    time.sleep(1)
    driver.find_element_by_id('submitReportButton').click()
    time.sleep(1)
    WebDriverWait(driver, 60).until(EC.alert_is_present())
    time.sleep(1)
    driver.switch_to.alert.accept()
    WebDriverWait(driver, 60).until(EC.alert_is_present())
    time.sleep(1)
    driver.switch_to.alert.accept()
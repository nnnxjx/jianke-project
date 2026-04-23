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
class Equitychange():
  def page(driver: WebDriver):
    WebDriverWait(driver, 60).until(EC.presence_of_element_located((By.ID, 'infoDiv')))
    time.sleep(1)
    driver.find_element_by_xpath('//div[@class="table-bottom"]/input[@type="button"][2]').click()
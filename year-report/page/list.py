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
class List():
  def page(driver: WebDriver, year):
    WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.ID, 'table_2')))
    time.sleep(1)
    #查看是否有年报记录
    trs = driver.find_elements_by_xpath('//*[@id="table_2"]//tr')
    judegeRecord = str(year) + '年年度报告'
    for tr in trs:
      if judegeRecord in tr.text:
        return errorEnum.succeed
    driver.find_element_by_xpath('//*[@id="fill1"]/parent::* ').click()
    yearSelect = Select(driver.find_element_by_id('reportYear'))
    yearSelect.select_by_value(year)
    driver.find_element_by_xpath('//*[@id="woaicss_con1"]//a').click()
    WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.ID, 'noticeIframe')))
    driver.switch_to.frame('noticeIframe')
    driver.find_element_by_id('flag').click()
    driver.find_element_by_id('closeB').click()
    return ''
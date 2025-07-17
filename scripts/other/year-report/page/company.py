import time
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.remote.webdriver import WebDriver
from reportenum import errorEnum
from selenium.webdriver.support.ui import Select
class Company():
  def page(driver: WebDriver, address , mobile,):
    WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.CLASS_NAME, 'qiye-biaoge')))
    time.sleep(1)
    # for ele in driver.find_element_by_tag_name('input'):
    #   ele.clear()
    driver.find_element_by_id('entAddress').clear()
    driver.find_element_by_id('entZip').clear()
    driver.find_element_by_id('entPhone').clear()
    driver.find_element_by_id('entEmail').clear()
    driver.find_element_by_id('mainBusiact').clear()
    driver.find_element_by_id('empNumber').clear()
    driver.find_element_by_id('womEmpNum').clear()
    try:
      driver.find_element_by_id('colGraNum').clear()
      driver.find_element_by_id('graduatesNum').clear()
      driver.find_element_by_id('retSolNum').clear()
      driver.find_element_by_id('soldiersNum').clear()
      driver.find_element_by_id('disPerNum').clear()
      driver.find_element_by_id('disabilityNum').clear()
      driver.find_element_by_id('uneNum').clear()
      driver.find_element_by_id('unemploymentNum').clear()
    except Exception as e:
      print(0)
    #set
    driver.find_element_by_id('entAddress').send_keys(address)
    driver.find_element_by_id('entZip').send_keys('510000')
    driver.find_element_by_id('entPhone').send_keys(mobile)
    driver.find_element_by_id('entEmail').send_keys('13600000000@qq.com')
    driver.find_element_by_id('mainBusiact').send_keys(str(1))
    driver.find_element_by_id('empNumber').send_keys(str(1))
    driver.find_element_by_id('empnumberisshow2').click()
    driver.find_element_by_id('womEmpNum').send_keys(str(0))
    kongGuSelect = Select(driver.find_element_by_id('holdingsMsg'))
    kongGuSelect.select_by_value('3')
    # 从业 女性从业 企业控股
    driver.find_element_by_id("empnumberisshow2").click()
    driver.find_element_by_xpath('//*[@id="womEmpNumWhether" and @value="2"]').click()
    driver.find_element_by_xpath('//*[@id="holdingsMsgWhether" and @value="2"]').click()
    #对外担保  网站或网店  股东股权转让  购买其他公司股权
    try:
      driver.find_element_by_xpath('//*[@name="isGuarantee" and @value="2"]').click()
      driver.find_element_by_xpath('//*[@name="isWebradio" and @value="2"]').click()
      try:
        driver.find_element_by_xpath('//*[@name="isTransferStockradio" and @value="2"]').click()
      except:
          print(0)
      driver.find_element_by_xpath('//*[@name="isInveInforadio" and @value="2"]').click()
    except Exception as e:
      print(0)
    try:
      driver.find_element_by_id('colGraNum').send_keys('0')
      driver.find_element_by_id('graduatesNum').send_keys('0')
      driver.find_element_by_id('retSolNum').send_keys('0')
      driver.find_element_by_id('soldiersNum').send_keys('0')
      driver.find_element_by_id('disPerNum').send_keys('0')
      driver.find_element_by_id('disabilityNum').send_keys('0')
      driver.find_element_by_id('uneNum').send_keys('0')
      driver.find_element_by_id('unemploymentNum').send_keys('0')
    except Exception as e:
      print(0)
    driver.find_element_by_xpath('//*[@type="button"]').click()
    WebDriverWait(driver, 60).until(EC.alert_is_present())
    time.sleep(1)
    driver.switch_to.alert.accept()
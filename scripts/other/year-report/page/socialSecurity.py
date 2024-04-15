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
class SocialSecurity():
  def page(driver: WebDriver):
        WebDriverWait(driver, 10).until(EC.visibility_of_element_located((By.ID, 'sociafrom')))
        time.sleep(1)
        #clear
        driver.find_element_by_id('townNum').clear()
        driver.find_element_by_id('unemploymentNum1').clear()
        driver.find_element_by_id('medicalNum').clear()
        driver.find_element_by_id('injuryNum').clear()
        # driver.find_element_by_id('birthNum').clear()
        driver.find_element_by_id('TOTALWAGES_SO110').clear()
        driver.find_element_by_id('TOTALWAGES_SO210').clear()
        driver.find_element_by_id('TOTALWAGES_SO310').clear()
        # driver.find_element_by_id('TOTALWAGES_SO510').clear()

        driver.find_element_by_id('TOTALPAYMENT_SO110').clear()
        driver.find_element_by_id('TOTALPAYMENT_SO210').clear()
        driver.find_element_by_id('TOTALPAYMENT_SO310').clear()
        driver.find_element_by_id('TOTALPAYMENT_SO410').clear()
        # driver.find_element_by_id('TOTALPAYMENT_SO510').clear()

        driver.find_element_by_id('UNPAIDSOCIALINS_SO110').clear()
        driver.find_element_by_id('UNPAIDSOCIALINS_SO210').clear()
        driver.find_element_by_id('UNPAIDSOCIALINS_SO310').clear()
        driver.find_element_by_id('UNPAIDSOCIALINS_SO410').clear()
        # driver.find_element_by_id('UNPAIDSOCIALINS_SO510').clear()

        #set
        driver.find_element_by_id('townNum').send_keys(str(0))
        driver.find_element_by_id('unemploymentNum1').send_keys(str(0))
        driver.find_element_by_id('medicalNum').send_keys(str(0))
        driver.find_element_by_id('injuryNum').send_keys(str(0))
        # driver.find_element_by_id('birthNum').send_keys(str(0))
        driver.find_element_by_id('TOTALWAGES_SO110').send_keys(str(0))
        driver.find_element_by_id('TOTALWAGES_SO210').send_keys(str(0))
        driver.find_element_by_id('TOTALWAGES_SO310').send_keys(str(0))
        # driver.find_element_by_id('TOTALWAGES_SO510').send_keys(str(0))

        driver.find_element_by_id('TOTALPAYMENT_SO110').send_keys(str(0))
        driver.find_element_by_id('TOTALPAYMENT_SO210').send_keys(str(0))
        driver.find_element_by_id('TOTALPAYMENT_SO310').send_keys(str(0))
        driver.find_element_by_id('TOTALPAYMENT_SO410').send_keys(str(0))
        # driver.find_element_by_id('TOTALPAYMENT_SO510').send_keys(str(0))

        driver.find_element_by_id('UNPAIDSOCIALINS_SO110').send_keys(str(0))
        driver.find_element_by_id('UNPAIDSOCIALINS_SO210').send_keys(str(0))
        driver.find_element_by_id('UNPAIDSOCIALINS_SO310').send_keys(str(0))
        driver.find_element_by_id('UNPAIDSOCIALINS_SO410').send_keys(str(0))
        # driver.find_element_by_id('UNPAIDSOCIALINS_SO510').send_keys(str(0))

        driver.find_element_by_xpath('//*[@name="totalWagesWhether" and @value="2"]').click()
        driver.find_element_by_xpath('//*[@name="totalPaymentWhether" and @value="2"]').click()
        driver.find_element_by_xpath('//*[@name="unpaidSocialinsWhether" and @value="2"]').click()
        driver.find_element_by_id('socialNormal').click()
__version__ = '1.0.0'
from utils.utils import utils
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
class DyShelves:

  def __init__(self) -> None:
    self.utils = utils()
    self.utils.detection()
    self.broswer = self.utils.browser
    self.excel = 'douyin.xlsx'
  
  def start(self):
    self.broswer.get('https://fxg.jinritemai.com/ffa/g/spu-record?type=create&btm_ppre=a0.b0.c0.d0&btm_pre=a0.b0.c0.d0')
    WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//tbody[@class="ecom-g-table-tbody"]')))
    self.utils.find_element('//div[@class="ecom-g-tabs-tab"] and .="平台标品"').click()
    
if __name__== "__main__":
   dy = DyShelves
   dy.start()

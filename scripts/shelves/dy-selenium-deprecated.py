#deprecated
__version__ = '1.0.0'
import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
print(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import time
from utils import utils
from service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
import pyperclip
import tempfile
import requests
import re
import uuid
class DyShelves:

  def __init__(self) -> None:
    self.utils = utils()
    self.service = Service()
    self.utils.detection()
    self.browser = self.utils.browser
    self.excel = '/douyin.xlsx'
  
  def start(self):
    print(os.getcwd() + self.excel)
    df = self.utils.readFiles(os.getcwd() + self.excel)
    self.browser.get('https://fxg.jinritemai.com/ffa/g/spu-record?type=create&btm_ppre=a0.b0.c0.d0&btm_pre=a0.b0.c0.d0')
    WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//tbody[@class="ecom-g-table-tbody"]')))
    time.sleep(10)
    self.closeModal()
    self.utils.find_element('//div[@class="ecom-g-tabs-tab" and .="平台标品"]').click()
    for index, row in df.iterrows():
      print(row)
      time.sleep(2)
      self.shelve(row['SPU'], row['产品ID'], row['价格'])


  def shelve(self, spu, productId, price):
    self.utils.find_element('//div[@data-btm="c74711" and @style="display: block;"]//span[@class="ecom-g-sp-input"]/input').send_keys(Keys.CONTROL+'a')
    self.utils.find_element('//div[@data-btm="c74711" and @style="display: block;"]//span[@class="ecom-g-sp-input"]/input').send_keys(spu)
    self.closeModal()
    self.utils.find_element('//div[@data-btm="c74711" and @style="display: block;"]//button[.="查询"]').click()
    product = self.service.getProduct(productId)
    images = product['mainData']['images']
    itemImgs = list(map(lambda image: image['smaImageUrl'].replace('img750','img800'), images))
    handbook = product['handbook']
    commonTitle = handbook['commonTitle']
    brandDealerName = handbook['brandDealerName']
    packing = handbook['packing']
    approvalNumber = handbook['approvalNumber']
    title = handbook['brandDealerName'] + handbook['commonTitle'] + handbook['packing']
    time.sleep(2)
    if self.checkGoods(commonTitle,packing,approvalNumber,brandDealerName):
      self.utils.find_element('//tbody[@class="ecom-g-table-tbody"]//tr[contains(.,"{}") and contains(.,"{}") and contains(.,"{}") and contains(.,"{}")]//td//span[.="发布商品"]/a'
      .format(commonTitle,packing,approvalNumber,brandDealerName)).click()
      window_handles = self.browser.window_handles
      self.browser.switch_to.window(window_handles[1])
      self.detail(productId, title, itemImgs, price)
      self.browser.close()
      self.browser.switch_to.window(window_handles[0])
    else:
      return

  def downloadImgByUrl(self,url):
    dir_name = tempfile.gettempdir()
    if not os.path.exists(dir_name):
      os.makedirs(dir_name)
    imageName = str(uuid.uuid4())+ '.png'
    r = requests.get(url)
    with open(dir_name + '/'+imageName, 'wb') as f:
      f.write(r.content)
    return os.path.join(dir_name, imageName)

  def closeModal(self):
    if self.utils.doesWebElementExist('//div[@class="auxo-modal-content"]'):
      self.utils.find_element('//div[@class="auxo-modal-content"]/button[class="auxo-modal-close"]').click()
    if self.utils.doesWebElementExist('//div[@class="ecom-guide-normal-actions"]'):
      self.utils.find_element('//div[@class="ecom-guide-normal-actions"]//button').click()

  def detail(self, id, title, itemImgs, price):
    WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//main')))
    time.sleep(10)
    self.closeModal()
    self.utils.find_element('//div[@attr-field-id="商品标题"]//input').send_keys(title)
    time.sleep(1)
    self.uploadImgs(itemImgs)
    self.priceItem(id, price)
    self.delivery()
    self.utils.find_element('//div[contains(@class,"index_footer")]/button').click()
  
  def uploadImgs(self,itemImgs):
    imageElements = self.browser.find_elements(By.XPATH, '//div[@attr-field-id="主图"]//picture')
    if len(imageElements)< 3:
      leftposition = 5 - len(imageElements)
      for p in (leftposition, 5):
        hover_element = WebDriverWait(self.browser, 10).until(
          EC.presence_of_element_located((By.XPATH, '//div[@attr-field-id="主图"]//div[contains(@class,"upload_buttonGroup")][{}]'.format(str(p-leftposition)))))
        actions = ActionChains(self.browser)
        actions.move_to_element(hover_element)
        time.sleep(2)
        self.utils.find_element('//div[contains(@data-b-relation-ship,"主图")]//input[@type="file"]').click()
        pyperclip.copy(itemImgs[p-leftposition]) 
        actions.key_down(Keys.CONTROL).send_keys('v').key_up(Keys.CONTROL).perform()
        actions.key_down(Keys.ENTER).perform()
        time.sleep(2)

    for ele in imageElements:
      image = ele.find_element(By.XPATH,'//img').get_attribute('src')
      pngimage = image.replace('image', 'png')
      self.utils.find_element('//div[@attr-field-id="商品详情"]//div[contains(@class,"upload_batch-image-upload")]').click()
      hover_element = WebDriverWait(self.browser, 10).until(
        EC.presence_of_element_located((By.XPATH, '//div[@attr-field-id="商品详情"]//div[contains(@class,"upload_batch-image-upload")]')))
      actions = ActionChains(self.browser)
      actions.move_to_element(hover_element)
      time.sleep(2)
      url = self.downloadImgByUrl(pngimage)
      self.browser.find_element(By.XPATH, '//div[contains(@data-b-relation-ship,"商品详情")]//input[@type="file"]').send_keys(url)
      time.sleep(2)

  def priceItem(self, productId, price):
    self.utils.find_element('//div[@attr-field-id="价格与库存"]//td[contains(@class,"attr-column-field_price")]').send_keys(str(price))
    self.utils.find_element('//div[@attr-field-id="价格与库存"]//td[contains(@class,"attr-column-field_code")]').send_keys(str(productId))

  def delivery(self):
    self.utils.find_element('//div[@attr-field-id="运费模板"]//div[@class="ecom-g-select-selector"]').click()
    time.sleep(1)
    self.utils.find_element('//div[@title="满19元包邮"]').click()


  def checkGoods(self, genericName, spec, approvalNumber, factory):
    if(self.utils.doesWebElementExist(
      '//tbody[@class="ecom-g-table-tbody"]//tr//td[contains(.,"{}") and contains(.,"{}") and contains(.,"{}") and contains(.,"{}")]'
      .format(genericName,spec,approvalNumber,factory)
      )):
      return True
    return False
if __name__== "__main__":
   dy = DyShelves()
  #  dy.downloadImgByUrl('https://p3-aio.ecombdimg.com/ecom-shop-material/xZzwDaXz_m_0bf170d7fbedb6ea7327a13aa31b900c_sx_98232_www800-800~tplv-qzsgku4lz6-fxg-image:0:q75.png')
   dy.start()
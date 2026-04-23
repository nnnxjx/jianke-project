
import time
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
import random
from utils import utils
from service import Service
import re
from selenium.webdriver.common.action_chains import ActionChains
class TmallLowprice:
  def __init__(self):
    self.util = utils()
    self.service = Service()
    self.util.detection()
    self.browser = self.util.browser
    self.platform = 1  # taobao

  def searchData(self, data):
    productCode= data['productCode']
    productName = data['productName']
    priceData = {
        "productCode": productCode,
        "productName": productName,
        "platform": self.platform,
        "shopDatas": [],
    }
    keyword = '{}{}{}'.format( data['brand'], productName, data['packing'])
    self.util.find_element('//input[@id="q"]').clear()
    self.util.find_element('//input[@id="q"]').send_keys(keyword)
    self.util.find_element('//button[@id="button"]').click()
    time.sleep(random.randint(1,3))
    zData = self.readPrice(data)
    priceData['shopDatas'].extend(zData)
    time.sleep(random.randint(1,3))
    self.util.find_element('//li[@role="tab" and .="销量"]').click()
    time.sleep(random.randint(1,3))
    xData= self.readPrice(data)
    priceData['shopDatas'].extend(xData)
    time.sleep(random.randint(1,3))
    hover_element = self.util.find_element('//li[@role="tab" and .="价格"]')
    # 创建一个ActionChains对象  
    actions = ActionChains(self.browser)  
    # 使用move_to_element方法模拟鼠标悬停  
    actions.move_to_element(hover_element).perform()
    time.sleep(1)
    self.browser.find_element(By.XPATH, '//div[.="价格从低到高"]').click()
    time.sleep(random.randint(1,3))
    jData= self.readPrice(data)
    priceData['shopDatas'].extend(jData)
    self.service.priceReport(priceData)

  def readPrice(self, data):
    productCode= data['productCode']
    productName = data['productName']
    brand = data['brand']
    packing = data['packing']
    source = self.util.find_element('//ul[@role="tablist"]/li[@aria-selected="true"]').text
    shopSource = 0
    if source =='销量':
      shopSource = 1
    elif source == '价格':
      shopSource = 2
    eles = self.browser.find_elements(By.XPATH, '//div[contains(@class, "Content--contentInner")]/div[not(@class)]')
    shopData = []
    index = 0
    for ele in eles:
      title = ''
      try:
        title = ele.find_element(By.XPATH,'.//div[contains(@class,"Title--title")]').text
      except:
        continue
      if not (productName in title and brand in title and packing in title):
        continue
      else:
        index = index + 1
      if(index>5):
        break
      # sku = ele.get_attribute('data-sku')
      
      shopName = ele.find_element(By.XPATH,'.//a[contains(@class,"ShopInfo--shopName")]').text
      # iconsText = ele.find_element(By.XPATH,'.//div[contains(@class,"Price--priceWrapper")]').text
      sales = ele.find_element(By.XPATH,'.//span[contains(@class,"Price--realSales")]').text
      pattern = r'\d+\.?\d?|一|二|两|三|四|五|六|七|八|九|十'
      salesMatch = re.search(pattern, sales)
      salesMatchCount = int(salesMatch.group())
      if ('万' in sales):
        salesMatchCount = salesMatchCount * 10000
      isSelfOperated = 1 if 'shopName' in ["阿里健康大药房", "阿里互联网医院旗舰店"] else 0
      ele.find_element(By.XPATH, './/a[contains(@class,"Card--doubleCardWrapper")]').click()
      time.sleep(1)
      window_handles = self.browser.window_handles
      self.browser.switch_to.window(window_handles[1])
      WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[contains(@class,"BasicContent--itemInfo")]')))

      activity = ''
      time.sleep(random.randint(1,3))
      if (self.util.doesWebElementExist('//span[contains(@class,"PromotionNew--caption")]')):
        activity = self.browser.find_element(By.XPATH,'//span[contains(@class,"PromotionNew--caption")]').text
        
      #规则没有选中就选中，如果没有可选就跳出
      if not self.util.doesWebElementExist('//div[@class="skuItemWrapper"]/div[contains(@class,"current")]'):

        if self.util.doesWebElementExist('//div[@class="skuItemWrapper"]/div[not(contains(@class,"disabled"))]'):
          self.util.find_element('//div[@class="skuItemWrapper"]/div[not(contains(@class,"disabled"))]').click()
          time.sleep(0.5)
        else:
          index = index + 1
          continue
      # 数量取匹配到的最小的数值，默认为1
      number = 1
      attrText = self.util.find_element('//div[@class="skuItemWrapper"]/div[contains(@class,"current")]').text
      numberMatchs = re.findall(pattern, attrText)
      if len(numberMatchs) >0 :
        numberCounts = [self.util.getNumber(num) for num in numberMatchs]
        number = number if min(numberCounts) < 1 else min(numberCounts)
      price = self.util.find_element('//span[contains(@class,"Price--priceText")]').text
      shopData.append({
          "shopName": shopName,
          "isSelfOperated": isSelfOperated,
          "number": number,
          "price": float(price),
          "sales": salesMatchCount,
          "evaluateCount": 0,
          "activity": activity,
          "detailpage": self.browser.current_url,
          "shopSource": shopSource,
          "sku": '',
      })
      self.browser.close()
      self.browser.switch_to.window(window_handles[0])
      time.sleep(0.5)
    return shopData

  def start(self):
    self.browser.get('https://s.taobao.com/search')
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="site-nav-user"]')))
    while True:
      waitforcheckdata = self.service.getWaitCheckData(self.platform)
      if len(waitforcheckdata) ==0:
        print('当前检测完成，请等待下一次检测，检测时间为早上9：00和晚上21：00')
        time.sleep(30*60)
      for data in waitforcheckdata:
        self.searchData(data)
if __name__ == '__main__':
  tmall = TmallLowprice() 
  tmall.start()
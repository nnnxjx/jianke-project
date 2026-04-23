
import time
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
import random
from utils import utils
from service import Service
import re
class JDLowprice:
  def __init__(self):
    self.util = utils()
    self.service = Service()
    self.util.detection()
    self.browser = self.util.browser
    self.platform = 2  # jd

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
    self.util.find_element('//div[@id="search-2014"]//input[@id="key"]').clear()
    self.util.find_element('//div[@id="search-2014"]//input[@id="key"]').send_keys(keyword)
    self.util.find_element('//div[@id="search-2014"]//button').click()
    time.sleep(random.randint(1,3))
    zData = self.readPrice(data)
    url = self.browser.current_url
    priceData['shopDatas'].extend(zData)
    time.sleep(random.randint(1,3))
    xurl = '{}&psort=3'.format(url)
    self.browser.get(xurl)
    # self.util.find_element('//div[@class="f-sort"]/a[.="销量"]').click()
    time.sleep(random.randint(3,5))
    xData = self.readPrice(data)
    priceData['shopDatas'].extend(xData)
    time.sleep(random.randint(1,3))
    purl = '{}&psort=2'.format(url)
    self.browser.get(purl)
    # self.util.find_element('//div[@class="f-sort"]/a[.="价格"]').click()
    time.sleep(random.randint(3,5))
    JData = self.readPrice(data)
    priceData['shopDatas'].extend(JData)
    self.service.priceReport(priceData)
    

  def readPrice(self, data):
    productCode= data['productCode']
    productName = data['productName']
    brand = data['brand']
    packing = data['packing']
    source = self.util.find_element('//div[@class="f-sort"]/a[@class="curr"]').text
    shopSource = 0
    if source =='销量':
      shopSource = 1
    elif source == '价格':
      shopSource = 2
    eles = self.browser.find_elements(By.XPATH, '//div[@id="J_goodsList"]//ul/li')
    shopData = []
    index = 0
    for ele in eles:
      title = ele.find_element(By.XPATH,'.//div[contains(@class,"p-name")]').text
      if not (productName in title and brand in title and packing in title):
        continue
      else:
        index = index + 1
      if(index>8):
        break
      sku = ele.get_attribute('data-sku')
      price = ele.find_element(By.XPATH,'.//div[@class="p-price"]//i').text
      shopName = ele.find_element(By.XPATH,'.//div[@class="p-shop"]').text
      iconsText = ele.find_element(By.XPATH,'.//div[@class="p-icons"]').text
      evaluates = ele.find_element(By.XPATH,'.//div[@class="p-commit"]').text
      pattern = r'\d+\.?\d?|一|二|两|三|四|五|六|七|八|九|十'
      evaluateMatch = re.search(pattern, evaluates)
      evaluateCount = int(evaluateMatch.group())
      if ('万' in evaluates):
        evaluateCount = evaluateCount * 10000
      isSelfOperated = 1 if '自营' in iconsText else 0
      ele.find_element(By.XPATH, './/div[@class="p-img"]/a').click()
      time.sleep(1)
      window_handles = self.browser.window_handles
      self.browser.switch_to.window(window_handles[1])
      WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="choose-attrs"]')))

      activity = ''
      time.sleep(random.randint(1,3))
      if (self.util.doesWebElementExist('//div[@id="summary-promotion"]//div[@class="p-promotions" and not @style="display: none;"]')):
        activity = self.browser.find_element(By.XPATH,'//div[@id="summary-promotion"]//div[@class="p-promotions"]').text
      number = 1
      if self.util.doesWebElementExist('//div[@id="choose-attrs"]//div[contains(@class,"selected")]'):
        attrText = self.util.find_element('//div[@id="choose-attrs"]//div[contains(@class,"selected")]').text
        numberMatchs = re.findall(pattern, attrText)
        if len(numberMatchs) >0 :
          numberCounts = [self.util.getNumber(num) for num in numberMatchs]
          number = number if min(numberCounts) < 1 else min(numberCounts)
      shopData.append({
          "shopName": shopName,
          "isSelfOperated": isSelfOperated,
          "number": number,
          "price": 0 if price == '' else float(price),
          "sales": 0,
          "evaluateCount": evaluateCount,
          "activity": activity,
          "detailpage": self.browser.current_url,
          "shopSource": shopSource,
          "sku": sku
      })
      self.browser.close()
      self.browser.switch_to.window(window_handles[0])
      time.sleep(0.5)
    return shopData

  def start(self):
    self.browser.get('https://search.jd.com/Search?keyword=健客大药房旗舰店&enc=utf-8')
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//a[@class="nickname"]')))
    while True:
      waitforcheckdata = self.service.getWaitCheckData(self.platform)
      if len(waitforcheckdata) ==0:
        print('当前检测完成，请等待下一次检测，检测时间为早上9：00和晚上21：00')
        time.sleep(30*60)
      for data in waitforcheckdata:
        self.searchData(data)
if __name__ == '__main__':
  jd = JDLowprice() 
  jd.start()
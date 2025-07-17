
import time
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
import random
from utils import utils
from service import Service
import re
class BaiduLowprice:
  def __init__(self):
    self.util = utils()
    self.service = Service()
    self.util.detection()
    self.browser = self.util.browser
    self.platform = 4  # baidu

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
    self.util.find_element('//input[@class="weui-input"]').clear()
    self.util.find_element('//input[@class="weui-input"]').send_keys(keyword)
    self.util.find_element('//taro-view-core[contains(@class,"index-module__btn")]').click()
    time.sleep(random.randint(1,3))
    zData = self.readPrice(data)
    priceData['shopDatas'].extend(zData)
    time.sleep(random.randint(1,3))
    self.util.find_element('//taro-view-core[contains(@class,"u-filter-item-text") and .="销量"]').click()
    time.sleep(random.randint(1,3))
    xData= self.readPrice(data)
    priceData['shopDatas'].extend(xData)
    time.sleep(random.randint(1,3))
    self.util.find_element('//taro-view-core[contains(@class,"u-filter-item-text") and .="价格"]').click()
    time.sleep(random.randint(1,3))
    jData= self.readPrice(data)
    priceData['shopDatas'].extend(jData)
    self.service.priceReport(priceData)

  def readPrice(self, data):
    productCode= data['productCode']
    productName = data['productName']
    brand = data['brand']
    packing = data['packing']
    source = self.util.find_element('//taro-view-core[contains(@class,"u-filter-item-text") and contains(@class,"u-filter-item-text-selected")]').text
    shopSource = 0
    if source =='销量':
      shopSource = 1
    elif source == '价格':
      shopSource = 2
    eles = self.browser.find_elements(By.XPATH, '//taro-view-core[contains(@class,"index-module__list")]/taro-view-core/taro-view-core/taro-view-core[contains(@class,"index-module__drug_item")]')
    shopData = []
    index = 0
    for ele in eles:
      self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", ele)
      title = ele.find_element(By.XPATH,'.//taro-view-core[contains(@class,"index-global_titleArea_title")]').text
      if not (productName in title and brand in title and packing in title):
        continue
      else:
        index = index + 1
      if(index>5):
        break
      # sku = ele.get_attribute('data-sku')
      
      shopName = ele.find_element(By.XPATH,'.//taro-text-core[contains(@class,"index-global_wrapper_store_title")]').text
      # iconsText = ele.find_element(By.XPATH,'.//div[contains(@class,"Price--priceWrapper")]').text
      salesMatchCount = 0
      try:
        sales = ele.find_element(By.XPATH,'.//taro-view-core[contains(@class,"index-global_wrapper_right_priceInfo_sales")]').text
        pattern = r'\d+\.?\d?|一|二|两|三|四|五|六|七|八|九|十'
        salesMatch = re.search(pattern, sales)
        salesMatchCount = int(salesMatch.group())
        if ('万' in sales):
          salesMatchCount = salesMatchCount * 10000
      except Exception as e:
        print('销量为0')
      isSelfOperated = 1 if 'shopName' =='非常大药房旗舰店' else 0
      # ele.find_element(By.XPATH, './/a[contains(@class,"Card--doubleCardWrapper")]').click()
      # time.sleep(1)
      # window_handles = self.browser.window_handles
      # self.browser.switch_to.window(window_handles[1])
      # WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[contains(@class,"BasicContent--itemInfo")]')))

      activity = ''
      # time.sleep(random.randint(1,3))
      # if (self.util.doesWebElementExist('//span[contains(@class,"PromotionNew--caption")]')):
      #   activity = self.browser.find_element(By.XPATH,'//span[contains(@class,"PromotionNew--caption")]').text
        
      #规则没有选中就选中，如果没有可选就跳出
      # if not self.util.doesWebElementExist('//div[@class="skuItemWrapper"]/div[contains(@class,"current")]'):

      #   if self.util.doesWebElementExist('//div[@class="skuItemWrapper"]/div[not(contains(@class,"disabled"))]'):
      #     self.util.find_element('//div[@class="skuItemWrapper"]/div[not(contains(@class,"disabled"))]').click()
      #     time.sleep(0.5)
      #   else:
      #     index = index + 1
      #     continue
      # 数量取匹配到的最小的数值，默认为1
      number = 1
      # attrText = self.util.find_element('//div[@class="skuItemWrapper"]/div[contains(@class,"current")]').text
      # numberMatchs = re.findall(pattern, attrText)
      # if len(numberMatchs) >0 :
      #   numberCounts = [self.util.getNumber(num) for num in numberMatchs]
      #   number = number if min(numberCounts) < 1 else min(numberCounts)
      price = ele.find_element(By.XPATH,'.//taro-text-core[contains(@class,"index-global_wrapper_integer")]').text
      shopData.append({
          "shopName": shopName,
          "isSelfOperated": isSelfOperated,
          "number": number,
          "price": float(price),
          "sales": salesMatchCount,
          "evaluateCount": 0,
          "activity": activity,
          "detailpage": '',
          "shopSource": shopSource,

          "sku": '',
      })
      # self.browser.close()
      # self.browser.switch_to.window(window_handles[0])
      # time.sleep(0.5)
    return shopData

  def start(self):
    self.browser.get('https://jiankang.baidu.com/health-main/pages/brand/search/index?search_channel=gy&search_mode=input&atn=search&search_section=all&lid=2044887330&referlid=2549665002&_=2y4698rtgbb')
    WebDriverWait(self.browser, 60).until(EC.visibility_of_element_located((By.XPATH, '//div[@id="app"]')))
    while True:
      waitforcheckdata = self.service.getWaitCheckData(self.platform)
      if len(waitforcheckdata) ==0:
        print('当前检测完成，请等待下一次检测，检测时间为早上9：00和晚上21：00')
        time.sleep(30*60)
      for data in waitforcheckdata:
        self.searchData(data)
if __name__ == '__main__':
  baidu = BaiduLowprice() 
  baidu.start()
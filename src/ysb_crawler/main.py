import sys
import os

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)
import time
import pandas as pd
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from common.utils import base
from common.utils.driver import Driver
from common.utils.driver import detection
from common.service import price_service
from common.utils.price import Price_Util
from common.utils.wangdun_slider import compute_gap, get_tracks
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.keys import Keys
import json

if getattr(sys, 'frozen', False):  # 如果是打包后的 exe
    base_path = sys._MEIPASS  # PyInstaller 的临时解压目录
    config_file_path = os.path.join(os.path.dirname(sys.executable), "config.json")
else:
    base_path = os.path.dirname(__file__)
    config_file_path = os.path.join(base_path, "config.json")
print(config_file_path)
# 读取配置文件函数
def read_config():
    try:
        with open(config_file_path, 'r', encoding='utf-8') as file:
            config = json.load(file)
            print("读取配置文件:", config)
            return config
    except Exception as e:
        print(f"读取配置文件失败: {e}")
        return None
#药师帮
class YSB_Crawler:
    # 初始化
    def __init__(self):
        self.browser = detection('ysbuser')

        # 创建一个ChromeOptions对象，用于配置Chrome浏览器的设置
        self.driver = Driver(self.browser)
        self.config = read_config()
        self.password = self.config.get('password')
        self.username = self.config.get('username')
        self.shardIndex = self.config.get('shardIndex')
        self.shardTotal = self.config.get('shardTotal')

        self.platform = '药师帮'
        self.stockTest = 10000

    def login(self):
        # self.browser.get('https://dian.ysbang.cn/#/home')
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//input[@name="userAccount"]')))
        self.driver.find_element('//input[@name="userAccount"]').send_keys(self.username)
        self.driver.find_element('//input[@id="password"]').send_keys(self.password)
        self.driver.find_element('//div[@id="loginForm"]/button').click()
        time.sleep(2)
        while True:
          self.slide('login')
          time.sleep(2)
          if not self.driver.doesWebElementExist('//div[@class="yidun_modal"]'):
            break
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//input[@id="searchKey"]')))

       
    
    def slide(self, type):
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="yidun_modal"]//img[@class="yidun_bg-img"]')))
        time.sleep(1)
        bigImageUrl = self.browser.find_element(By.XPATH,'//div[@class="yidun_modal"]//img[@class="yidun_bg-img"]').get_attribute('src')
        slideImageUrl = self.browser.find_element(By.XPATH,'//div[@class="yidun_modal"]//img[@class="yidun_jigsaw"]').get_attribute('src')
        x = compute_gap(bigImageUrl, slideImageUrl)
        slideWidth = self.browser.find_element(By.XPATH,'//div[@class="yidun_modal"]//img[@class="yidun_jigsaw"]').size['width']
        distance = 0
        if type=='login':
          distance = x/ (320/270)*1.03
        elif type=='detail':
          distance = x * 1.04
        tracks = get_tracks(distance)
        actions = ActionChains(self.browser)
        actions.move_to_element(self.browser.find_element(By.XPATH,'//div[@class="yidun_control"]//div[contains(@class,"yidun_slider--hover")]')).click_and_hold().perform()
        for track in tracks:
            actions.move_by_offset(track, 0).perform()
        actions.release().perform()
        time.sleep(0.5)

    def start(self):
        self.browser.get('https://dian.ysbang.cn/#/home')
        if  not self.driver.wait_for_element('//div[@class="main-layout"]', 10):
            self.login()
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//input[@id="searchKey"]')))
        products = price_service.getWaitTaskProducts(self.platform, self.shardIndex, self.shardTotal)

        for product in products:
            result = {
                'platform': self.platform, #平台名称
                'productCode':product['product_code'], #商品编码
                'taskid': product['id'], #任务id
                'productName': product['product_name'], #商品名称
                'brand': product['brand'], #品牌
                'packing': product['packing'], #规格
                'prices':[]
            }
            self.driver.closeMoreHandles()
            product['packing'] = product['packing'].replace('片', '').replace('丸', '')
            keywords =  product['brand'] + ' ' + product['product_name']
            if self.driver.doesWebElementExist('//input[@id="searchKey"]/following-sibling::i[@class="clear-icon" and not(@style="display: none;") ]'):
                self.browser.find_element(By.XPATH,'//input[@id="searchKey"]/following-sibling::i[@class="clear-icon" and not(@style="display: none;") ]').click()
                time.sleep(1)
            self.browser.execute_script('window.scrollBy(0,-10000);')
            self.driver.find_element('//input[@id="searchKey"]').send_keys(keywords)
            self.driver.find_element('//span[@class="search-btn"]').click()
            time.sleep(1)
            self.guide()
            self.list(result, product['brand'], product['product_name'], product['packing'])
            price_service.reportPriceData(result)
        # self.driver.find_element('//div[@class="condition"]//div[@class="item" and contains(.,"月销店数")]').click()
        # time.sleep(1)
        # self.list()
        # self.driver.find_element('//div[@class="condition"]//div[@class="item" and contains(.,"销量")]').click()
        # time.sleep(1)
        # self.list()

    def guide(self):
        if self.driver.doesWebElementExist('//div[contains(@class,"tip2")]//button'):
            self.driver.find_element('//div[contains(@class,"tip2")]//button').click()
            time.sleep(0.5)
        if self.driver.doesWebElementExist('//div[contains(@class,"tip3")]//button'):
            self.driver.find_element('//div[contains(@class,"tip3")]//button').click()

    def pageSlide(self):
        time.sleep(2)
        if self.driver.doesWebElementExist('//div[@class="yidun_modal"]'):
            while True:
                self.slide('detail')
                time.sleep(2)
                if not self.driver.doesWebElementExist('//div[@class="yidun_modal"]'):
                    break
            

    
    def list(self, result, brand, product_name, packing):
        WebDriverWait(self.browser, 120).until(EC.any_of(EC.visibility_of_element_located((By.XPATH, '//div[@class="drug-list"]')), EC.visibility_of_element_located((By.XPATH, '//div[@class="yidun_modal"]'))) )
        if self.driver.doesWebElementExist('//div[@class="yidun_modal"]'):
            self.pageSlide()
            self.browser.get(self.browser.current_url)
            WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="drug-list"]')))
        drug_eles = self.browser.find_elements(By.XPATH, '//div[@class="drug-list"]/div[contains(@class,"all-goods-wrapper")]')
        if drug_eles == None or len(drug_eles) == 0:
            return
        count = 0
        for drug_ele in drug_eles:
          if(count>=5):
              return
          title = drug_ele.find_element(By.XPATH,'.//div[contains(@class,"goods-name")]').text
          if Price_Util().durg_check(title, brand, product_name, packing):
              count = count +1
              self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", drug_ele)
              self.browser.execute_script("arguments[0].click();", drug_ele.find_element(By.XPATH, './/div[@class="goods-pic-wrapper"]'))
              time.sleep(1)
              data = self.detailpage()
              if data == None:
                  continue
              result['prices'].append(data)
  
    def detailpage(self):
      window_handles = self.browser.window_handles
      while len(window_handles)<2:
          time.sleep(1)
          window_handles = self.browser.window_handles
      self.browser.switch_to.window(window_handles[-1])
      data = {
          'purchasePrice': 0, #采购价
          'approvalNumber': '', #批准文号
          'packing': '', #规格
          'manufacturer':'', #生产厂家
          'massDate': '',  #有效期至
          'manufacturingDate': '', #生产日期
          'isStockLimit': True, #是否有库存上限
          'stock': 0, #库存
          'supplier': '', #供应商
          'url': '', #url
          'title': '' #标题
      }
      time.sleep(1)
      WebDriverWait(self.browser, 120).until(EC.any_of(EC.visibility_of_element_located((By.XPATH, '//div[@class="sale-info-wrap"]')), EC.visibility_of_element_located((By.XPATH, '//div[@class="yidun_modal"]'))) )
      if self.driver.doesWebElementExist('//div[@class="yidun_modal"]'):
        self.pageSlide()
        self.browser.get(self.browser.current_url)
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="sale-info-wrap"]')))
    
      if not self.driver.doesWebElementExist('//span[contains(@class, "current-price")]'):
          time.sleep(0.5)
          self.browser.close()
          self.browser.switch_to.window(window_handles[0])
          return None

      data['purchasePrice'] = self.driver.find_element('//span[contains(@class, "current-price")]').text if self.driver.doesWebElementExist('//span[contains(@class, "current-price")]') else 0
      data['approvalNumber'] = self.driver.find_element('//div[@class="drug-info"]//div[contains(.,"批准文号")]/span[2]').text if self.driver.doesWebElementExist('//div[@class="drug-info"]//div[contains(.,"批准文号")]/span[2]') else ''
      data['packing'] = self.driver.find_element('//div[@class="drug-info"]//div[contains(.,"规格包装")]/span[2]').text if self.driver.doesWebElementExist('//div[@class="drug-info"]//div[contains(.,"规格包装")]/span[2]') else ''
      data['manufacturer'] = self.driver.find_element('//div[@class="drug-info"]//div[contains(.,"生产厂家")]/span[2]').text if self.driver.doesWebElementExist('//div[@class="drug-info"]//div[contains(.,"生产厂家")]/span[2]') else ''
      data['massDate'] = self.driver.find_element('//div[@class="drug-info"]//div[contains(.,"有效期至")]/span[2]').text if self.driver.doesWebElementExist('//div[@class="drug-info"]//div[contains(.,"有效期至")]/span[2]') else ''
      data['manufacturingDate'] = self.driver.find_element('//div[@class="drug-info"]//div[contains(.,"生产日期")]/span[2]').text if self.driver.doesWebElementExist('//div[@class="drug-info"]//div[contains(.,"生产日期")]/span[2]') else ''
      data['supplier'] = self.driver.find_element('//div[@class="store-full-name"]').text if self.driver.doesWebElementExist('//div[@class="store-full-name"]') else ''
      data['url'] = self.browser.current_url
      data['title'] = self.driver.find_element('//div[contains(@class,"drug-name")]').text if self.driver.doesWebElementExist('//div[contains(@class,"drug-name")]') else ''

      self.driver.find_element('//input[@class="count"]').send_keys(str(self.stockTest))
      self.driver.find_element('//div[@class="add-wrap"]').click()
      data['stock'] = int(self.browser.execute_script('return document.getElementsByClassName("count")[0].value'))
      if data['stock'] == self.stockTest:
          data['isStockLimit'] = False
          data['stock'] = 0
      time.sleep(0.5)
      self.browser.close()
      self.browser.switch_to.window(window_handles[0])
      return data


if __name__ == '__main__':
    ysb = YSB_Crawler()
    # ysb.start()
    try:
        ysb.start()
    except Exception as e:
        # time.sleep(600)
        print('程序异常退出，error:' + str(e))
    finally:
        ysb.browser.quit()

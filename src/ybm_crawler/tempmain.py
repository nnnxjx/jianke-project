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
from common.service import service
from common.utils.price import Price_Util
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

#药帮忙
class YBM_Crawler:
    # 初始化
    def __init__(self):
        self.browser = detection()
        # 创建一个ChromeOptions对象，用于配置Chrome浏览器的设置
        self.driver = Driver(self.browser)
        self.config = read_config()
        self.password = self.config.get('password')
        self.username = self.config.get('username')
        self.platform = '小药药'
        self.stockTest = 10000
        self.excel = os.path.join(os.getcwd(), 'data','ybm.xlsx')
        

    def login(self):
        self.browser.get('https://www.ybm100.com/login/login.htm')
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//input[@id="inputPhone"]')))
        self.driver.find_element('//input[@id="inputPhone"]').send_keys(self.username)
        self.driver.find_element('//input[@id="inputPassword"]').send_keys(self.password)
        self.browser.execute_script('document.evaluate(\'//label[@id="agreement"]/input[@name="agreement"]\',document).iterateNext().click()')
        # self.browser.find_element(by= By.XPATH, value='//label[@id="agreement"]/input[@name="agreement"]').click()
        self.driver.find_element('//div[@class="controls"]/button').click()

    def start(self):
        self.login()
        WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//input[@id="search"]')))
        self.guide()
        # products = price_service.getWaitTaskProducts(self.platform)
        products = base.readFiles(self.excel)
        if '结果' not in products.columns: # 检查是否存在 '结果' 列
            products['结果'] = '' # 如果不存在，创建一个新的 '结果' 列，并初始化为空值
        for index, product in products.iterrows():

            if pd.notna(product['结果']) and str(product['结果']) not in ('', 'nan'): # 检查是否已经爬取过
                continue # 跳过当前行，进入下一个循环迭代
            product = product.to_dict() # 转换为字典形式，方便后续操作
            productcode = product['productId']
            try:
                productData = service.getProduct(productcode)
            except:
                products.at[index, '结果'] = '无数据'
                products.at[index, '价格'] = ''
                products.to_excel(self.excel, index=False)
                continue
            product= productData['product']
            result = {
                'platform': self.platform, #平台名称
                'productCode':product['productCode'], #商品编码
                'brand': product['brandName'], #品牌名称
                'productName': product['commonTitle'], #商品名称
                'packing': product['packing'], #规格
                'prices':[]
            }
            self.driver.closeMoreHandles()
            self.guide()
            product['packing'] = product['packing'].replace('片', 's').replace('丸', 's')
            product['brandName'] = product['brandName'].replace('其他','')
            keywords =  product['commonTitle'] + ' ' + product['brandName']
            self.driver.find_element('//input[@id="search"]').clear()
            self.driver.find_element('//input[@id="search"]').send_keys(keywords)
            self.driver.find_element('//a[@id="search-btn"]').click()
            self.list(result, product['brandName'], product['commonTitle'], product['packing'])
            # price_service.reportPriceData(result)
            products.at[index, '结果'] = '有数据' if len(result.get('prices'))>0 else '无数据'
            products.at[index, '价格'] = json.dumps(result, ensure_ascii=False)
            products.to_excel(self.excel, index=False)
        # self.driver.find_element('//div[@class="tableTop-left"]//button[contains(.,"销量")]').click()
        # self.list()
        # self.driver.find_element('//div[@class="tableTop-left"]//button[contains(.,"价格")]').click()
        # self.list()

    def guide(self):
        time.sleep(1)
        try:
            if self.driver.doesWebElementExist('//div[@id="pushModal" and contains(@style,"display: block;")]'):
                self.driver.find_element('//div[@id="pushModal"]//div[@class="modal-content"]/img').click()
            if self.driver.doesWebElementExist('//div[@class="l-control" and not(@style="display: none;")]'):
                self.driver.find_element('//div[@class="iKnow"]').click()
        except:
            return

    
    def list(self, result, brand, product_name, packing):
        time.sleep(1)
        WebDriverWait(self.browser, 120).until(EC.any_of(EC.visibility_of_element_located((By.XPATH, '//ul[contains(@class,"templist")]')), EC.visibility_of_element_located((By.XPATH, '//div[@class="noGoods"]')) ))
        time.sleep(1)
        if self.driver.doesWebElementExist('//div[@class="douDiText"]') or self.driver.doesWebElementExist('//div[@class="no_goods"]'):
            return
        drug_eles = self.browser.find_elements(By.XPATH, '//li[@class="templist-item"]')
        if drug_eles == None or len(drug_eles) == 0:
            return
        count = 0
        for drug_ele in drug_eles:
          if(count>=5):
              return
          title = drug_ele.find_element(By.XPATH,'.//div[@class="commonName"]').text
          if Price_Util().durg_check(title,brand,product_name,packing):
              count = count +1
              self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", drug_ele)
            #   drug_ele.find_element(By.XPATH, './/div[@class="images"]/a').click()
              self.browser.execute_script("arguments[0].click();", drug_ele.find_element(By.XPATH, './/div[@class="images"]/a'))
              time.sleep(1)
              data = self.detailpage()
              result['prices'].append(data)
        return
  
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
      WebDriverWait(self.browser, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="tongyong-info"]')))
      data['purchasePrice'] = self.browser.find_element(By.XPATH, '//span[@class="price"]').text if self.driver.doesWebElementExist('//span[@class="price"]') else 0
      data['approvalNumber'] = self.browser.find_element(By.XPATH, '//div[@class="tongyong-info"]//span[contains(.,"批准文号")]/following-sibling::*').text if self.driver.doesWebElementExist('//div[@class="tongyong-info"]//span[contains(.,"批准文号")]/following-sibling::*') else ''
      data['packing'] = self.browser.find_element(By.XPATH, '//div[@class="tongyong-info"]//span[contains(.,"规　　格")]/following-sibling::*').text if self.driver.doesWebElementExist('//div[@class="tongyong-info"]//span[contains(.,"规　　格")]/following-sibling::*') else ''
      data['manufacturer'] = self.browser.find_element(By.XPATH, '//div[@class="tongyong-info"]//span[contains(.,"生产厂家")]/following-sibling::*').text if self.driver.doesWebElementExist('//div[@class="tongyong-info"]//span[contains(.,"生产厂家")]/following-sibling::*') else ''
      data['massDate'] = self.browser.find_element(By.XPATH, '//div[@class="tongyong-info"]//span[contains(.,"效　　期")]/following-sibling::*').text if self.driver.doesWebElementExist('//div[@class="tongyong-info"]//span[contains(.,"效　　期")]/following-sibling::*') else ''
      data['manufacturingDate'] = self.browser.find_element(By.XPATH, '//div[@class="tongyong-info"]//span[contains(.,"生产日期")]/following-sibling::*').text if self.driver.doesWebElementExist('//div[@class="tongyong-info"]//span[contains(.,"生产日期")]/following-sibling::*') else ''
      data['supplier'] = self.browser.find_element(By.XPATH, '//div[@class="qy-title"]').text if self.driver.doesWebElementExist('//div[@class="qy-title"]') else '自营'
      data['url'] = self.browser.current_url
      data['title'] = self.browser.find_element(By.XPATH, '//div[@class="title"]').text if self.driver.doesWebElementExist('//div[@class="title"]') else ''
      if self.driver.doesWebElementExist('//div[@class="goumaibox"]//span[contains(.,"限购")]'):
            stockLimitStr = self.driver.find_element('//div[@class="goumaibox"]//span[contains(.,"限购")]').text
            data['stock'] = base.getFloatFromStr(stockLimitStr)
            data['isStockLimit'] = True
      else:
          data['stock'] = 0
          data['isStockLimit'] = False
      self.browser.close()
      self.browser.switch_to.window(window_handles[0])
      return data

if __name__ == '__main__':
    ybm = YBM_Crawler()
    try:
        ybm.start()
    except Exception as e:
        time.sleep(600)
        print(f"发生错误: {e}")
    finally:
        ybm.browser.quit()

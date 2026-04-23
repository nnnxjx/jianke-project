import time
from selenium import webdriver
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By


def init(driver: WebDriver):
  driver.get('http://sjcm.jianke-inc.com/BIReport')
  time.sleep(3)
  login(driver)
  time.sleep(3)
  driver.get('http://sjcm.jianke-inc.com/BIReport')
  time.sleep(2)
  driver.find_element(By.XPATH, '//span[@title="平台运营部"]').click()
  time.sleep(1)
  ##商品信息及数据
  try:
    driver.find_element(By.XPATH, '//span[@title="商品信息及数据"]').click()
    time.sleep(1)
    driver.find_element(By.XPATH, '//span[@title="商品属性"]').click()
    time.sleep(1)
    driver.find_element(By.XPATH, '//span[@title="商品价格报表"]').click()
    time.sleep(60)
  except Exception as e:
    print('商品价格报表，加载失败，失败原因：'+ e)

  try:
    driver.find_element(By.XPATH, '//span[@title="供应商相关数据"]').click()
    time.sleep(1)
    driver.find_element(By.XPATH, '//span[@title="商品报价渠道明细"]').click()
    time.sleep(60)
  except Exception as e:
    print('商品报价渠道明细'+ str(e))

##用户数据

  try:
    driver.find_element(By.XPATH, '//span[@title="用户数据"]').click()
    time.sleep(1)
    driver.find_element(By.XPATH, '//span[@title="搜索数据"]').click()
    time.sleep(1)
    driver.find_element(By.XPATH, '//span[@title="搜索入口流量分布"]').click()
    time.sleep(5)
    driver.execute_script('document.getElementsByTagName("iframe")[0].id = "sousuorukou"')
    time.sleep(1)
    driver.switch_to.frame('sousuorukou')
    WebDriverWait(driver, 120).until(EC.visibility_of_element_located((By.XPATH, '//span[@value="下单转化"]')))
    driver.find_element(By.XPATH, '//span[@value="下单转化"]').click()
    time.sleep(60)
    driver.switch_to.default_content()
    time.sleep(2)
  except Exception as e:
    print('搜索入口流量分布'+ str(e))
 ##价格投资
  try:
    driver.find_element(By.XPATH, '//span[@title="价格投资"]').click()
    time.sleep(1)
    driver.find_element(By.XPATH, '//li[contains(.,"平台运营部")]//li[contains(.,"价格投资")]//span[@title="其它"]').click()
    time.sleep(1)
    driver.find_element(By.XPATH, '//span[@title="价格投资明细-整体"]').click()
    time.sleep(5)
    driver.execute_script('document.getElementsByTagName("iframe")[0].id = "jiagetouzi"')
    time.sleep(1)
    driver.switch_to.frame('jiagetouzi')
    WebDriverWait(driver, 120).until(EC.visibility_of_element_located((By.XPATH, '//span[@value="价格投资明细-产品"]')))
    driver.find_element(By.XPATH, '//span[@value="价格投资明细-产品"]').click()
    time.sleep(60)
    driver.switch_to.default_content()
    time.sleep(2)
  except Exception as e:
    print('价格投资明细'+ str(e))

  try:
    driver.find_element(By.XPATH, '//span[@title="运营定价驳回明细"').click()
    time.sleep(60)
  except Exception as e:
    print('运营定价驳回明细'+ str(e))

##平台活动
  try:
    driver.find_element(By.XPATH, '//span[@title="平台活动"]').click()
    time.sleep(1)
    driver.find_element(By.XPATH, '//span[@title="优惠活动"]').click()
    time.sleep(1)
    driver.find_element(By.XPATH, '//span[@title="秒杀包邮"]').click()
    time.sleep(60)
  except Exception as e:
    print('秒杀包邮'+ str(e))
  try:
    driver.find_element(By.XPATH, '//span[@title="优惠券数据"]').click()
    time.sleep(1)
    driver.find_element(By.XPATH, '/li[.="优惠券数据优惠券数据"]//li[.="优惠券数据"]//span[@title="优惠券数据"]').click()
    time.sleep(60)
  except Exception as e:
    print('优惠券数据'+ str(e))

  try:
    driver.find_element(By.XPATH, '//span[@title="搜索活动"]').click()
    time.sleep(1)
    driver.find_element(By.XPATH, '//span[@title="设置广告语效果"]').click()
    time.sleep(5)
    driver.execute_script('document.getElementsByTagName("iframe")[0].id = "guanggao"')
    time.sleep(1)
    driver.switch_to.frame('guanggao')
    WebDriverWait(driver, 120).until(EC.visibility_of_element_located((By.XPATH, '//span[@value="运营定价（促销价）广告词配置明细"]')))
    driver.find_element(By.XPATH, '//span[@title="运营定价（促销价）广告词配置明细"]').click()
    time.sleep(60)
  except Exception as e:
    print('运营定价广告词配置明细，加载失败，失败原因：'+ str(e))

def login(driver: WebDriver):
  driver.find_element(By.ID,'userName').send_keys('fulinglin')
  driver.find_element(By.ID,'password').send_keys('fll2017400181fll')
  driver.find_element(By.XPATH,'//button[@type="submit"]').click()

if __name__ == '__main__':
  driver = webdriver.Chrome()
  driver.maximize_window()
  init(driver)
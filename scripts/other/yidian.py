from selenium import webdriver
from selenium.webdriver.remote.webdriver import WebDriver
import time
import pandas as pd
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from datetime import datetime
from selenium.webdriver.common.touch_actions import TouchActions
import os
def readFiles(excel):
  dfs = pd.read_excel(excel, dtype=str, header=0)
  return dfs
def writeFiles(excel, dfs):
    with pd.ExcelWriter(excel) as writer:
      dfs.to_excel(writer,index = False, header= True)
def automate(driver: WebDriver, dfs: pd.DataFrame):
  row = - 1
  for df in dfs.values:
    row= row + 1
    driver.get('https://m.baidu.com')
    driver.find_element_by_id('index-kw').send_keys(df[0])
    time.sleep(1)
    driver.find_element_by_id('index-bn').click()
    # el = driver.find_element_by_id("index-bn")
    # TouchActions(driver).tap(el).perform()
    print('开始检索关键字：'+ df[0])
    time.sleep(2)
    WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.ID, 'results')))
    results = driver.find_elements_by_class_name('result')
    isYiDian = False
    order = 0
    for result in results:
      if(result.get_attribute('srcid') == 'med_drugs_yd'):
        isYiDian = True
        order = result.get_attribute('order')
        break
    dfs.loc[row, '是否展示医典卡片'] ='是' if isYiDian else '否'
    dfs.loc[row, '医典卡片顺序'] = order
    dfs.loc[row, '抓取时间'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    width = driver.execute_script("return document.documentElement.scrollWidth")
    height = driver.execute_script("return document.documentElement.scrollHeight")
    #将浏览器的宽高设置成刚刚获取的宽高
    driver.set_window_size(width, height)
    writeFiles('data.xlsx', dfs)
    if not os.path.exists('./sceenshot'):
       os.makedirs('./sceenshot')
    driver.find_element_by_tag_name('body').screenshot('./sceenshot/'+ df[0]+ '.png')
    print('检索完成')
    time.sleep(2)
def main():
  options = webdriver.ChromeOptions()
  mobile_emulation = {"deviceName":"iPhone 12 Pro"}
  # options.add_argument('headless')
  options.add_argument('--ignore-certificate-errors')
  options.add_experimental_option('w3c', False)
  options.add_experimental_option('mobileEmulation',mobile_emulation)
  driver = webdriver.Chrome(options=options)
  dfs = readFiles('data.xlsx')
  automate(driver ,dfs)
  driver.close()


if __name__ == '__main__':
  main()
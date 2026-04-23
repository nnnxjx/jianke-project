import os
import pandas as pd
from selenium import webdriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
import time
from selenium.webdriver.common.keys import Keys
import re
def readFiles(excel):
  dfs = pd.read_excel(excel, dtype=str, header=0)
  return dfs

def writeFiles(excel, dfs: pd.DataFrame):
    with pd.ExcelWriter(excel) as writer:
      dfs.to_excel(writer,index = False, header= True)

def automate(driver: WebDriver, df):
   dir_name = './product/'+str(df[0])
   driver.get('https://xiaohemis.bytedance.com/#/commodity-manage/standard')
   WebDriverWait(driver, 120).until(EC.visibility_of_element_located((By.XPATH, '//div[@class="table-wrapper"]/div[1]/div[2]/button')))
   time.sleep(3)
   driver.find_element_by_xpath('//div[@class="table-wrapper"]/div[1]/div[2]/button').click()
   time.sleep(2)
                              #   /html/body/div[4]/div/div[2]/div/div[2]/div/div/div[2]/div/span[2]/div/div/span[1]
   driver.find_element_by_xpath('//div[@role="document"]//input').click()
   time.sleep(1)
   print(df)
   driver.find_element_by_xpath('//div[text()="'+df[2]+'"]').click()
   time.sleep(1)
   driver.find_element_by_xpath('//div[text()="'+df[3]+'"]').click()
   time.sleep(1)
   driver.find_element_by_xpath('//div[text()="'+df[4]+'"]').click()
   time.sleep(1)
   driver.find_element_by_xpath('//div[text()="'+df[5]+'"]').click()
   time.sleep(2)
   #基础信息
   #标品名称不填
  #  driver.find_element_by_xpath('//*[@id="3400"]').send_keys(df[1])
   driver.find_element_by_xpath('//*[@id="3025"]').send_keys(df[7])
   driver.find_element_by_xpath('//*[@id="3401"]').send_keys(df[8])


   #说明信息
   driver.find_element_by_xpath('//*[@id="3405"]').send_keys(df[9])
   driver.find_element_by_xpath('//*[@id="3205"]').send_keys(df[10])
   driver.find_element_by_xpath('//*[@id="3196"]').send_keys(df[6])
   driver.find_element_by_xpath('//*[@id="3204"]').send_keys(df[11])
   time.sleep(1)
   driver.find_element_by_xpath('//*[@id="3214"]').click()
   if('OTC' in df[3]):
    driver.execute_script('arguments[0].click();',  driver.find_element_by_xpath('//div[@title="否"]'))
   else:
    driver.execute_script('arguments[0].click();',  driver.find_element_by_xpath('//div[@title="是"]'))
   #包装单位
   driver.find_element_by_xpath('//*[@id="3434"]').click()
   baozhuangEle = driver.find_element_by_xpath('//div[@title="'+df[12]+'"]')
   driver.execute_script('arguments[0].click();', baozhuangEle)
   driver.find_element_by_xpath('//*[@id="3034"]').send_keys(df[13])
   driver.find_element_by_xpath('//*[@id="3026"]').send_keys(df[14])

   driver.find_element_by_xpath('//*[@id="3032"]').click()
   driver.execute_script('arguments[0].click();', driver.find_element_by_xpath('//div[@title="'+df[15]+'"]'))

   driver.find_element_by_xpath('//*[@id="3435"]').click()
   driver.execute_script('arguments[0].click();', driver.find_element_by_xpath('//div[@title="'+df[16]+'"]'))
  #  driver.find_element_by_xpath('//div[@title="'+df[16]+'"]').click()

   #使用方法
   shiyongSelect = driver.find_element_by_xpath('//*[@id="3436"]/parent::*/parent::*/parent::*/parent::*/parent::*/parent::*')
   webdriver.ActionChains(driver).key_down(Keys.TAB).key_down(Keys.ENTER).perform()
   time.sleep(1)
  #  shiyongSelect.send_keys(Keys.TAB)
  #  driver.execute_script('arguments[0].focus();', shiyongSelect)
   shiyongOptEle = driver.find_element_by_xpath('//div[@title="'+df[17]+'"]')
   driver.execute_script('arguments[0].click();', shiyongOptEle)
   #说明书修订日期
   driver.find_element_by_xpath('//*[@id="3213"]').send_keys(df[28])
   #成分
   driver.find_element_by_xpath('//*[@id="3199"]').send_keys(df[18])
   driver.find_element_by_xpath('//*[@id="3200"]').send_keys(df[19])
   #作用类别
   driver.find_element_by_xpath('//*[@id="3201"]').send_keys('-')
   time.sleep(1)
   #剂型
   driver.find_element_by_xpath('//*[@id="3215"]').click()
   if(driver.find_element_by_xpath('//*[@id="3215_list"]/div[1]').get_attribute('aria-label') == df[20]):
    webdriver.ActionChains(driver).key_down(Keys.ENTER).perform()
   else:
      while(driver.find_element_by_xpath('//*[@id="3215_list"]/div[2]').get_attribute('aria-label') != '其他'):
        webdriver.ActionChains(driver).key_down(Keys.DOWN).perform()
        # print(driver.find_element_by_xpath('//*[@id="3215_list"]/div[2]').get_attribute('aria-label'))
        if(driver.find_element_by_xpath('//*[@id="3215_list"]/div[2]').get_attribute('aria-label') == df[20]):
           webdriver.ActionChains(driver).key_down(Keys.ENTER).perform()
           break
      else:
        webdriver.ActionChains(driver).key_down(Keys.ENTER).perform()
  #  jixingEle = driver.find_element_by_xpath('//div[@title="'+df[20]+'"]')
  #  driver.execute_script('arguments[0].click();', jixingEle)
   driver.find_element_by_xpath('//*[@id="3244"]').send_keys(df[21])
   driver.find_element_by_xpath('//*[@id="3206"]').send_keys(df[22])
   driver.find_element_by_xpath('//*[@id="3207"]').send_keys(df[23])
   driver.find_element_by_xpath('//*[@id="3208"]').send_keys(df[24])
   driver.find_element_by_xpath('//*[@id="3209"]').send_keys(df[25])
   driver.find_element_by_xpath('//*[@id="3210"]').send_keys(df[26])
   driver.find_element_by_xpath('//*[@id="3030"]').send_keys(df[27])
   time.sleep(1)

   #说明书 3451
   files = os.listdir(os.path.join(os.getcwd(),dir_name))

   backFiles=''
   slideFiles=''
   tiaomaFiles=''
   instructionFiles=''
   for file in files:
    if re.match('3.*\.jpg', file):
      backFiles = backFiles + os.path.join(os.getcwd(),dir_name, file) + '\n'
    elif re.match('4.*\.jpg', file):
      slideFiles = slideFiles + os.path.join(os.getcwd(),dir_name, file) + '\n'
    elif re.match('5.*\.jpg', file):
      tiaomaFiles = tiaomaFiles + os.path.join(os.getcwd(),dir_name, file) + '\n'
    elif re.match('6.*\.jpg', file):
      instructionFiles = instructionFiles + os.path.join(os.getcwd(),dir_name, file) + '\n'
   backFiles =backFiles.strip('\n')
   slideFiles =slideFiles.strip('\n')
   tiaomaFiles =tiaomaFiles.strip('\n')
   instructionFiles =instructionFiles.strip('\n')
   #正面图
   driver.find_element_by_xpath('//label[@title="正面图"]/parent::*/parent::*//input').send_keys(os.path.join(os.getcwd(),dir_name, '2.jpg'))
   time.sleep(5)
   #侧面图
   if backFiles:
     driver.find_element_by_xpath('//label[@title="侧面图"]/parent::*/parent::*//input').send_keys(backFiles)
   time.sleep(5)
   #背面图
   if slideFiles:
     driver.find_element_by_xpath('//label[@title="背面图"]/parent::*/parent::*//input').send_keys(slideFiles)
   time.sleep(5)
   #条形码图
   if tiaomaFiles:
     driver.find_element_by_xpath('//label[@title="条形码"]/parent::*/parent::*//input').send_keys(tiaomaFiles)
   time.sleep(5)
   #说明书
   if instructionFiles:
     driver.find_element_by_xpath('//label[@for="3451"]/parent::*/parent::*//input').send_keys(instructionFiles)
   time.sleep(5)
  #保存
   driver.execute_script('arguments[0].click();',  driver.find_element_by_xpath('//div[contains(@class,"operate-footer")]/button[2]'))
   time.sleep(3)
   content = driver.find_element_by_xpath('//div[@class="ant-message"]').get_attribute('textContent')
   if content == '标品条码重复':
    print('产品'+ str(df[0])+'标品条码重复')
    raise Exception('标品条码重复')

   driver.execute_script('arguments[0].click();',  driver.find_element_by_xpath('//div[contains(@class,"operate-footer")]/button[3]'))

   time.sleep(2)
#main
if __name__ == '__main__':
  driver = webdriver.Chrome()
  driver.maximize_window()
  dfs = readFiles('data.xlsx')
  row=0
  for df in dfs.values:
    try:
      if(dfs.at[row, '上传记录'] =='成功'):
        row = row + 1
        continue
      automate(driver, df)
      print('产品'+ str(df[0])+'上传成功')
      dfs.loc[row, '上传记录'] = '成功'
    except Exception as e:
      print(e)
      print('产品'+ str(df[0])+'上传失败')
      dfs.loc[row, '上传记录'] = '失败'
    writeFiles('data.xlsx', dfs)
    row = row + 1
  driver.close() 
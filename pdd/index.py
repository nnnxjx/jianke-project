# -*- coding: utf-8 -*-
from sndhdr import whathdr
import rpa as r
import time
import pandas as pd
import requests
import json
username = '技术测试专用'
password = 'jianke@123'
def readFiles(excel):
  dfs = pd.read_excel(excel, dtype=str, header=0 )
  return dfs

def writeFiles(excel, dfs: pd.DataFrame):
    with pd.ExcelWriter(excel) as writer:
      dfs.to_excel(writer,index = False, header= True)

def init():
  r.init(visual_automation = True)
  r.error(True)
  r.timeout(60)
  auto()

def login():
  r.click('//div[contains(@class,"last-item")]')
  r.type('usernameId', '[clear]'+ username)
  r.type('passwordId', '[clear]'+ password)
  r.click('//button[@data-testid = "beast-core-button"]')


def getImages(productId):
  data = requests.get('https://fe-acgi.jianke.com/v3/products/'+str(productId))
  content = data.content.decode('utf-8')
  jsonData = json.loads(content)
  images = jsonData['mainData']['images']
  return list(map(lambda image: image['smaImageUrl'], images))

def RxStream(df):
  id,title,pizhunNum,brand,drugName,tongyongming, datelimit,drugSpecs,useFn = df[0],df[1],df[7],  df[8], df[10],df[12],df[13], df[14],df[21]
  bianpin = brand + ' ' + tongyongming + ' ' +  drugSpecs + ' ' + pizhunNum
  r.click('//div[@class="standard-title"]/./following-sibling::div//input')
  r.wait(1)
  r.clipboard(bianpin)
  r.type('//div[@class="standard-title"]/./following-sibling::div//input',bianpin)
  r.click('//div[@data-testid="beast-core-portal-main"]//ul//li[1]')
  r.wait(1)
  r.click('//div[@class="bottom"]/button')
  r.wait(2)
  upload(id)
  r.wait(2)
  r.type('//label[contains(.,"商品标题")]/./following-sibling::div//input', '[clear]'+ title)


def OTCStream(df):
  id,title,pizhunNum,brand,drugName,datelimit,drugSpecs,useFn = df[0],df[1],df[7],  df[8], df[10], df[13], df[14],df[21]
  r.type('//div[@class="propertys-area"]//label[contains(.,"批准文号")]/../div//input', pizhunNum)
  r.wait(1)
  r.click('//div[@class="bottom"]/button')
  r.wait(2)
  upload(id)
  r.wait(2)
  r.type('//label[contains(.,"商品标题")]/./following-sibling::div//input', '[clear]'+ title)

  r.click('//label[contains(.,"品牌")]/./following-sibling::div//input')

  r.type('//label[contains(.,"品牌")]/./following-sibling::div//input', brand)
  r.wait(2)
  r.click('//ul[@role="listbox"]//li[@role="option"][1]')
  

  r.type('//input[@label="药品名称"]', drugName)
  r.type('//input[@label="有效期"]', datelimit)
  r.type('//input[@label="药品规格"]', drugSpecs)
  
  yongfaVal = r.read('//label[contains(.,"用法")]/./following-sibling::div//input')
  print(yongfaVal)
  if yongfaVal == '':
    r.click('//label[contains(.,"用法")]/./following-sibling::div//input')

    r.type('//label[contains(.,"用法")]/./following-sibling::div//input', useFn)
    r.wait(1)
    r.click('//ul[@role="listbox"]//li[@role="option"][1]')

def baojianStream(df):
  id,title,shipinType,pizhunNum,brand,drugName,datelimit,drugSpecs, madein,useFn = df[0],df[1],df[6] ,df[7],  df[8], df[10], df[13], df[14], df[15],df[21]
  r.click('//div[@class="propertys-area"]//label[contains(.,"营养食品类型")]/../div//input')
  r.type('//div[@class="propertys-area"]//label[contains(.,"营养食品类型")]/../div//input', shipinType)
  r.click('//ul[@role="listbox"]//li[@role="option"][1]')
  if r.exist('//div[@class="propertys-area"]//label[contains(.,"保健品批准文号")]'):
     r.type('//div[@class="propertys-area"]//label[contains(.,"保健品批准文号")]/../div//input', pizhunNum)
  r.wait(1)
  r.click('//div[@class="bottom"]/button')
  r.wait(2)
  upload(id)
  r.wait(2)
  r.type('//label[contains(.,"商品标题")]/./following-sibling::div//input', '[clear]'+ title)

  r.click('//label[contains(.,"品牌")]/./following-sibling::div//input')
  r.type('//label[contains(.,"品牌")]/./following-sibling::div//input', brand)
  r.wait(2)
  r.click('//ul[@role="listbox"]//li[@role="option"][1]')
  #todo 生产日期
  r.click('//input[@label="生产日期"]')
  r.click('//td[contains(@class,"RPR_today_td4ikf")]')

  r.type('//input[@label="保质期"]', datelimit)

  r.click('//label[contains(.,"产地")]/./following-sibling::div//input')
  r.type('//label[contains(.,"产地")]/./following-sibling::div//input', madein)
  r.click('//ul[@role="listbox"]//li[@role="option"][1]')

def yiliaoqixieStream(df):
  id,title,pizhunNum,brand = df[0], df[1] ,df[7],  df[8]
  if r.exist('//div[@class="propertys-area"]//label[contains(.,"注册证号")]'):
     r.type('//div[@class="propertys-area"]//label[contains(.,"注册证号")]/../div//input', pizhunNum)
  r.wait(1)
  r.click('//div[@class="bottom"]/button')
  r.wait(2)
  upload(id)

  r.type('//label[contains(.,"商品标题")]/./following-sibling::div//input', '[clear]'+ title)

  r.click('//label[contains(.,"品牌")]/./following-sibling::div//input')
  r.wait(1)
  r.type('//label[contains(.,"品牌")]/./following-sibling::div//input', brand)
  r.wait(1)
  r.click('//ul[@role="listbox"]//li[@role="option"][1]')

def auditGoodsStream(df):
  id,title,pizhunNum,brand = df[0], df[1] ,df[7],  df[8]
  r.click('//div[@class="bottom"]/button')
  r.wait(2)
  upload(id)
  r.type('//label[contains(.,"商品标题")]/./following-sibling::div//input', '[clear]'+ title)
  r.click('//label[contains(.,"品牌")]/./following-sibling::div//input')
  r.wait(1)
  r.type('//label[contains(.,"品牌")]/./following-sibling::div//input', brand)

  if r.exist('//input[@label="医疗器械注册证号"]'):
     r.type('//input[@label="医疗器械注册证号"]', pizhunNum)

def upload(id):
    #商品轮播图
    # return
    r.click('body')
    r.click('//div[@class="goods-basic-container"]//div[@class="uploadImgEnter"][1]')
    
    images = getImages(id)
    
    for image in images:
      
      while r.present('//div[@data-testid="beast-core-modal-inner"]//div[@data-testid="beast-core-modal-body"]//button[contains(@class, "BTN_disabled_1enip1v")]'):
       # print("i" + str(r.present('//div[@data-testid="beast-core-modal-inner"]//div[@data-testid="beast-core-modal-body"]//button[contains(@class, "BTN_disabled_1enip1v")]')))
        r.wait(5)
     # print("ii" + str(r.present('//div[@data-testid="beast-core-modal-inner"]//div[@data-testid="beast-core-modal-body"]//button[contains(@class, "BTN_disabled_1enip1v")]')))
      r.click('//div[@data-testid="beast-core-modal-inner"]//div[@data-testid="beast-core-modal-body"]//button[1]')
      r.wait(1)
      r.click('//div[@class="MmsUiMaterialModal___upload--select-file-area___1BnCF1-73-0"]/button')
      r.clipboard(image)
      r.keyboard('[ctrl]v')
      r.wait(1)
      r.keyboard('[enter]')
      r.wait(2)
    r.click('//div[@class="MDL_bottom_ojawun"]//button[1]')
    

def auto():
  dfs = readFiles('data.xlsx')
  row= -1
  for df in dfs.values:
    try:
      row = row + 1
      id, title, firstCatalog, secondCatalog , thirdCatalog, fourthCatalog = df[0],df[1],df[2] ,df[3], df[4], df[5]
      storage, pindanPrice, singlePrice, discount = df[24], df[25], df[26], df[27]
      r.url('https://mms.pinduoduo.com/goods/category')
      # if('login' in r.url()):
      #   login()
      r.wait(2)
      r.click('//div[@class="cate-container"]/div[1]//div[@class="all-items-container"]//li[contains(.,"'+firstCatalog+'")]')
      r.wait(2)
      if (str(secondCatalog) != 'nan'):
        r.click('//div[@class="cate-container"]/div[2]//div[@class="all-items-container"]//li[contains(.,"'+secondCatalog+'")]')
        r.wait(2)
      if (str(thirdCatalog) != 'nan'):
        r.click('//div[@class="cate-container"]/div[3]//div[@class="all-items-container"]//li[contains(.,"'+thirdCatalog+'")]')
        r.wait(2)
      if (str(fourthCatalog) != 'nan'):
        r.click('//div[@class="cate-container"]/div[4]//div[@class="all-items-container"]//li[contains(.,"'+fourthCatalog+'")]')
        r.wait(2)
      if 'OTC' in firstCatalog:
        OTCStream(df)
      elif '处方' in firstCatalog:
        RxStream(df)
      elif '保健食品' in firstCatalog:
        baojianStream(df)
      elif '器械保健' in firstCatalog:
        yiliaoqixieStream(df)
      elif '成人用品' in firstCatalog:
        auditGoodsStream(df)

      #price
      r.type('//table[@class="TB_tableWrapper_1700ano"]//td[1]//input', '[clear]'+ storage)
      r.type('//table[@class="TB_tableWrapper_1700ano"]//td[2]//input', '[clear]'+ pindanPrice)
      r.type('//table[@class="TB_tableWrapper_1700ano"]//td[3]//input', '[clear]'+ singlePrice)
      r.type('//table[@class="TB_tableWrapper_1700ano"]//td[4]//input', '[clear]'+ id)
      r.type('//table[@class="TB_tableWrapper_1700ano"]//td[5]//input', '[clear]'+ id)
      r.wait(1)
      r.type('//input[@label="满件折扣"]', '[clear]'+ discount)

      r.click('//div[@class="goods-footer"]/button')
      while 'success' not in r.url():
        r.wait(5)
    except Exception as e:
      print(e)
      r.wait(5)
      r.keyboard('[enter]')
if __name__ == '__main__':
  init()
  
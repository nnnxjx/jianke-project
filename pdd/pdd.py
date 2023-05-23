# -*- coding: utf-8 -*-
import re
import rpa as r
import pandas as pd
import requests
import json
import xlrd
username = '技术测试专用'
password = 'jianke@123'
gl_firstimageid = ''
def readFiles(excel):
  wb = xlrd.open_workbook(excel)
  dfs = pd.read_excel(wb, dtype=str, header=0)
  return dfs

def writeFiles(excel, dfs: pd.DataFrame):
    with pd.ExcelWriter(excel) as writer:
      dfs.to_excel(writer,index = False, header= True)

def init():
  r.init(visual_automation = True)
  r.error(True)
  r.timeout(20)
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
  # bianpin = brand + ' ' + tongyongming + ' ' +  drugSpecs + ' ' + pizhunNum
  biaopin = brand + ' ' + tongyongming
  r.click('//div[@class="standard-title"]/./following-sibling::div//input')
  r.wait(1)
  # r.clipboard(bianpin)
  #//div[@data-testid="beast-core-portal-main"]//ul//li[contains(.,"弥凝") and contains(.,"醋酸去氨加压素片") and contains(.,"0.1mg*30片") and contains(.,"国药准字J20150118")]
  r.type('//div[@class="standard-title"]/./following-sibling::div//input',biaopin)
  xpath = '//div[@data-testid="beast-core-portal-main"]//ul//li[contains(.,"'+ brand +'") and contains(.,"'+ tongyongming +'") and contains(.,"'+ drugSpecs +'") and contains(.,"'+ pizhunNum+'")]'
  if not r.exist(xpath):
    return False
  r.click(xpath)
  r.wait(1)
  r.click('//div[@class="bottom"]/button')
  r.wait(2)
  upload(id)
  r.wait(2)
  r.type('//label[contains(.,"商品标题")]/./following-sibling::div//input', '[clear]'+ title)
  return True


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
  r.wait(1)
  r.type('//label[contains(.,"品牌")]/./following-sibling::div//input', brand)
  r.wait(2)
  r.click('//ul[@role="listbox"]//li[@role="option"][1]')
  

  r.type('//input[@label="药品名称"]', drugName)
  r.type('//input[@label="有效期"]', datelimit)
  r.type('//input[@label="药品规格"]', drugSpecs)
  
  yongfaVal = r.read('//label[contains(.,"用法")]/./following-sibling::div//input')
  print(yongfaVal)
  if yongfaVal == '':
    # r.click('//label[contains(.,"用法")]/./following-sibling::div//input')
    # r.wait(1)
    # r.click('//ul[@role="listbox"]//li[@role="option" and .="'+ useFn +'"]')
    r.type('//label[contains(.,"用法")]/./following-sibling::div//input', useFn)
    r.wait(2)
    r.click('//label[contains(.,"用法")]/./following-sibling::div//input')
    r.wait(2)
    r.click('//ul[@role="listbox"]//li[@role="option" and .="'+ useFn +'"]')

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
  r.click('//td[contains(@class,"RPR_today")]')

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
    r.mouse('down')
    r.mouse('up')
    r.dom('window.onbeforeunload = function() {};')
    r.dom('window.scroll(0,300);')

    r.click('//div[@class="goods-basic-container"]//div[@class="uploadImgEnter"][1]')
    images = getImages(id)
    global gl_firstimageid
    firstimage = images[0].split('?')[0]
    gl_firstimageid = re.findall(r'[^/]+(?!.*\/)', firstimage)[0]
    for image in images:
      r.click('//button[.="本地上传"]')
      r.wait(2)
      print("本地上传")
      r.click('//button[.="选择图片"]')
      print("选择图片")
      r.clipboard(image)
      r.keyboard('[ctrl]v')
      r.wait(2)
      r.keyboard('[enter]')
      r.wait(1)
      r.exist('//div[@data-testid="beast-core-portal-main"]')
      while True:
        text =  r.read('//div[@data-testid="beast-core-portal-main"]')
        if "上传中" in text:
          continue
        if "上传失败" in text:
          r.click('//div[@data-testid="beast-core-portal-main"]//div[.="关闭"]')
          break
        break
      r.wait(2)
    r.click('//button[contains(.,"确认")]')


def auto():
  dfs = readFiles('data.xlsx')
  row= -1
  for df in dfs.values:
    try:
      row = row + 1
      if  "是否上传" in dfs.columns  and  dfs.at[row, "是否上传"] == "上传成功" :
        continue
      id, title, firstCatalog, secondCatalog , thirdCatalog, fourthCatalog =df[0],df[1],df[2] ,df[3], df[4], df[5]
      guige, storage, pindanPrice, singlePrice, discount =df[23], df[24], df[25], df[26], df[27]
      r.url('https://mms.pinduoduo.com/goods/category')

      r.exist('//div[@class="cate-container"]')
      r.click('//div[@class="cate-container"]/div[1]//div[contains(@class, "all-items-container")]//li[contains(.,"'+firstCatalog+'")]')
      r.wait(1)
      print(1)
      if (str(secondCatalog) != 'nan'):
        r.click('//div[@class="cate-container"]/div[2]//div[contains(@class, "all-items-container")]//li[contains(.,"'+secondCatalog+'")]')
        r.wait(1)
        print(2)
      if (str(thirdCatalog) != 'nan'):
        r.click('//div[@class="cate-container"]/div[3]//div[contains(@class, "all-items-container")]//li[contains(.,"'+thirdCatalog+'")]')
        r.wait(1)
        print(3)
      if (str(fourthCatalog) != 'nan'):
        r.click('//div[@class="cate-container"]/div[4]//div[contains(@class, "all-items-container")]//li[contains(.,"'+fourthCatalog+'")]')
        r.wait(1)
        print(4)
      if 'OTC' in firstCatalog:
        OTCStream(df)
      elif '处方' in firstCatalog:
        iscontinue = RxStream(df)
        if not iscontinue:
          continue
      elif '保健食品' in firstCatalog:
        baojianStream(df)
      elif '器械保健' in firstCatalog:
        yiliaoqixieStream(df)
      elif '成人用品' in firstCatalog:
        auditGoodsStream(df)

      #guige
      #document.evaluate('//input[@placeholder= "规格类型1"]',document).iterateNext().click()
      if '处方' in firstCatalog:
        num = "".join(list(filter(str.isdigit, guige)))
        r.type('//input[@placeholder= "自定义包装数量"]',num)
      else:
        r.click('//button[contains(.,"添加规格类型")]')
        r.wait(1)
        r.click('//input[@placeholder= "规格类型1"]')
        r.wait(1)
        r.click('//div[contains(@class,"dropdownMain")]//ul/li[1]')
        r.wait(1)
        r.type('//input[@placeholder= "请输入规格名称"]',guige)
      #price
      r.type('//td[contains(@class, "sku-input")][1]//input', '[clear]'+ storage)
      r.type('//td[contains(@class, "sku-input")][2]//input', '[clear]'+ pindanPrice)
      r.type('//td[contains(@class, "sku-input")][3]//input', '[clear]'+ singlePrice)
      r.type('//td[contains(@class, "sku-input")][4]//input', '[clear]'+ id)
      r.type('//div[@class="sn-content"]//input', '[clear]'+ id)
      r.type('//input[@label="满件折扣"]', '[clear]'+ discount)

      #yulantu
      r.wait(1)
      r.click('//td[contains(@class, "sku-preview-cell")]//span')
      r.exist('//div[@data-testid="beast-core-modal-inner"]')
      print(gl_firstimageid)
      r.wait(2)
      r.type('//input[@placeholder= "请输入图片名称"]', gl_firstimageid)
      r.wait(1)
      r.click('//div[contains(@class, "suffixWrapper") and .="查询"]/div')
      r.exist('//div[contains(@class, "MmsUiMaterialModal___cardBox")]')
      r.click('//div[contains(@data-testid, "beast-core-card")][1]')
      r.click('//button[contains(.,"确认")]')
      r.wait(1)

      r.click('//div[@class="goods-footer"]/button')
      submitWait = 0
      while 'success' not in r.url():
        submitWait  = submitWait + 1
        if(submitWait>20):
          break
        r.wait(1)
      dfs.loc[row, "是否上传"] = "上传成功"
      writeFiles("data.xlsx",dfs=dfs)
    except Exception as e:
      print(e)

if __name__ == '__main__':
  init()
  
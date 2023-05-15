# -*- coding: utf-8 -*-
import re
import rpa as r
import pandas as pd
import requests
import json
import xlrd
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


def getProduct(productId):
  data = requests.get('https://fe-acgi.jianke.com/v3/products/'+str(productId))
  content = data.content.decode('utf-8')
  jsonData = json.loads(content)
  return jsonData


def healthfoodStream(title,brand,specification,country,licence,shelflife, company):
  r.click('//div[contains(@class,"index_nextStepWrapper")]/button')
  r.present('goodsEditScrollContainer')
  r.wait(1)
  r.type('//div[@attr-field-id="商品标题"]//input', title)
  #品牌
  r.type('//div[@attr-field-id="category_properties_1687"]//input',brand)
  r.wait(1)
  r.click('//div[@class="rc-virtual-list"]//div[@title="'+brand+'"]')
  #规格
  r.type('//div[@attr-field-id="category_properties_4141"]//input',specification)
  r.wait(1)
  r.click('//div[@class="rc-virtual-list"]//div[@title="'+specification+'"]')
  # 产地
  r.type('//div[@attr-field-id="category_properties_1880"]//input',country)
  r.wait(1)
  r.click('//div[@class="rc-virtual-list"]//div[@title="'+country+'"]')
  #食品生产许可证
  r.type('//div[@attr-field-id="category_properties_4031"]//input',licence)
  #保质期
  r.type('//div[@attr-field-id="category_properties_2988"]//input',shelflife)
  # 月份选择
  r.click('//div[@attr-field-id="category_properties_2988"]//div[contains(@class,"ecom-g-select-single")]')
  r.click('//div[@class="rc-virtual-list"]//div[@title="月"]')
  r.type('//div[@attr-field-id="category_properties_2685"]//input', company) 

def drugStream(title,brand,company,drugcommonname, drugapplyname, specification):
  r.wait(2)
  #品牌
  r.type('//div[@attr-field-id="category_properties_1687"]//input',brand)
  r.wait(1)
  r.click('//div[@class="rc-virtual-list"]//div[@title="'+brand+'"]')
  r.type('//div[@attr-field-id="category_properties_2685"]//input', company)
  #是否处方药
  r.click('//div[@attr-field-id="category_properties_4620"]//input')
  r.click('//div[@class="rc-virtual-list"]//div[@title="否"]')
  #药品通用名
  r.type('//div[@attr-field-id="category_properties_4543"]//input', drugcommonname)
  #药品通用准文
  r.type('//div[@attr-field-id="category_properties_4545"]//input', drugapplyname)
  #规格
  r.type('//div[@attr-field-id="category_properties_93"]//input', specification)
  
  r.click('//div[contains(@class,"index_nextStepWrapper")]/button')
  r.present('goodsEditScrollContainer')
  r.wait(1)
  r.type('//div[@attr-field-id="商品标题"]//input', title)

def nutritiousStream(title, brand, suitfor, netcontent,country,licence, shelflife, company):
  r.click('//div[contains(@class,"index_nextStepWrapper")]/button')
  r.present('goodsEditScrollContainer')
  r.wait(1)
  r.type('//div[@attr-field-id="商品标题"]//input', title)
  #品牌
  r.type('//div[@attr-field-id="category_properties_1687"]//input',brand)
  r.wait(1)
  r.click('//div[@class="rc-virtual-list"]//div[@title="'+brand+'"]')
  #试用对象
  r.click('//div[@attr-field-id="category_properties_2199"]//input')
  suitforlist = suitfor.split(',')
  for s in suitforlist:
    r.click('//div[@class="ecom-g-select-tree-list-holder-inner"]//span[@title='+ str(s) +']')
  r.wait(1)
  #净含量
  r.type('//div[@attr-field-id="category_properties_1687"]//input',netcontent)
  # 产地
  r.type('//div[@attr-field-id="category_properties_1880"]//input',country)
  r.wait(1)
  r.click('//div[@class="rc-virtual-list"]//div[@title="'+country+'"]')
  #食品生产许可证
  r.type('//div[@attr-field-id="category_properties_4031"]//input',licence)
  #保质期
  r.type('//div[@attr-field-id="category_properties_2988"]//input',shelflife)
  # 月份选择
  r.click('//div[@attr-field-id="category_properties_2988"]//div[contains(@class,"ecom-g-select-single")]')
  r.click('//div[@class="rc-virtual-list"]//div[@title="月"]')
  r.type('//div[@attr-field-id="category_properties_2685"]//input', company) 

def uploadBatch(id):
  productdata = getProduct(id)
  images = productdata['mainData']['images']
  smaImageUrls = list(map(lambda image: image['smaImageUrl'], images))
  i = 0
  for smaimageUrl in smaImageUrls:
    i = i + 1
    r.hover('//div[@attr-field-id="主图"]//div[contains(@class, "upload_batch-image-upload")]/ul/div['+ str(i) +']')
    r.wait(1)
    #/parent::*
    r.click('//div[contains(@class,"upload_popover")]//div[contains(@class, "upload_text") and .="本地上传"]')
    r.clipboard(smaimageUrl)
    r.keyboard('[ctrl]v')
    r.wait(2)
    r.keyboard('[enter]')
    r.wait(3)
def uploadDetail(id):
  productdata = getProduct(id)
  topWapManual = list(productdata['mainData']['product']['topWapManual'])
  wapManual = list(productdata['mainData']['product']['wapManual'])
  topWapManual.extend(wapManual)
  for manual in topWapManual:
    r.exist('//div[@attr-field-id="商品详情"]//div[contains(@class,"upload_batch-image-upload") and .="上传图片"]')
    r.wait(2)
    r.hover('//div[@attr-field-id="商品详情"]//div[contains(@class,"upload_batch-image-upload") and .="上传图片"]')
    r.wait(1)
    r.click('//div[contains(@class,"upload_popover")]//div[contains(@class, "upload_text") and .="本地上传"]')
    r.clipboard(manual)
    r.keyboard('[ctrl]v')
    r.wait(1)
    r.keyboard('[enter]')
    r.wait(3)

def priceModule(price, id):
  r.type('(//div[@attr-field-id="价格与库存"]//input[@type="text"])[1]',price)
  r.type('(//div[@attr-field-id="价格与库存"]//input[@type="text"])[2]','0')
  r.type('(//div[@attr-field-id="价格与库存"]//input[@type="text"])[3]',id)
  r.click('//div[@attr-field-id="订单库存计数"]//input[@type="radio" and @value="2"]')
  r.click('//div[@attr-field-id="运费模板"]//div[@class="ecom-g-select-selector"]')
  r.wait(1)
  r.click('//div[@class="rc-virtual-list"]//div[@title="包邮"]')
  r.wait(2)
  r.click('//div[@attr-field-id="售后服务"]//div[@class="ecom-g-select-selector"]')
  r.wait(1)
  r.click('//div[@class="rc-virtual-list"]//div[@title="7天无理由退货"]')
def auto():
  dfs = readFiles('douyin.xlsx')
  row= -1
  for df in dfs.values:
    try:
      row = row + 1
      if  "是否上传" in dfs.columns  and  dfs.at[row, "是否上传"] == "上传成功" :
        continue
      id, title, firstCatalog, secondCatalog , thirdCatalog, fourthCatalog =df[0],df[1],df[2] ,df[3], df[4], df[5]
      brand, specification, country, shelflife, company, licence,price =df[6], df[7], df[8], df[9], df[10],df[11],df[12]
      drugcommonname, drugapplyname, suitfor, netcontent = df[13], df[14], df[15], df[16]
      r.url('https://fxg.jinritemai.com/ffa/g/create')
      r.exist('//div[@data-btm="c8842"]')
      searchText = fourthCatalog if str(fourthCatalog) != 'nan' else thirdCatalog
      # print(searchText)
      r.type('//input[contains(@class,"index_searchInput")]',searchText)
      # r.wait(0.5)
      # r.click('//span[@class="ser-icon"]')
      r.wait(1)
      r.present('//div[contains(@class,"index_resultItem")]')
      matchText = firstCatalog + secondCatalog + thirdCatalog
      if(str(fourthCatalog) != 'nan'):
        matchText = matchText + fourthCatalog
      # print(matchText)
      if not r.exist('//div[contains(@class,"index_resultItem") and .="'+ matchText +'"]'):
        dfs.loc[row, '备注'] = '分类错误'
        writeFiles('jd.xlsx', dfs)
        continue
      r.click('//div[contains(@class,"index_resultItem") and .="'+ matchText +'"]')
      r.wait(1)
      if('药品' in firstCatalog):
        drugStream(title,brand,company,drugcommonname, drugapplyname, specification)
      elif '保健食品' in firstCatalog:
        healthfoodStream(title,brand,specification,country,licence,shelflife,company)
      elif '传统滋补' in firstCatalog:
        nutritiousStream(title, brand, suitfor, netcontent,country,licence, shelflife, company)
      uploadBatch(id)
      uploadDetail(id)
      priceModule(price, id)
      r.click('//button[@data-btm="d17797"]')
      r.wait(2)
      dfs.loc[row, "是否上传"] = "上传成功"
      writeFiles("douyin.xlsx",dfs=dfs)
    except Exception as e:
      print(e)

if __name__ == '__main__':
  init()
  
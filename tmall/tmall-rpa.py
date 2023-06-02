import re
import rpa as r
import pandas as pd
import requests
import json
import xlrd

def readFiles(excel):
  wb = xlrd.open_workbook(excel, encoding_override='utf-8')
  dfs = pd.read_excel(wb, dtype=str, header=0)
  return dfs

def writeFiles(excel, dfs: pd.DataFrame):
    with pd.ExcelWriter(excel) as writer:
      dfs.to_excel(writer,index = False, header= True)

def init():
  r.init(visual_automation = True)
  r.timeout(20)
  r.error(True)
  auto()
  # r.close()


def getProduct(productId):
  data = requests.get('https://fe-acgi.jianke.com/v3/products/'+str(productId))
  content = data.content.decode('utf-8')
  jsonData = json.loads(content)
  return jsonData

def auto():
  dfs = readFiles('tmall.xlsx')
  row= -1
  for df in dfs.values:
    try:
      print("row="+ str(row))
      row = row + 1
      r.url('https://sell.publish.tmall.com/tmall/standard/category.htm')
      r.wait(1)
      r.exist('//input[@role="combobox"]')
      id, title,spec,price,catalog,isdrug = df[0],df[1], df[2], df[3],df[4],df[5]
      netWeight = df[6]
      r.type('//input[@role="combobox"]',title)
      r.click('//button[contains(@class,"sell-spu-search-btn")]')
      r.exist('//div[contains(@class, "next-overlay-wrapper")]')
      if not r.present('//div[contains(@class,"next-overlay-wrapper")]//div[@class="item-title-content"]/span[@class="item-title" and .="'+  title+'"]'):
        print('无此商品： ' + title )
        continue
      r.click('//div[contains(@class,"next-overlay-wrapper")]//div[@class="item-title-content"]/span[@class="item-title" and .="'+  title+'"]')
      r.click('//button[@name="spuPublishButton"]')
      r.wait(0.5)
      r.exist('//div[@id="product-card"]')
      r.wait(1)
      r.dom('window.scroll(0,300);')

      #商品属性
      #净含量
      if r.present('//div[@id="struct-itemProp"]//span[contains(@class,"sell-o-measurement-operand")]/input'):
        r.type('//div[@id="struct-itemProp"]//span[contains(@class,"sell-o-measurement-operand")]/input', netWeight)

      #销售信息
      r.type('//div[@id="struct-price"]//input', str(price))
      r.type('//td[@id="0-skuPrice"]//input', str(price))
      r.type('//td[@id="0-skuOuterId"]//input', str(id))
      r.type('//div[@id="struct-outerId"]//input', str(id))
      #物流信息
      r.click('//div[@id="struct-tmExtractWay"]//span[.="买家承担运费"]')
      r.wait(0.5)
      r.click('//div[@id="struct-tmExtractWay"]//span[.="使用运费模板"]')
      r.wait(0.5)
      r.click('//div[@id="struct-tmExtractWay"]//span[@class="next-select-trigger-search"]')
      r.click('//ul[@role="listbox"]//li[@title="快递"]')
      #商品描述
      r.type('//div[@id="struct-title"]//input', title)

      #图片
      productInfo = getProduct(id)
      images = productInfo['mainData']['images']
      smaImageList = list(map(lambda image: image['smaImageUrl'].replace('img750','img800'), images))
      r.click('//div[@id="struct-images"]//div[@class="sell-image"]')
      r.exist('//div[@class="media-img-plug"]')
      r.dom('document.querySelector("body > div.next-overlay-wrapper.v2.opened > div > div > div > iframe").id = "keyword"')
      r.frame("keyword")
      r.exist('//div[@id="container"]//div[@class="list"]//div[contains(.,"上传图片") and contains(@class, "btn")]')
      r.wait(1)
      for image in smaImageList:
        try:
          r.click('//div[@id="container"]//div[@class="list"]//div[contains(.,"上传图片") and contains(@class, "btn")]')
          r.click('//div[@class="uploader"]//button[@id="uploadBtn"]')
          r.clipboard(image)
          r.keyboard('[ctrl]v')
          r.wait(1)
          r.keyboard('[enter]')
          r.wait(5)
        except Exception as e:
          print(e)
      r.frame()
      r.click('//div[@class="struct-whiteBgImage"]//div[@class="sell-image"]')
      r.wait(1)
      r.exist('//div[@id="container"]//div[@class="list"]//div[contains(.,"上传图片") and contains(@class, "btn")]')
      firstimage = images[0].split('?')[0]
      firstimageid = re.findall(r'[^/]+(?!.*\/)', firstimage)[0]
      r.type('//div[@id="container"]//div[@class="search-bar"]//div[@class="key filter"]//input', firstimageid)
      r.keyboard('[enter]')
      r.wait(1)
      r.click('//div[@id="list-items"]//div[@id="items"]/div')
      
      #电脑端描述
      r.click('//div[@id="struct-tmDescription"]//div[@class="info-content"]//div[@id="ks-component4129"]')
      r.wait(1)
      topWapManual = list(productInfo['mainData']['product']['topWapManual'])
      wapManual = list(productInfo['mainData']['product']['wapManual'])
      wapManual.extend(topWapManual)
      for wapurl in wapManual:
        r.type('//div[@id="ks-content-ks-component4687"]//div[@class="ks-editor-img-tabs-body"]//input', wapurl)
        r.click('//div[@id="ks-stdmod-footer-ks-component4687"]//a[.="确定"]')
      
      #售后及其他
      r.click('//div[@id="struct-tmallSubStock"]//span[.="是"]/label')
      r.click('//div[@id="struct-shelfTime"]//span[.="放入仓库"]/label')
      r.wait(1)
      r.click('//div[@id="struct-buttons"]//button[@_id="button-submit"]')
      r.wait(10)
      # while(not 'Success' in r.url()):
      #   r.wait(1)
      #   print('wait')
    except Exception as e:
      print(e)
if __name__ == '__main__':
  init()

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
  r.close()

def login():
  r.click('//div[contains(@class,"last-item")]')
  r.type('usernameId', '[clear]'+ username)
  r.type('passwordId', '[clear]'+ password)
  r.click('//button[@data-testid = "beast-core-button"]')


def getProduct(productId):
  data = requests.get('https://fe-acgi.jianke.com/v3/products/'+str(productId))
  content = data.content.decode('utf-8')
  jsonData = json.loads(content)
  return jsonData

def auto():
  dfs = readFiles('jd-nondrug.xlsx')
  row= -1
  for df in dfs.values:
    try:
      print("row="+ str(row))
      row = row + 1
      firstCatalog, secondCatalog, thirdCatalog, fourthCatalog = df[2], df[3], df[4], df[5]
      id, title = df[0],df[6]
      approveNo,dosage, spec, productName = df[8], df[9], df[10],df[11]
      company,deadline = df[12], df[13]
      storageenv,tips = df[14],df[15]
      mainMaterials,functionalComponent = df[16], df[17]
      eatFunc = df[18]
      jdprice, marketprice = df[19], df[20]
      packageForm, specification = df[21], df[22]
      storage ,brand = df[23], df[24]
      origin, healthProducts = df[25], df[26]
      category,totalWeight = df[27], df[28]
      r.url('https://ware.shop.jd.com/rest/shop/ware/navigation')
      r.wait(1)
      islogin = False
      if 'login' in r.url():
        islogin = True
      r.exist('//div[@class="vc-category-select"]')
      if islogin:
        print('登录')
        r.url('https://ware.shop.jd.com/rest/shop/ware/navigation')
        r.exist('//div[@class="vc-category-select"]')
      r.wait(1)
      searchText = fourthCatalog if str(fourthCatalog) != 'nan' else thirdCatalog
      print(searchText)
      r.type('//input[contains(@class,"ser-input")]',searchText)
      r.wait(0.5)
      r.click('//span[@class="ser-icon"]')
      r.wait(1)
      r.present('//div[@class="lian-ser"]/ul')
      matchText = firstCatalog + '>' + secondCatalog + '>' + thirdCatalog
      if(str(fourthCatalog) != 'nan'):
        matchText = matchText + '>' + fourthCatalog
      print(matchText)
      if not r.exist('//div[@class="lian-ser"]/ul/li[.="'+ matchText +'"]'):
        dfs.loc[row, '备注'] = '分类错误'
        writeFiles('jd.xlsx', dfs)
        continue
      r.click('//div[@class="lian-ser"]/ul/li[.="'+ matchText +'"]')
      r.wait(1)
      r.exist('//*[@id="pubSubmit" and not (@disabled = "disabled")]')
      r.click('//*[@id="pubSubmit"]')
      r.exist('//div[@class="new-r"]')

      r.type('//input[@name="title"]','[clear]'+ title)
      r.dom('window.scroll(0,300);')
      #无理由退货
      if(r.present('//label[contains(.,"无理由退货")]/following-sibling::*//div[@class="pop-select-selection"]')):
          r.click('//label[contains(.,"无理由退货")]/following-sibling::*//div[@class="pop-select-selection"]')
          r.wait(1)
          r.click('//label[contains(.,"无理由退货")]/following-sibling::*//ul[@class="pop-select-dropdown-list"]/li[.="支持7天无理由退货（一次性包装破损不支持）"]')

      brandTxt = r.read('//label[contains(.,"品牌")]/following-sibling::*//div[@class="ware-radiolist"]//input')
      if brandTxt == '':
        r.click('//label[contains(.,"品牌")]/following-sibling::*//div[@class="ware-radiolist"]/div')
        r.exist('//div[@class="pop-modal-content"]') 
        r.wait(1)
        r.type('//div[@class="pop-modal-content"]//input[@class="radio-search__input"]', brand)
        r.click('//div[@class="pop-modal-content"]//div[@class="radio-search__button"]')
        r.wait(2)
        r.click('//div[@class="pop-modal-content"]//div[@class="pop-radio-group"]/label[1]')
        r.click('//div[@class="pop-modal-footer"]//button[contains(@class,"radio-search__operation") and contains(.,"确定")]')
        r.wait(1)
      r.wait(2)
      r.type('//label[contains(.,"货号")]/./following-sibling::div//input', id)
      r.type('//label[contains(.,"[包装]长")]/./following-sibling::div//input', '1')
      r.type('//label[contains(.,"[包装]宽")]/./following-sibling::div//input', '1')
      r.type('//label[contains(.,"[包装]高")]/./following-sibling::div//input', '1')
      r.type('//label[contains(.,"商品毛重")]/./following-sibling::div//input', '1')
      r.dom('window.scroll(0,300);')
      #国产、进口 todo
      if r.present ('//label[contains(.,"国产/进口")]'):
        r.click('//label[contains(.,"国产/进口")]/following-sibling::*//div[contains(@id,"attrList")]/div')
        r.wait(1)
        r.click('//label[contains(.,"国产/进口")]/following-sibling::*//div[contains(@id,"attrList")]//ul[@class="pop-select-dropdown-list"]/li[.="'+ origin +'"]')
      #是否保健食品
      if r.present('//label[contains(.,"是否保健食品")]'):
        r.click('//label[contains(.,"是否保健食品")]/following-sibling::*//div[contains(@id,"attrList")]/div')
        r.wait(1)
        r.click('//label[contains(.,"是否保健食品")]/following-sibling::*//div[contains(@id,"attrList")]//ul[@class="pop-select-dropdown-list"]/li[.="'+ healthProducts +'"]')
      # 类别 
      if r.present('//label[contains(.,"类别")]'):
        r.click('//label[contains(.,"类别")]/following-sibling::*//div[contains(@id,"attrList")]//input')
        r.wait(1)
        r.click('//label[contains(.,"类别")]/following-sibling::*//div[contains(@id,"attrList")]//ul[@class="pop-select-dropdown-list"]/li[.="'+ category +'"]')
      #剂型
      if r.present('//label[contains(.,"剂型")]'):
        r.click('//label[contains(.,"剂型")]/following-sibling::*//div[contains(@id,"attrList")]//input')
        r.wait(1)
        r.click('//label[contains(.,"剂型")]/following-sibling::*//div[contains(@id,"attrList")]//ul[@class="pop-select-dropdown-list"]/li[.="'+ dosage +'"]')
      #规格
      if r.present('//label[contains(.,"规格")]'):
         r.type('//label[contains(.,"规格")]/following-sibling::*//div[contains(@id,"attrList")]//input', spec)
      #产品名称
      if r.present('//label[contains(.,"产品名称")]'):
        r.type('//label[contains(.,"产品名称")]/following-sibling::*//div[contains(@id,"attrList")]//input', productName)
      #生产企业
      if r.present('//label[contains(.,"生产厂家")]'):
         r.type('//label[contains(.,"生产厂家")]/following-sibling::*//div[contains(@id,"attrList")]//input', company)
      # 有效期
      if r.present('//label[contains(.,"有效期")]'):
          r.type('//label[contains(.,"有效期")]/following-sibling::*//div[contains(@id,"attrList")]//input', deadline)
      #储藏条件
      if r.present('//label[contains(.,"储藏条件")]'):
          r.type('//label[contains(.,"储藏条件")]/following-sibling::*//div[contains(@id,"attrList")]//input', storageenv)
      #温馨提示
      if r.present('//label[contains(.,"温馨提示")]'):
          r.type('//label[contains(.,"温馨提示")]/following-sibling::*//div[contains(@id,"attrList")]//input', tips)
      #主要原料
      if r.present('//label[contains(.,"主要原料")]'):
         r.type('//label[contains(.,"主要原料")]/following-sibling::*//div[contains(@id,"attrList")]//input', mainMaterials)
      #功效成分/标志性成分及含量
      if r.present('//label[contains(.,"功效成分/标志性成分及含量")]'):
         r.type('//label[contains(.,"功效成分/标志性成分及含量")]/following-sibling::*//div[contains(@id,"attrList")]//input', functionalComponent)
      #食用方法及食用量
      if r.present('//label[contains(.,"食用方法及食用量")]'):
         r.type('//label[contains(.,"食用方法及食用量")]/following-sibling::*//div[contains(@id,"attrList")]//input', eatFunc)
         r.wait(1)
        # r.type('//label[contains(.,"食用方法及食用量")]/following-sibling::*//div[contains(@id,"attrList")]//input', eatFunc)
      #包装形式 
      if r.present('//label[contains(.,"包装形式")]/following-sibling::*//div[contains(@id,"attrList")]//input'):
         r.click('//label[contains(.,"包装形式")]/following-sibling::*//div[contains(@id,"attrList")]//input')
         r.wait(1)
         r.click('//label[contains(.,"包装形式")]/following-sibling::*//div[contains(@id,"attrList")]//ul[@class="pop-select-dropdown-list"]/li[.="'+ packageForm +'"]')
      #批准文号
      if r.present('//label[contains(.,"批准文号")]/following-sibling::*//div[contains(@id,"attrList")]//input'):
        r.type('//label[contains(.,"批准文号")]/following-sibling::*//div[contains(@id,"attrList")]//input', approveNo)

      r.type('//li[@id="nav-5"]//label[contains(.,"京东价")]/./following-sibling::div//input', jdprice)
      r.type('//li[@id="nav-5"]//label[contains(.,"市场价")]/./following-sibling::div//input', marketprice)

      r.type('//tbody[@id="attr-sku-container"]//input[@data-field="jdPrice"]', jdprice)
      r.type('//tbody[@id="attr-sku-container"]//input[@data-field="stockNum"]', storage)
      r.type('//tbody[@id="attr-sku-container"]//input[@data-field="outerId"]',id)

      # sku属性
      r.click('//a[@class="J-skin"]')
      my_specification = list(filter(None, re.split(r'(\d+)', specification)))
      if r.present('//label[contains(.,"包装规格")]/following-sibling::*//form//input'):
        r.type('//label[contains(.,"包装规格")]/following-sibling::*//form//input',my_specification[0])
        r.click('//label[contains(.,"包装规格")]/following-sibling::*//form//div[@class="pop-form-item"]//div[@class="pop-select-selection"]')
        r.click('//label[contains(.,"包装规格")]/following-sibling::*//form//div[@class="pop-form-item"]//ul/li[.="'+ my_specification[1] +'"]')

      if r.present('//div[@class="skin-model"]//label[contains(.,"包装形式")]/following-sibling::*//input'):
        r.click('//div[@class="skin-model"]//label[contains(.,"包装形式")]/following-sibling::*//input')
        r.wait(1)
        r.click('//div[@class="skin-model"]//label[contains(.,"包装形式")]/following-sibling::*//ul/li[.="'+packageForm+'"]')

      if r.present('//div[@class="skin-model"]//label[contains(.,"批准文号")]/following-sibling::*//input'):
        r.type('//div[@class="skin-model"]//label[contains(.,"批准文号")]/following-sibling::*//input', approveNo)

      my_totalWeight = list(filter(None, re.split(r'(\d+)', totalWeight)))
      if r.present('//div[@class="skin-model"]//label[contains(.,"总净含量")]/following-sibling::*//form//input'):
        r.type('//div[@class="skin-model"]//label[contains(.,"总净含量")]/following-sibling::*//form//input',my_totalWeight[0])
        r.click('//div[@class="skin-model"]//label[contains(.,"总净含量")]/following-sibling::*//form//div[@class="pop-form-item"]//div[@class="pop-select-selection"]')
        r.click('//div[@class="skin-model"]//label[contains(.,"总净含量")]/following-sibling::*//form//div[@class="pop-form-item"]//ul/li[.="'+ my_totalWeight[1] +'"]')

      r.click('//div[@class="skin-model"]/parent::*/following-sibling::*//button[contains(.,"确定")]')
      r.dom('window.scroll(0,500);')
      #图片
      productInfo = getProduct(id)
      images = productInfo['mainData']['images']
      smaImageList = list(map(lambda image: image['smaImageUrl'].replace('img750','img800'), images))
      r.click('//div[@id="wareskuimg"]//ul/li[1]')
      for image in smaImageList:
        try:
          r.wait(1)
          r.click('//div[@id="uploadImg"]')
          r.clipboard(image)
          r.keyboard('[ctrl]v')
          r.wait(2)
          r.keyboard('[enter]')
          r.wait(5)
        except:
          print('图片格式不对，跳过')
      r.click('//div[@class="img-shade"]//i[contains(@class,"pop-icon-close")]')
      #详情页
      topWapManual = list(productInfo['mainData']['product']['topWapManual'])
      wapManual = list(productInfo['mainData']['product']['wapManual'])
      topWapManual.extend(wapManual)
      for img in topWapManual:
        r.click('//div[@id="wareeditorpc"]//div[contains(@class, "menu-item") and contains(.,"插入图片")]/a')
        r.wait(1)
        r.click('//div[@id="upload"]')
        r.clipboard(img)
        r.keyboard('[ctrl]v')
        r.wait(2)
        r.keyboard('[enter]')
        r.wait(5)
      r.click('//div[@slot="footer"]/div[@class="clearfix"]/div[@class="fr"]/button[1]')
      r.wait(2)
      r.click('//div[@id="wareeditormo"]//div[@class="moblie-use"]/button')
      r.wait(2)

      r.click('//li[@id="nav-10"]//label[contains(.,"发货地")]/./following-sibling::*//div[@class="pop-select-selection"]')
      r.wait(1)
      r.click('//li[@id="nav-10"]//label[contains(.,"发货地")]/./following-sibling::*//ul[@class="pop-select-dropdown-list"]/li[.="广东"]')
      r.wait(1)
      r.click('//li[@id="nav-10"]//label[contains(.,"发货地")]/./following-sibling::*/div[@class="pop-row"]/div[2]//div[@class="pop-select-selection"]')
      r.wait(1)
      r.click('//li[@id="nav-10"]//label[contains(.,"发货地")]/./following-sibling::*/div[@class="pop-row"]/div[2]//ul[@class="pop-select-dropdown-list"]/li[.="广州市"]')
      r.click('//li[@id="nav-12"]//label[.="先款后货"]/preceding-sibling::*//input')

      r.wait(1)
      r.click('//li[@class="container-layout" and contains(.,"发票限制")]//span[contains(@class,"pop-checkbox")]//input')
      r.wait(1)
      r.click('//div[@class="editor-common-opt"]//button[contains(.,"开始销售")]')
      r.wait(3)
      if(r.present('//div[@class="stroneModel"]//div[@slot="footer"]//button[contains(.,"发布商品")]')):
          r.click('//div[@class="stroneModel"]//div[@slot="footer"]//button[contains(.,"发布商品")]')
      if(r.present('//div[@class="stroneModel"]//div[@slot="footer"]//button[contains(.,"直接发布")]')):
          r.click('//div[@class="stroneModel"]//div[@slot="footer"]//button[contains(.,"直接发布")]')
      r.wait(10)
      # while(not 'Success' in r.url()):
      #   r.wait(1)
      #   print('wait')
    except Exception as e:
      print(e)
if __name__ == '__main__':
  init()

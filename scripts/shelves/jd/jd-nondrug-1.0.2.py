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
      #类目
      firstCatalog, secondCatalog, thirdCatalog, fourthCatalog = df[2], df[3], df[4], df[5]
      #id， 标题
      id, title = df[0],df[6]
      #是否保健品
      isbaojian = df[8]
      # 批准文号，剂型，规格，产品名称
      approveNo,dosage, spec, productName = df[9], df[10], df[11],df[12]
      # 生产厂家， 国产/进口
      company,country = df[13], df[14]
      #京东价， 市场价
      jdprice, marketprice = df[15], df[16]
      #包装形式，包装规格，净含量
      packageForm, specification, totalWeight = df[17], df[18], df[19]
      storage ,brand = df[20], df[21]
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
      r.type('//input[contains(@class,"el-input__inner")]',searchText)
      # r.wait(0.5)
      # r.click('//span[@class="ser-icon"]')
      r.wait(1)
      r.present('//div[contains(@class,"category-select-drop")]')
      matchText = firstCatalog + secondCatalog + thirdCatalog
      if(str(fourthCatalog) != 'nan'):
        matchText = matchText + fourthCatalog
      print(matchText)
      if not r.exist('//div[contains(@class,"category-select-drop")]//ul[@class="el-dropdown-menu"]//li[.="'+ matchText +'"]'):
        dfs.loc[row, '备注'] = '分类错误'
        writeFiles('jd.xlsx', dfs)
        continue
      r.click('//div[contains(@class,"category-select-drop")]//ul[@class="el-dropdown-menu"]//li[.="'+ matchText +'"]')
      r.wait(1)
      r.exist('//button[contains(@class,"el-button--primary")]')
      r.click('//button[contains(@class,"el-button--primary")]')
      r.exist('//div[@class="new-r"]')

      r.mouse('down')
      r.mouse('up')

      r.type('//input[@name="title"]','[clear]'+ title)
      r.dom('window.scroll(0,300);')
      #无理由退货
      if(r.present('//label[contains(.,"无理由退货")]/following-sibling::*//div[@class="pop-select-selection"]')):
          r.click('//label[contains(.,"无理由退货")]/following-sibling::*//div[@class="pop-select-selection"]')
          r.wait(1)
          r.click('//label[contains(.,"无理由退货")]/following-sibling::*//ul[@class="pop-select-dropdown-list"]/li[.="支持7天无理由退货（一次性包装破损不支持）"]')

      brandTxt = r.read('//div[@id="warebrand"]//input')
      if brandTxt == '':
        r.click('//div[@id="warebrand"]//div[@id="ware-brand-select"]')
        r.exist('//div[@id="warebrand"]//ul[@class="pop-select-dropdown-list"]') 

        r.wait(1)
        # r.type('//div[@id="warebrand"]//input', brand)

        r.clipboard(brand)
        r.keyboard('[ctrl]v')
        r.wait(2)
        r.keyboard('[enter]')
        r.wait(1)
        r.click('//div[@id="warebrand"]//ul[@class="pop-select-dropdown-list"]/li[1]')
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
        r.click('//label[contains(.,"国产/进口")]/following-sibling::*//div[contains(@id,"attrList")]//ul[@class="pop-select-dropdown-list"]/li[.="'+ country +'"]')
      #是否保健食品
      if r.present('//label[contains(.,"是否保健食品")]'):
        r.click('//label[contains(.,"是否保健食品")]/following-sibling::*//div[contains(@id,"attrList")]/div')
        r.wait(1)
        r.click('//label[contains(.,"是否保健食品")]/following-sibling::*//div[contains(@id,"attrList")]//ul[@class="pop-select-dropdown-list"]/li[.="'+ isbaojian +'"]')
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

      r.type('//div[@class="wares-publish-sku-table"]//div[@prop-key="jdPrice"]//input', jdprice)
      r.type('//div[@class="wares-publish-sku-table"]//div[@prop-key="stockNum"]//input', storage)
      r.dom('window.scroll(0,300);')
      # sku属性
      r.click('//div[@class="wares-publish-sku-table"]//table[@class="el-table__body"]//div[@class="shop-sku-attribute"]')
      my_specification = list(filter(None, re.split(r'(\d+)', specification)))
      #包装规格
      if r.present('//div[@class="shop-sku-attribute-dialog"]//label[contains(.,"包装规格")]/following-sibling::*//input'):
        r.click('//div[@class="shop-sku-attribute-dialog"]//label[contains(.,"包装规格")]/following-sibling::*//input')
        r.type('//div[contains(@id,"el-popper-container")]//div[contains(@class,"el-popper") and not(contains(@style,"none"))]//input',my_specification[0])
        r.click('//div[contains(@id,"el-popper-container")]//div[contains(@class,"el-popper") and not(contains(@style,"none"))]//div[@class="el-input-group__append"]//input')
        r.click('//div[contains(@id,"el-popper-container")]//div[@class="el-select-dropdown"]//li[contains(@class,"el-select-dropdown__item") and .="'+my_specification[1]+'"]')
        r.click('//div[contains(@id,"el-popper-container")]//div[contains(@class,"el-popper") and not(contains(@style,"none"))]//button[.="确定"]')
      #包装形式
      if r.present('//div[@class="shop-sku-attribute-dialog"]//label[contains(.,"包装形式")]/following-sibling::*//input'):
        r.click('//div[@class="shop-sku-attribute-dialog"]//label[contains(.,"包装形式")]/following-sibling::*//div[@class="el-select"]')
        r.wait(1)
        r.click('//div[contains(@id,"el-popper-container")]//div[@class="el-select-dropdown"]//li[contains(@class,"el-select-dropdown__item") and .="'+ packageForm+'"]')
      #批准文号
      if r.present('//div[@class="shop-sku-attribute-dialog"]//label[contains(.,"批准文号")]/following-sibling::*//input'):
        r.type('//div[@class="shop-sku-attribute-dialog"]//label[contains(.,"批准文号")]/following-sibling::*//input', approveNo)

      my_totalWeight = list(filter(None, re.split(r'(\d+)', totalWeight)))
      if r.present('//div[@class="shop-sku-attribute-dialog"]//label[contains(.,"总净含量")]/following-sibling::*//input'):
        r.click('//div[@class="shop-sku-attribute-dialog"]//label[contains(.,"总净含量")]/following-sibling::*//input')
        r.click('//div[contains(@id,"el-popper-container")]//div[contains(@class,"el-popper") and not(contains(@style,"none"))]//input')

        r.type('//div[contains(@id,"el-popper-container")]//div[contains(@class,"el-popper") and not(contains(@style,"none"))]//input',my_totalWeight[0])
        r.click('//div[contains(@id,"el-popper-container")]//div[contains(@class,"el-popper") and not(contains(@style,"none"))]//div[@class="el-input-group__append"]//input')
        r.click('//div[contains(@id,"el-popper-container")]//div[@class="el-select-dropdown"]//li[contains(@class,"el-select-dropdown__item") and .="'+my_totalWeight[1]+'"]')
        r.click('//div[contains(@id,"el-popper-container")]//div[contains(@class,"el-popper") and not(contains(@style,"none"))]//button[.="确定"]')
      r.wait(1)
      # r.dom("document.evaluate('//div[@class=\"shop-sku-attribute-dialog\"]/parent::*/following-sibling::*//button[.=\"确定\"]',document).iterateNext().click()")
      
      r.click('//div[@class="shop-sku-attribute-dialog"]/parent::*/following-sibling::*//button[.="确定"]')
      r.wait(1)
      r.dom('window.scroll(0,500);')
      #图片
      productInfo = getProduct(id)
      images = productInfo['mainData']['images']
      smaImageList = list(map(lambda image: image['smaImageUrl'].replace('img750','img800'), images))
      r.click('//div[@id="wareskuimg"]//ul/li[1]')
      r.wait(2)
      r.click('//div[@class="shop-image-zone-dialog"]//div[@class="dialog-body__tree"]//div[@class="el-tree-node__content" and contains(.,"商品详情页")]')
      for image in smaImageList:
        try:
          r.wait(1)
          r.click('//div[@class="shop-image-zone-dialog"]//button[.="本地上传"]')
          r.click('//div[@class="uploader"]//button[.="选择图片"]')
          r.clipboard(image)
          r.keyboard('[ctrl]v')
          r.wait(2)
          r.keyboard('[enter]')
          r.wait(5)
        except:
          print('图片格式不对，跳过')
      r.click('//div[@class="shop-image-zone-dialog"]//footer[@class="el-dialog__footer"]//button[contains(.,"确 定")]')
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
      # r.click('//div[@id="wareeditormo"]//div[@class="moblie-use"]/button')
      # r.wait(2)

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

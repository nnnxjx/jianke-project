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


def getImages(productId):
  data = requests.get('https://fe-acgi.jianke.com/v3/products/'+str(productId))
  content = data.content.decode('utf-8')
  jsonData = json.loads(content)
  images = jsonData['mainData']['images']
  return list(map(lambda image: image['smaImageUrl'], images))

    

def auto():
  dfs = readFiles('jd.xlsx')
  row= -1
  for df in dfs.values:
    try:
      print("row="+ str(row))
      row = row + 1
      firstCatalog, secondCatalog, thirdCatalog, fourthCatalog = df[2], df[3], df[4], df[5]
      id, title = df[0],df[1]
      approvalNo, productspec= df[6], df[7]
      jdprice,  marketprice, spec, storage = df[8], df[9], df[10], df[11]
      brand = df[12]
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
      # searchText = fourthCatalog if str(fourthCatalog) != 'nan' else thirdCatalog
      # print(searchText)
      # r.type('//input[contains(@class,"ser-input")]',searchText)
      # r.wait(0.5)
      # r.click('//span[@class="ser-icon"]')
      # r.wait(1)
      # r.present('//div[@class="lian-ser"]/ul')
      # matchText = firstCatalog + '>' + secondCatalog + '>' + thirdCatalog
      # if(str(fourthCatalog) != 'nan'):
      #   matchText = matchText + '>' + fourthCatalog
      # print(matchText)
      # if not r.exist('//div[@class="lian-ser"]/ul/li[.="'+ matchText +'"]'):
      #   dfs.loc[row, '备注'] = '分类错误'
      #   writeFiles('jd.xlsx', dfs)
      #   continue
      # r.click('//div[@class="lian-ser"]/ul/li[.="'+ matchText +'"]')
      # r.wait(1)
      #.forEach(ele=>{ console.log(ele.textContent); if(ele.textContent=='"+ firstCatalog +"'){ console.log('click:' + ele.textContent); ele.click();} })
      #.find(el=>el.textContent=='"+ firstCatalog +"').click()
      print(firstCatalog)
      domtext= r.dom("var eles = Array.from(document.querySelector('[com-name=\"categoryList\"]').shadowRoot.querySelectorAll('div.vc-category-column:nth-child(1) div.vc-category-column__item')); for(var ele of eles){ if(ele.textContent=='"+ firstCatalog +"'){ ele.click()}}")
      print("domtext" + domtext)
      # r.click('//div[@class="vc-category-column__name" and .="'+ firstCatalog +'"]')
      r.wait(2)
      r.dom('document.querySelector(\'[com-name="categoryList"]\').shadowRoot.querySelectorAll(\'div.vc-category-column:nth-child(2) div.vc-category-column__item\').forEach(ele=>{  if(ele.textContent==\''+ secondCatalog +'\'){ ele.click()} })')
      # r.click('//div[@class="vc-category-column__name" and .="'+ secondCatalog +'"]')
      r.wait(2)
      if (str(thirdCatalog) != 'nan'):
        # r.click('//div[@class="vc-category-column__name" and .="'+ thirdCatalog +'"]')
        r.dom('document.querySelector(\'[com-name="categoryList"]\').shadowRoot.querySelectorAll(\'div.vc-category-column:nth-child(2) div.vc-category-column__item\').forEach(ele=>{  if(ele.textContent==\''+ thirdCatalog +'\'){ ele.click()} })')
        r.wait(2)
      if (str(fourthCatalog) != 'nan'):
        r.dom('document.querySelector(\'[com-name="categoryList"]\').shadowRoot.querySelectorAll(\'div.vc-category-column:nth-child(2) div.vc-category-column__item\').forEach(ele=>{  if(ele.textContent==\''+ fourthCatalog +'\'){ ele.click()} })')
        r.wait(2)

      r.exist('//*[@id="pubSubmit" and not (@disabled = "disabled")]')
      r.click('//*[@id="pubSubmit"]')
      r.exist('//div[@class="new-r"]')
      r.type('//label[contains(.,"请输入批准文号")]/./following-sibling::div//input', approvalNo)
      r.wait(1)
      r.click('//span[.="查询"]')
      r.exist('//label[contains(.,"请选择规格")]')
      r.click('//label[contains(.,"请选择规格信息")]/./following-sibling::div//div[@class="pop-select-selection"]')
      spectext = r.read('//ul[@class="pop-select-dropdown-list"]/li[1]')
      if spectext == '无可选规格信息' or not r.exist('//ul[@class="pop-select-dropdown-list"]/li[.="'+ productspec +'"]'):
        dfs.loc[row, '备注'] = '无可选规格信息'
        writeFiles('jd.xlsx', dfs)
        continue
      r.wait(1)
      r.click('//ul[@class="pop-select-dropdown-list"]/li[.="'+ productspec +'"]')
      r.click('//span[.="一键导入"]')
      r.wait(2)
      r.exist('//div[.="药品库信息覆盖提示"]')
      r.click('//div[.="药品库信息覆盖提示"]//parent::*//button/span[.="是"]')

      r.type('//input[@name="title"]','[clear]'+ title)
      r.dom('window.scroll(0,300);')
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
      #无理由退货
      if(r.present('//label[contains(.,"无理由退货")]/following-sibling::*//div[@class="pop-select-selection"]')):
          r.click('//label[contains(.,"无理由退货")]/following-sibling::*//div[@class="pop-select-selection"]')
          r.wait(1)
          r.click('//label[contains(.,"无理由退货")]/following-sibling::*//ul[@class="pop-select-dropdown-list"]/li[.="不支持7天无理由退货"]')

      #库内是否按批号管理
      if(r.present('//div[@name="attrNames"]//label[contains(.,"库内是否按批号管理")]/following-sibling::*//div[@class="pop-select-selection"]')):
          r.click('//div[@name="attrNames"]//label[contains(.,"库内是否按批号管理")]/following-sibling::*//div[@class="pop-select-selection"]')
          r.wait(1)
          r.click('//div[@name="attrNames"]//label[contains(.,"库内是否按批号管理")]/following-sibling::*//ul[@class="pop-select-dropdown-list"]/li[.="是"]')

      #库内是否按供应商管理
      if(r.present('//div[@name="attrNames"]//label[contains(.,"库内是否按供应商管理")]/following-sibling::*//div[@class="pop-select-selection"]')):
          r.click('//div[@name="attrNames"]//label[contains(.,"库内是否按供应商管理")]/following-sibling::*//div[@class="pop-select-selection"]')
          r.wait(1)
          r.click('//div[@name="attrNames"]//label[contains(.,"库内是否按供应商管理")]/following-sibling::*//ul[@class="pop-select-dropdown-list"]/li[.="是"]')
      #七天无理由
      if(r.present('//label[contains(.,"无理由退货")]/./following-sibling::*//div[@class="pop-select-selection"]')):
          r.click('//label[contains(.,"无理由退货")]/./following-sibling::*//div[@class="pop-select-selection"]')
          r.wait(1)
          r.click('//label[contains(.,"无理由退货")]/./following-sibling::*//ul[@class="pop-select-dropdown-list"]/li[1]')
      r.type('//li[@id="nav-5"]//label[contains(.,"京东价")]/./following-sibling::div//input', jdprice)
      r.type('//li[@id="nav-5"]//label[contains(.,"市场价")]/./following-sibling::div//input', marketprice)
      # r.click('//div[contains(@class,"skuInfo")]//input[contains(@class,"color-text")]/parent::*/parent::*/parent::*//input[@type="checkbox"]')
      # r.type('//div[contains(@class,"skuInfo")]//input[contains(@class,"color-text")]', '[clear]' + spec)
      # r.click('//tbody[@id="attr-sku-container"]')
      # r.wait(2)
      r.type('//tbody[@id="attr-sku-container"]//input[@data-field="jdPrice"]', jdprice)
      r.type('//tbody[@id="attr-sku-container"]//input[@data-field="stockNum"]', storage)
      r.type('//tbody[@id="attr-sku-container"]//input[@data-field="outerId"]',id)

      # r.click('//span[.="一键复用到所有sku主图"]')
      r.wait(1)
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
  
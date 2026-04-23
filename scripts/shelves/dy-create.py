__version__ = '1.0.3'
import rpa as r
import os
import time
from utils import utils
from service import Service
class DyShelves:

  def __init__(self) -> None:
    r.init(visual_automation = True)
    r.error(True)
    self.utils = utils()
    self.service = Service()
    # self.utils.detection()
    # self.browser = self.utils.browser
    self.excel = '/douyin.xlsx'
  
  def waitForEle(self,ele, timeout=10):
    while True:
      if r.exist(ele):
        return True
      time.sleep(1)
      timeout = timeout - 1
      if timeout < 0:
        return False
  def tryclick(self, ele):
    tryCount = 0
    while True:
      try:
        r.click(ele)
        return True
      except Exception as e:
        time.sleep(1)
        self.closeModal()
        tryCount = tryCount + 1
        if tryCount > 3:
          raise e

  def start(self):
    print(os.getcwd() + self.excel)
    df = self.utils.readFiles(os.getcwd() + self.excel)
    if '结果' not in df.columns:
      df['结果']= ''
    r.url('https://fxg.jinritemai.com/ffa/g/spu-record?type=create&btm_ppre=a0.b0.c0.d0&btm_pre=a0.b0.c0.d0')
    self.waitForEle('//div[@class="ecom-g-tabs-tab" and .="平台标品"]', 60)
    self.tryclick('//div[@class="ecom-g-tabs-tab" and .="平台标品"]')
    for index, row in df.iterrows():
      if(str(row['结果'])!='' and str(row['结果'])!='nan'):
        continue
      time.sleep(2)
      packing = ''
      if '规格' in df.columns:
        packing = row['规格']
      result = self.shelve(row['SPU'], row['产品ID'], row['价格'], packing)
      df.at[index, '结果'] = '商品提交成功' if result == '' else result
      self.utils.writeFiles(os.getcwd() + self.excel, df)


  def shelve(self, spu, productId, price, packing):
    r.type('//div[@data-btm="c74711" and @style="display: block;"]//span[@class="ecom-g-sp-input"]/input', '[clear]'+ spu)
    self.tryclick('//div[@data-btm="c74711" and @style="display: block;"]//button[.="查询"]')
    product = self.service.getProduct(productId)
    images = product['images']
    itemImgs = self.utils.getItemImages(images)
    handbook = product['product']
    commonTitle = handbook['commonTitle']
    brandDealerName = handbook['brandName']
    packing = packing if packing!= '' else handbook['packing']
    approvalNumber = handbook['approvalNumber']
    approvalNumber = approvalNumber.split('(')[0]
    title = brandDealerName + commonTitle + packing
    r.exist('//tbody[@class="ecom-g-table-tbody"]//tr//td[contains(.,"{}")]'.format(commonTitle))
    sputext = r.read('//div[@style="display: block;"]//tbody[@class="ecom-g-table-tbody"]//tr[1]/td[1]')
    print(commonTitle)
    print(packing)
    print(approvalNumber)
    print(brandDealerName)
    print(sputext)
    if(commonTitle in sputext and packing in sputext and approvalNumber in sputext and brandDealerName in sputext):
      if not r.read('//div[@style="display: block;"]//tbody[@class="ecom-g-table-tbody"]//tr[1]/td[5]') == '已上线':
        return '标品在审核中或者下线'
      r.click('//div[@style="display: block;"]//tbody[@class="ecom-g-table-tbody"]//tr[1]//td//span[.="发布商品"]/a')
      r.wait(4)
      r.popup('https://fxg.jinritemai.com/ffa/g/create?fast_publish')
      result = self.detail(productId, title, itemImgs, price)
      if result == '':
        time = 0
        while True:
          if r.present('//div[contains(.,"商品提交成功")]'):
            break
          r.wait(1)
          time = time + 1
          if time > 10:
            result = '上传失败,其余情况'
      r.dom('window.close()')
      r.wait(1)
      print(result)
      if result !='':
        r.keyboard('[enter]')
      r.wait(1)
      r.popup()
      return result
    else:
      return '商品信息匹配不上，抖音标品信息：{}， 健客信息：{}/{}/{}/{}'.format(sputext, brandDealerName, commonTitle, packing, approvalNumber)

  def closeModal(self):
    if r.present('//div[@class="auxo-modal-content"]'):
      r.click('//div[@class="auxo-modal-content"]/button[class="auxo-modal-close"]')
    if r.present('//div[@class="ecom-guide-normal-actions"]'):
      r.click('//div[@class="ecom-guide-normal-actions"]//button')
    if r.present('//div[contains(@class,"index_bg")]//div[contains(@class,"index_union")]'):
      r.click('//div[contains(@class,"index_bg")]//div[contains(@class,"index_union")]')

  def detail(self, id, title, itemImgs, price):
    # eleCount = r.count('//div[@attr-field-id="主图"]//picture')
    if len(itemImgs) < 3:
      return '图片不够3个'
    time.sleep(2)
    r.mouse('down')
    r.mouse('up')
    r.dom('window.onbeforeunload = function() {};')
    self.closeModal()
    r.type('//div[@attr-field-id="商品标题"]//input', title)
    time.sleep(1)
    self.uploadImgs(itemImgs)
    self.priceItem(id, price)
    self.delivery()
    r.click('//div[contains(@class,"index_footer")]/button')
    time.sleep(2)
    if r.present('//div[contains(@class,"index_publishErrorTextBottom")]'):
      return '上传失败,标品部分必填属性缺失'
    return ''
    # self.utils.find_element('//div[contains(@class,"index_footer")]/button').click()
  
  def uploadImgs(self,itemImgs):
    while r.count('//div[@attr-field-id="主图"]//picture') >0:
      r.click('//div[@attr-field-id="主图"]//div[@role="button"]')
      r.wait(0.5)
      r.hover('//div[@attr-field-id="主图"]//div[@role="button"]')
      r.wait(0.5)
      r.click('//div[contains(@data-b-relation-ship,"主图")]//div[contains(@class,"upload_actionAfter") and .="删除"]')
      r.wait(1)
    r.wait(1)
    imageerror = 0
    rangecount = 5 if len(itemImgs)>5 else len(itemImgs)
    for p in range (1, rangecount + 1):
      r.click('//div[@attr-field-id="主图"]//div[contains(@class,"upload_buttonGroup")][1]')
      r.wait(0.8)
      r.hover('//div[@attr-field-id="主图"]//div[contains(@class,"upload_buttonGroup")][1]')
      r.wait(0.8)
      r.click('//div[contains(@data-b-relation-ship,"主图")]//label')
      r.clipboard(itemImgs[p - 1])
      r.keyboard('[ctrl]v')
      r.wait(1)
      r.keyboard('[enter]')
      waitItemPicTime = 0
      while r.count('//div[@attr-field-id="主图"]//picture') != p - imageerror:
          time.sleep(1)
          waitItemPicTime = waitItemPicTime + 1
          if waitItemPicTime > 10:
            return '上传失败,其余情况'
          if r.present('//div[@class="ecom-g-message" and contains(.,"请勿重复上传")]'):
            imageerror = imageerror + 1
            break
      r.wait(1)

    for p in range(1, len(itemImgs)+ 1):
      # image = r.dom("return document.evaluate('//div[@attr-field-id=\"主图\"]//div[@role=\"button\"]["+ str(p)+"]//picture/img',document).iterateNext().getAttribute('src')")
      # print(image)
      # pngimage = image.replace('.image', '.png')
      # pngimage = 'https:' + pngimage if 'https' not in pngimage else pngimage
      r.click('//div[@attr-field-id="商品详情"]//div[contains(@class,"upload_batch-image-upload")]')
      r.wait(1)
      r.hover('//div[@attr-field-id="商品详情"]//div[contains(@class,"upload_batch-image-upload")]')
      r.click('//div[contains(@data-b-relation-ship,"商品详情")]//label')
      r.clipboard(itemImgs[p - 1])
      r.keyboard('[ctrl]v')
      r.wait(1)
      r.keyboard('[enter]')
      waitDetailPicTime = 0
      while r.count('//div[contains(@class,"styles_decorateImgManageWrapper")]//picture') != p:
        time.sleep(1)
        waitDetailPicTime = waitDetailPicTime + 1
        if waitDetailPicTime > 10:
          return '上传失败,其余情况'
    return ''

  def priceItem(self, productId, price):
    r.type('//div[@attr-field-id="价格与库存"]//td[contains(@class,"attr-column-field_price")]//input', price)
    r.type('//div[@attr-field-id="价格与库存"]//td[contains(@class,"attr-column-field_code")]//input', str(productId))
    # self.utils.find_element('//div[@attr-field-id="价格与库存"]//td[contains(@class,"attr-column-field_price")]').send_keys(str(price))
    # self.utils.find_element('//div[@attr-field-id="价格与库存"]//td[contains(@class,"attr-column-field_code")]').send_keys(str(productId))

  def delivery(self):
    r.click('//div[@attr-field-id="运费模板"]//div[@class="ecom-g-select-selector"]')
    # self.utils.find_element('//div[@attr-field-id="运费模板"]//div[@class="ecom-g-select-selector"]').click()
    time.sleep(1)
    r.click('//div[@title="满19元包邮"]')
    # self.utils.find_element('//div[@title="满19元包邮"]').click()
    r.click('//label[contains(@class,"ecom-g-radio-wrapper") and .="下架"]//input')

  def login(self):
    r.url('https://work.jianke-inc.com/rpalogin')
    self.waitForEle('//div[@id="ecomLoginForm"]', 60 * 2)
    self.checkDevTools()
    self.tryclick('//div[contains(@class,"switch-type-switch")]//div[contains(@class,"email")]')
    r.wait(1)
    self.coverEle('//span[@class="account-center-sdk-form"]')
    loginData = r.dom('return window.localStorage.getItem("rpaLogin");')
    r.type('//input["@fieldname="item_label_email"]', loginData['username'])
    r.type('//input["@fieldname="item_label_pwd"]', loginData['password'])
    r.wait(1)
    r.dom('document.evaluate(\'//input[@type="checkbox" and @class="auxo-checkbox-input"]\',document).iterateNext().click()')
    r.wait(1)
    r.click('//button[.="登录"]')
    self.waitForEle('//div[@class="seller-main-spin-container"]', 60 * 2)
    self.start()
  
  def deleteEle(self, xpath):
    r.dom('var ele = document.evaluate("'+ xpath +'",document).iterateNext();ele.parentNode.removeChild(ele);')

  def coverEle(self, xpath):
    r.dom('var newDiv = document.createElement("div");')
    r.dom('coverDiv.style.position = "absolute";')
    r.dom('coverDiv.style.top = 0;')
    r.dom('coverDiv.style.left = 0;')
    r.dom('coverDiv.style.width = "100%"; ')
    r.dom('coverDiv.style.height = "100%"; ')
    r.dom('coverDiv.style.backgroundColor = "white";')
    r.dom('coverDiv.style.zIndex = 1000; ')
    r.dom('document.evaluate("{}",document).iterateNext().appendChild(newDiv)'.format(xpath))

  def checkDevTools(self):
    r.dom('document.oncontextmenu = function () {return false;};')
    r.dom('document.onkeydown = function (e) {if (e.keyCode === 123) {return false;}};')
    r.dom('setInterval(function () {if (typeof console.clear !== "undefined") {location.reload();}}, 1000);')


if __name__== "__main__":
   print('开始执行')
   dy = DyShelves()
   dy.login()
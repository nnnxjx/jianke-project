__version__ = '1.0.3'
import rpa as r
import os
import time
from utils import utils
from service import Service
class KsShelves:

  def __init__(self) -> None:
    r.init(visual_automation = True)
    r.error(True)
    self.utils = utils()
    self.service = Service()
    # self.utils.detection()
    # self.browser = self.utils.browser
    self.excel = '/kuaishou.xlsx'
  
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
    r.url('https://s.kwaixiaodian.com/zone/goods/manage/spu/list')
    self.waitForEle('//div[@class="goods-manage-tabs-content-holder"]', 60)
    for index, row in df.iterrows():
      if(str(row['结果'])!='' and str(row['结果'])!='nan'):
        continue
      time.sleep(2)
      packing = ''
      if '规格' in df.columns:
        packing = row['规格']
      approvalNumber = ''
      if '国药准字' in df.columns:
        approvalNumber = row['国药准字']
      result = self.shelve(row['产品ID'], row['价格'], packing, approvalNumber)
      df.at[index, '结果'] = '商品提交成功' if result == '' else result
      self.utils.writeFiles(os.getcwd() + self.excel, df)


  def shelve(self, productId, price, packing, approvalNumber):
    searchTitle = '{} {}'.format(approvalNumber,packing)
    clearXpath = '//span[@role="button" and contains(@class,"goods-manage-input-clear-icon") and not(contains(@class,"goods-manage-input-clear-icon-hidden"))]'
    if r.present(clearXpath):
      r.click(clearXpath)
    r.type('//span[@class="goods-manage-input-affix-wrapper"]//input', searchTitle)
    self.tryclick('//div[@class="goods-manage-space-item"]/button[contains(@class,"goods-manage-btn-ghost")]')
    product = self.service.getProduct(productId)
    images = product['images']
    itemImgs = self.utils.getItemImages(images)
    handbook = product['product']
    commonTitle = handbook['commonTitle']
    brandDealerName = handbook['brandName']
    packing = packing if packing!= '' else handbook['packing']
    # approvalNumber = handbook['approvalNumber']
    # approvalNumber = approvalNumber.split('(')[0]
    title = brandDealerName + commonTitle + packing
    r.wait(4)
    # r.exist('//div[@class="goods-manage-spin-container"]//tbody[@class="goods-manage-table-tbody"]/tr[1]/td[contains(.,"{}")]'.format(approvalNumber))
    # sputext = r.read('//div[@style="display: block;"]//tbody[@class="ecom-g-table-tbody"]//tr[1]/td[1]')
    # print(commonTitle)
    # print(packing)
    # print(approvalNumber)
    # print(brandDealerName)
    # print(sputext)
    # if(commonTitle in sputext and packing in sputext and approvalNumber in sputext and brandDealerName in sputext):
    if(approvalNumber in r.read('//div[@class="goods-manage-spin-container"]//tbody[@class="goods-manage-table-tbody"]/tr[1]/td[1]')):
      r.click('//div[@class="goods-manage-spin-container"]//tbody[@class="goods-manage-table-tbody"]/tr[1]/td[4]/button[.="新建商品"]')
      r.wait(4)
      r.popup('https://s.kwaixiaodian.com/zone/goods/config/release/add')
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
    return True

  def detail(self, id, title, itemImgs, price):
    time.sleep(2)
    r.mouse('down')
    r.mouse('up')
    r.dom('window.onbeforeunload = function() {};')
    self.closeModal()
    if r.present('//div[@role="alert" and @class="goods-form-item-explain-error"]'):
      return '上传失败,标品图片格式不正确'
    r.click('//button[contains(@class,"goods-btn-primary")]')
    if self.waitForEle('//div[@class="goods-modal-confirm-body"]',10):
      return '上传失败,其余情况'
    time.sleep(1)
    r.click('//div[@class="goods-modal-confirm-btns"]//button[contains(@class,"goods-btn-primary")]')
    r.type('//div[@id="itemRelease_title"]//input', title)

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
    if r.present('//div[@class="goods-formily-item-label" and contains(.,"贮藏")]'):
      r.click('//div[@class="goods-formily-item-label" and contains(.,"贮藏")]/following-sibling::div//input')
      r.wait(0.8)
      r.click('//div[@realpropvalueid="391562972"]')
    r.click('//div[@class="goods-formily-item-label" and contains(.,"产品说明书")]/following-sibling::div//span[@class="goods-upload"]')
    r.hover('//div[@class="goods-formily-item-label" and contains(.,"产品说明书")]/following-sibling::div//span[@class="goods-upload"]')
    if r.exist('//div[contains(@class,"goods-popover-placement-top") and not(contains(@class,"goods-popover-hidden"))]'):
      r.click('//div[contains(@class,"goods-popover-placement-top") and not(contains(@class,"goods-popover-hidden"))]//div[@class="material-icon" and .="本地上传"]')
    r.wait(1)
    r.clipboard(itemImgs[0])
    r.keyboard('[ctrl]v')
    r.wait(1)
    r.keyboard('[enter]')

    r.wait(2)
    r.click('//div[@class="goods-formily-item-label" and contains(.,"药品注册证书")]/following-sibling::div//span[@class="goods-upload"]')
    r.hover('//div[@class="goods-formily-item-label" and contains(.,"药品注册证书")]/following-sibling::div//span[@class="goods-upload"]')
    if r.exist('//div[contains(@class,"goods-popover-placement-top") and not(contains(@class,"goods-popover-hidden"))]'):
      r.click('//div[contains(@class,"goods-popover-placement-top") and not(contains(@class,"goods-popover-hidden"))]//div[@class="material-icon" and .="本地上传"]')
    r.wait(1)
    r.clipboard(itemImgs[0])
    r.keyboard('[ctrl]v')
    r.wait(1)
    r.keyboard('[enter]')


    for p in range(1, len(itemImgs)+ 1):
      r.click('//button[@class="kpro-seller-material-upload-btn"]')
      r.wait(1)
      r.hover('//button[@class="kpro-seller-material-upload-btn"]')
      if r.exist('//div[contains(@class,"goods-popover-placement-top") and not(contains(@class,"goods-popover-hidden"))]'):
        r.click('//div[contains(@class,"goods-popover-placement-top") and not(contains(@class,"goods-popover-hidden"))]//div[@class="material-icon" and .="本地上传"]')
      r.wait(1)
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

  def priceItem(self, productId, price,storage):
    r.click('//div[@id="itemRelease_spec"]//button')
    r.wait(1)
    r.click('//div[@id="itemRelease_spec"]//input[@class="goods-input"]')
    if r.exist('//div[contains(@class,"goods-select-dropdown") and not(contains(@class,"goods-popover-hidden"))]'):
      r.click('//div[contains(@class,"goods-select-dropdown") and not(contains(@class,"goods-popover-hidden"))]//div[@title="规格"]')
    if r.exist('//div[@id="itemRelease_spec"]//input[@type="text"]'):
      r.type('//div[@id="itemRelease_spec"]//input[@type="text"]', '1盒装')
      r.click('//div[@id="itemRelease_spec"]//div[contains(@class,"goods-formily-item")][3]')
      r.hover('//div[@id="itemRelease_spec"]//div[contains(@class,"goods-formily-item")][3]')
      r.wait(1)
      r.click('//div[@class="kpro-seller-material-upload-popover-inner"]//img[1]')
      r.wait(1)
    r.type('//div[@id="itemRelease_sku"]//tr[@data-row-key="KEY_sku2"]/td[2]//input', storage)
    r.type('//div[@id="itemRelease_sku"]//tr[@data-row-key="KEY_sku2"]/td[3]//input', price)
    r.type('//div[@id="itemRelease_sku"]//tr[@data-row-key="KEY_sku2"]/td[4]//input', str(productId))
    # self.utils.find_element('//div[@attr-field-id="价格与库存"]//td[contains(@class,"attr-column-field_price")]').send_keys(str(price))
    # self.utils.find_element('//div[@attr-field-id="价格与库存"]//td[contains(@class,"attr-column-field_code")]').send_keys(str(productId))

  def delivery(self):
    r.click('//div[@attr-field-id="运费模板"]//div[@class="ecom-g-select-selector"]')
    # self.utils.find_element('//div[@attr-field-id="运费模板"]//div[@class="ecom-g-select-selector"]').click()
    time.sleep(1)
    r.click('//div[@title="满19元包邮"]')
    # self.utils.find_element('//div[@title="满19元包邮"]').click()
    r.click('//label[contains(@class,"ecom-g-radio-wrapper") and .="下架"]//input')

if __name__== "__main__":
   print('开始执行')
   dy = KsShelves()
   dy.start()
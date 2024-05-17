__version__ = '1.0.0'
import rpa as r
import os
# sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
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
  
  def start(self):
    print(os.getcwd() + self.excel)
    df = self.utils.readFiles(os.getcwd() + self.excel)
    if '结果' not in df.columns:
      df['结果']= ''
    r.url('https://fxg.jinritemai.com/ffa/g/spu-record?type=create&btm_ppre=a0.b0.c0.d0&btm_pre=a0.b0.c0.d0')
    time.sleep(15)
    self.closeModal()
    r.click('//div[@class="ecom-g-tabs-tab" and .="平台标品"]')
    for index, row in df.iterrows():
      if(str(row['结果'])!='' and str(row['结果'])!='nan'):
        continue
      time.sleep(2)
      result = self.shelve(row['SPU'], row['产品ID'], row['价格'])
      df.at[index, '结果'] = '已上传' if result == '' else result
      self.utils.writeFiles(os.getcwd() + self.excel, df)


  def shelve(self, spu, productId, price):
    r.type('//div[@data-btm="c74711" and @style="display: block;"]//span[@class="ecom-g-sp-input"]/input', '[clear]'+ spu)
    self.closeModal()
    r.click('//div[@data-btm="c74711" and @style="display: block;"]//button[.="查询"]')
    product = self.service.getProduct(productId)
    images = product['images']
    itemImgs = self.utils.getItemImages(images)
    handbook = product['product']
    commonTitle = handbook['commonTitle']
    brandDealerName = handbook['brandName']
    packing = handbook['packing']
    approvalNumber = handbook['approvalNumber']
    approvalNumber = approvalNumber.split('(')[0]
    title = brandDealerName + commonTitle + packing
    r.exist('//tbody[@class="ecom-g-table-tbody"]//tr//td[contains(.,"{}")'.format(commonTitle))
    sputext = r.read('//div[@style="display: block;"]//tbody[@class="ecom-g-table-tbody"]//tr[1]/td[1]')
    print(commonTitle)
    print(packing)
    print(approvalNumber)
    print(brandDealerName)
    print(sputext)
    # if(r.exist(
    #   '//tbody[@class="ecom-g-table-tbody"]//tr//td[contains(.,"{}") and contains(.,"{}") and contains(.,"{}") and contains(.,"{}")]'
    #   .format(commonTitle,packing,approvalNumber,brandDealerName)
    #   )):
    #   if r.read(('//tbody[@class="ecom-g-table-tbody"]//tr[contains(.,"{}") and contains(.,"{}") and contains(.,"{}") and contains(.,"{}")]/td[5]')
    #   .format(commonTitle,packing,approvalNumber,brandDealerName)) == '审核中':
    #     return '标品在审核中'
    #   r.click('//tbody[@class="ecom-g-table-tbody"]//tr[contains(.,"{}") and contains(.,"{}") and contains(.,"{}") and contains(.,"{}")]//td//span[.="发布商品"]/a'
    #   .format(commonTitle,packing,approvalNumber,brandDealerName))
    if(commonTitle in sputext and packing in sputext and approvalNumber in sputext and brandDealerName in sputext):
      if not r.read('//div[@style="display: block;"]//tbody[@class="ecom-g-table-tbody"]//tr[1]/td[5]') == '已上线':
        return '标品在审核中或者下线'
      r.click('//div[@style="display: block;"]//tbody[@class="ecom-g-table-tbody"]//tr[1]//td//span[.="发布商品"]/a')
      r.wait(4)
      r.popup('https://fxg.jinritemai.com/ffa/g/create?fast_publish')
      result = self.detail(productId, title, itemImgs, price)
      
      while True:
        if r.present('//div[contains(.,"商品提交成功")]'):
          break
        r.wait(1)
      r.dom('window.close()')
      print(result)
      if result =='图片不够3个':
        print('enter')
        r.wait(2)
        r.keyboard('[enter]')
      r.popup()
      return result
    else:
      return '无对应的品'

  def closeModal(self):
    if r.present('//div[@class="auxo-modal-content"]'):
      r.click('//div[@class="auxo-modal-content"]/button[class="auxo-modal-close"]')
    if r.present('//div[@class="ecom-guide-normal-actions"]'):
      r.click('//div[@class="ecom-guide-normal-actions"]//button')

  def detail(self, id, title, itemImgs, price):
    eleCount = r.count('//div[@attr-field-id="主图"]//picture')
    if eleCount + len(itemImgs) < 3:
      return '图片不够3个'
    time.sleep(10)
    r.mouse('down')
    r.mouse('up')
    r.dom('window.onbeforeunload = function() {};')
    self.closeModal()
    # self.utils.find_element('//div[@attr-field-id="商品标题"]//input').send_keys(title)
    r.type('//div[@attr-field-id="商品标题"]//input', title)
    time.sleep(1)
    self.uploadImgs(itemImgs)
    self.priceItem(id, price)
    self.delivery()
    r.click('//div[contains(@class,"index_footer")]/button')
    return ''
    # self.utils.find_element('//div[contains(@class,"index_footer")]/button').click()
  
  def uploadImgs(self,itemImgs):
    eleCount = r.count('//div[@attr-field-id="主图"]//picture') 
    if eleCount< 3:
      leftposition = 5 - eleCount
      for p in range (1, leftposition + 1):
        r.click('//div[@attr-field-id="主图"]//div[contains(@class,"upload_buttonGroup")][{}]'.format(str(p)))
        r.hover('//div[@attr-field-id="主图"]//div[contains(@class,"upload_buttonGroup")][{}]'.format(str(p)))
        r.click('//div[contains(@data-b-relation-ship,"主图")]//label')
        r.clipboard(itemImgs[p - 1])
        r.keyboard('[ctrl]v')
        r.wait(1)
        r.keyboard('[enter]')
        r.wait(2)

    for p in range(1, eleCount):
      print(p)
      image = r.dom("return document.evaluate('//div[@attr-field-id=\"主图\"]//div[@role=\"button\"]["+ str(p)+"]//picture/img',document).iterateNext().getAttribute('src')")
      print(image)
      pngimage = image.replace('.image', '.png')
      pngimage = 'https:' + pngimage if 'https' not in pngimage else pngimage
      r.click('//div[@attr-field-id="商品详情"]//div[contains(@class,"upload_batch-image-upload")]')
      r.wait(1)
      r.hover('//div[@attr-field-id="商品详情"]//div[contains(@class,"upload_batch-image-upload")]')
      r.click('//div[contains(@data-b-relation-ship,"商品详情")]//label')
      r.clipboard(pngimage)
      r.keyboard('[ctrl]v')
      r.wait(1)
      r.keyboard('[enter]')
      r.wait(3)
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


if __name__== "__main__":
   print('开始执行')
   dy = DyShelves()
   dy.start()
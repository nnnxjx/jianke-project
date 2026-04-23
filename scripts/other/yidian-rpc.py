import rpa as r
import pandas as pd
from datetime import datetime
def readFiles(excel):
  dfs = pd.read_excel(excel, dtype=str, header=0)
  return dfs
def writeFiles(excel, dfs):
    with pd.ExcelWriter(excel) as writer:
      dfs.to_excel(writer,index = False, header= True)
def init():
  r.init()
  dfs = readFiles('data.xlsx')
  row = -1
  for df in dfs.values:
    row = row + 1
    kw = df[0]
    ispcshow = pcsearch(kw)
    r.wait(2)
    ismshow = msearch(kw)
    r.wait(1)
    dfs.loc[row, '是否展示医典卡片(pc端)'] = ispcshow
    dfs.loc[row, '是否展示医典卡片(m端)'] = ismshow
    dfs.loc[row, '抓取时间'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    writeFiles('data.xlsx',dfs)




def pcsearch(kw):
  r.url('https://www.baidu.com')
  r.type("kw", kw)
  r.click('su')
  isxidinafei = "西地那非" in kw
  r.present("content_left")
  isshow = r.present('//div[@tpl="med_drugs_yd_san"]')
  isdrug = False
  if isshow and isxidinafei:
    # r.click('//div[@tpl="med_drugs_yd_san"]//a')
    # https://www.baidu.com/bh/dict/ydyp_11854265215327083224?contentid=ydyp_11854265215327083224&query=+&sf_ref=search&sf_ch=ch_search_5713&from=dicta&isPageHome=1
    # r.popup('bh/dict')
    r.url('https://www.baidu.com/bh/dict/ydyp_11854265215327083224?contentid=ydyp_11854265215327083224&query=+&sf_ref=search&sf_ch=ch_search_5713&from=dicta&isPageHome=1')
    isdrug = r.exist('//div[@class="health-dict__recommends__title" and .="相关药品"]/following-sibling::div//div[@class="health-dict__recommends__list"]')
    text = r.read('//div[@class="health-dict__recommends__title" and .="相关药品"]/following-sibling::div//div[@class="health-dict__recommends__list"]')
    isdrug = isdrug and "金戈" in text
  r.snap('page','./pc/'+ kw +".png")
  return isshow if not isxidinafei else isshow and isdrug

def msearch(kw):
  r.url('https://m.baidu.com')
  r.type('index-kw', kw)
  r.click('index-bn')
  isxidinafei = "西地那非" in kw
  r.present('page-bd')
  isshow = r.present('//div[@tpl="med_drugs_yd_san"]')
  r.snap('page','./mobile/'+ kw +".png")
  # isdrug = False
  # if isshow and isxidinafei:
  #   r.click('//div[@tpl="med_drugs_yd_san"]')
  #   isdrug = r.exist('//div[@class="hos-item"]')
  #   isdrug = isdrug and "金戈西地那非" in r.read('//div[@class="hos-item"]')
  # return isshow if not isxidinafei else isshow and isdrug
  return isshow

# if __name__ == '__main__':
init()
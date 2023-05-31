import rpa as r

def init():
  r.init()
  r.debug(True)
  r.url('http://sjcm.jianke-inc.com/BIReport')
  r.wait(3)
  if 'auth' in r.url():
    login()
  r.wait(3)
  r.url('http://sjcm.jianke-inc.com/BIReport')
  r.wait(2)
  if r.present('//span[@title="平台运营部" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
    r.click('//span[@title="平台运营部" and contains(@class, "ant-tree-node-content-wrapper-close")]')
  try:
    if r.present('//span[@title="用户数据" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
      r.click('//span[@title="用户数据" and contains(@class, "ant-tree-node-content-wrapper-close")]')
    if r.present('//span[@title="搜索数据" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
      r.click('//span[@title="搜索数据" and contains(@class, "ant-tree-node-content-wrapper-close")]')
    r.click('//span[@title="关键词搜索统计"]')
    r.wait(20)
    r.dom('document.getElementsByTagName("iframe")[0].id = "keyword"')
    r.dom('document.domain ="jianke-inc.com"')
    r.wait(60)
    r.frame('keyword')
    print('切换frame')
    if r.exist('//span[@value="关键词搜索结果统计"]'):
      print("true")
      r.click('//span[@value="关键词搜索结果统计"]')
    r.wait(60)
    r.frame()
    print('切换回main')
  except Exception as e:
    print('关键词搜索统计'+ e)
  # r.close()

def login():
  r.type('userName', 'fulinglin')
  r.type('password', 'fll2017400181fll')
  r.click('//button[@type="submit"]')

if __name__ == '__main__':
  init()
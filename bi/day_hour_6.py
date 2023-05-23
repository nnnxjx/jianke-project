import rpa as r



def init():
  r.init()
  r.url('http://sjcm.jianke-inc.com/BIReport')
  r.wait(3)
  if 'auth' in r.url():
    login()
  r.wait(3)
  r.url('http://sjcm.jianke-inc.com/BIReport')
  r.wait(2)
  if r.present('//span[@title="平台运营部" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
    r.click('//span[@title="平台运营部" and contains(@class, "ant-tree-node-content-wrapper-close")]')
  ##商品信息及数据
  try:
    if r.present('//span[@title="商品信息及数据" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
      r.click('//span[@title="商品信息及数据" and contains(@class, "ant-tree-node-content-wrapper-close")]')
    if r.present('//span[@title="商品属性" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
      r.click('//span[@title="商品属性" and contains(@class, "ant-tree-node-content-wrapper-close")]')
    r.click('//span[@title="商品价格报表"]')
    r.wait(60)
  except Exception as e:
    print('商品价格报表，加载失败，失败原因：'+ e)

  try:
    if r.present('//span[@title="供应商相关数据" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
      r.click('//span[@title="供应商相关数据" and contains(@class, "ant-tree-node-content-wrapper-close")]')
    r.click('//span[@title="商品报价渠道明细"]')
    r.wait(60)
  except Exception as e:
    print('商品报价渠道明细'+ e)

##用户数据

  try:
    if r.present('//span[@title="用户数据" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
      r.click('//span[@title="用户数据" and contains(@class, "ant-tree-node-content-wrapper-close")]')
    if r.present('//span[@title="搜索数据" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
      r.click('//span[@title="搜索数据" and contains(@class, "ant-tree-node-content-wrapper-close")]')
    r.click('//span[@title="搜索入口流量分布"]')

    r.wait(20)
    r.dom('document.getElementsByTagName("iframe")[0].id = "sousuorukou"')
    r.wait(1)
    r.frame('sousuorukou')
    r.wait(30)
    if r.exist('//span[@value="下单转化"]'):
      r.click('//span[@value="下单转化"]')
    r.wait(60)
  except Exception as e:
    print('搜索入口流量分布'+ e)
 ##价格投资
  try:
    if r.present('//span[@title="价格投资" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
      r.click('//span[@title="价格投资" and contains(@class, "ant-tree-node-content-wrapper-close")]')
    if r.present('//span[@title="其他" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
      r.click('//span[@title="其他" and contains(@class, "ant-tree-node-content-wrapper-close")]')
    r.click('//span[@title="价格投资明细-整体"]')
    r.wait(20)
    r.dom('document.getElementsByTagName("iframe")[0].id = "jiagetouzi"')
    r.wait(1)
    r.frame('jiagetouzi')
    r.wait(30)
    if r.exist('//span[@value="价格投资明细-产品"]'):
      r.click('//span[@value="价格投资明细-产品"]')
    r.wait(60)
  except Exception as e:
    print('价格投资明细'+ e)

  try:
    r.click('//span[@title="运营定价驳回明细"]')
    r.wait(60)
  except Exception as e:
    print('运营定价驳回明细'+ e)

##平台活动
  try:
    if r.present('//span[@title="平台活动" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
      r.click('//span[@title="平台活动" and contains(@class, "ant-tree-node-content-wrapper-close")]')
    if r.present('//span[@title="优惠活动" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
      r.click('//span[@title="优惠活动" and contains(@class, "ant-tree-node-content-wrapper-close")]')
    r.click('//span[@title="秒杀包邮"]')
    r.wait(60)
  except Exception as e:
    print('秒杀包邮'+ e)
  try:
    if r.present('//span[@title="优惠券数据" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
      r.click('//span[@title="优惠券数据" and contains(@class, "ant-tree-node-content-wrapper-close")]')
    r.click('//span[@title="优惠券数据"]')
    r.wait(60)
  except Exception as e:
    print('优惠券数据'+ e)

  try:
    if r.present('//span[@title="搜索活动" and contains(@class, "ant-tree-node-content-wrapper-close")]'):
      r.click('//span[@title="搜索活动" and contains(@class, "ant-tree-node-content-wrapper-close")]')
    r.click('//span[@title="设置广告语效果"]')
    r.wait(20)
    r.dom('document.getElementsByTagName("iframe")[0].id = "guanggao"')
    r.wait(1)
    r.frame('guanggao')
    r.wait(30)
    if r.exist('//span[@value="运营定价（促销价）广告词配置明细"]'):
      r.click('//span[@value="运营定价（促销价）广告词配置明细"]')
    r.wait(60)
  except Exception as e:
    print('运营定价广告词配置明细，加载失败，失败原因：'+ e)

  r.close()
def login():
  r.type('userName', 'fulinglin')
  r.type('password', 'fll2017400181fll')
  r.click('//button[@type="submit"]')

if __name__ == '__main__':
  init()
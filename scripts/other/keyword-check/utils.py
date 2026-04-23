import os
import time
from selenium.webdriver.common.keys import Keys
from selenium import webdriver
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
import re
import pandas as pd
import requests
import json
import xlrd
from datetime import datetime,timedelta
from requests.auth import HTTPBasicAuth
from selenium.webdriver.common.action_chains import ActionChains
class utils:
  keywords = ['伟哥','最','最佳','最具','最爱','最赚','最优','最优秀','最好','最大','最大程度','最高','最高级','最高档','最奢侈','最低','最低级','最低价','最底','最便宜','时尚最低价','最流行','最受欢迎','最时尚','最聚拢','最符合','最舒适','最先','最先进','最先进科学','最先进加工工艺','最先享受','最后','最后一波','最新','最新科技','最新科学','第一','中国第一','全网第一','销量第一','排名第一','唯一','第一品牌','NO.1','TOP.1','独一无二','全国第一','一流','一天','仅此一次','仅此一款','最后一波','大品牌之一','国家级','国家级产品','全球级','宇宙级','世界级','顶级','顶尖','尖端','顶级工艺','顶级享受','高级','极品','极佳','绝佳','绝对','终极','极致','首个','首选','独家','独家配方','首发','全网首发','全国首发','XX网独家','首次','首款','全国销量冠军','国家级产品','国家免检','国家领导人','填补国内空白','中国驰名','驰名商标','国际品质','大牌','金牌','名牌','王牌','领袖品牌','世界领先','遥遥领先','领导者','缔造者','创领品牌','领先上市','巨星','著名','掌门人','至尊','巅峰','奢侈','优秀','资深','领袖','之王','王者','冠军','史无前例','前无古人','永久','万能','祖传','特效','无敌','纯天然','100%','高档','正品','真皮','超赚','精准','老字号','中国驰名商标','特供','专供','专家推荐','质量免检','无需国家质量检测','免抽检','点击领奖','恭喜获奖','全民免单','点击有惊喜','点击获取','点击转身','点击试穿','点击翻转','领取奖品','秒杀','抢爆','再不抢就没了','不会更便宜了','没有他就XX','错过就没机会了','万人疯抢','全民疯抢','全民抢购','卖疯了','抢疯了','随时结束','随时涨价','马上降价','今日','今天','几天几夜','倒计时','趁现在','就','仅限','周末','周年庆','特惠趴','购物大趴','闪购','品牌团','精品团','单品团祖传','抑制','秘制','强力','特效','全效','强效','奇效','高效','速效','神效','复方','治疗','消炎','抗炎','活血','祛瘀','止咳','解毒','疗效','防治','防癌','抗癌','肿瘤','增高','益智','神丹','神仙','特效','全效','强效','奇效','高效','速效','神效','超强','纯天然','换肤','去除皱纹','处方','药方','药用','药物','医疗','医治','治疗','妊娠纹','抗菌','抑菌','除菌','灭菌','防菌','消炎','抗炎','活血','解毒','抗敏','防敏','脱敏','斑立净','无斑','祛疤','生发','毛发再生','止脱','溶脂','吸脂','瘦身','瘦脸','瘦腿','安全','无毒副作用','无效退款','无依赖','保险公司承保','家庭必备',' 热销','抢购','试用']
  def __init__(self, driver) -> None:
    self.browser = driver
  def isAlertPersent(self):
    try:
      self.browser.switch_to.alert
      return True
    except Exception as e:
      return False

  def find_element(self, xpath):
    try:
      element = WebDriverWait(self.browser, 10).until(EC.element_to_be_clickable((By.XPATH, xpath)))
      self.browser.execute_script("arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});", element)
      time.sleep(1)
      return element
    except Exception as e:
      print(e)
      return None

  def doesWebElementExist(self, xpath: str):
    try:
      self.browser.find_element(By.XPATH, xpath)
      return True
    except Exception as e:
      return False

  def clickBlankArea(self):
    action = ActionChains(self.browser)
    action.move_by_offset(0,0).click().perform()

  def downloadImgByUrl(self, url):
    dir_name = './images'
    if not os.path.exists(dir_name):
      os.makedirs(dir_name)
    smallUrl = url.split('?')[0]
    imageName = re.findall(r'[^/]+(?!.*\/)', smallUrl)[0]
    if('.jpg' not in imageName):
      imageName = imageName.split('.')[0]+ '.jpg'
    if os.path.exists(dir_name + '/'+imageName):
      return os.path.join(os.getcwd(),dir_name, imageName)
    r = requests.get(url)
    with open(dir_name + '/'+imageName, 'wb') as f:
      f.write(r.content)
    return os.path.join(os.getcwd(),dir_name, imageName)

  def uplaodImg(self, data):
    result = requests.post('http://service-gateway.internal.jianke.com/order/orders/insertOtherOrderInfo',
    auth= HTTPBasicAuth("mall_app","app_password"),
    headers={
        "Content-Type" :"application/json"
      },
    data = json.dumps(data)
    )
    content = result.content.decode('utf-8')
    print(content)
  
  def readJson(self,file):
    result={}
    with open(file, 'r') as f:
      result = json.load(f)
    return result

  def writeJson(self, file, content):
    with open(file, 'w') as f:
      json.dump(content, f)
  
  

  
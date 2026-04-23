import json
import random
import requests
from requests.auth import HTTPBasicAuth
from selenium import webdriver
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select
import time
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
def init():
  driver = webdriver.Chrome()
  driver.maximize_window()
  driver.get('https://qy.gdfda.gov.cn/eportal/dist/html/index/index.html')
  WebDriverWait(driver, 180).until(EC.visibility_of_element_located((By.ID, 'mainIframe')))
  page = 1
  keepalive= True
  while keepalive:
    print(page)
    druglist = getDrugList()
    if(len(druglist["data"])==0):
      print("没有需要上报的发热药数据")
      keepalive =False
      driver.close()
      break
    for drug in druglist["data"]:
      result = pageSubmit(driver, drug)
      report(drug, result)
    page = page + 1



def getDrugList():
  data = requests.get('http://connect.jianke.com:10080/api/order/yjj/getPushList', auth=HTTPBasicAuth("User", "0fpM3hFz1vA6nZ1W"))
  content = data.content.decode('utf-8')
  jsonData = json.loads(content)
  return jsonData

  

def report(drug, result):
  data = requests.post('http://connect.jianke.com:10080/api/order/yjj/updateState',
  auth= HTTPBasicAuth("User","0fpM3hFz1vA6nZ1W"),
  data= { 
    "TaskId": drug["TaskId"],
    "State": 1 if result["State"] else -1,
    "Message": result["Message"]
  })
  print(data)


def pageSubmit(driver: WebDriver, drug):
  try:
    OrdersCode = drug["OrdersCode"]
    purchaseFullName, telphone, purchaseIdNumber, sex = drug["PatientName"], drug["Telephone"],drug["IdCardNumber"], "男" if drug["Sex"] == 1 else "女"
    city, area, street, address = drug["CityName"], drug["RegionName"],drug["Address"],drug["Address"]
    druglist = drug["products"]
    driver.get("https://qy.gdfda.gov.cn/eportal/dist/html/ypsb/ypsb_list.html")
    WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.ID, 'add_btn')))
    driver.find_element_by_id("add_btn").click()
    time.sleep(2)
    try:
      driver.switch_to.frame("layui-layer-iframe1")
    except:
      driver.switch_to.frame("layui-layer-iframe2")
    time.sleep(1)
    driver.find_element_by_xpath("//input[@name='yibao' and @value='true']/following-sibling::div").click()
    driver.find_element_by_xpath("//input[@name='hzbr' and @value='true']/following-sibling::div").click()
    driver.find_element_by_id("purchaseFullName").send_keys(purchaseFullName)
    driver.find_element_by_id("telphone").send_keys(str(telphone))
    driver.find_element_by_id("purchaseIdNumber").send_keys(str(purchaseIdNumber))
    driver.find_element_by_xpath("//input[@name='sex' and @value='"+ sex +"']/following-sibling::div").click()
    driver.find_element_by_xpath("//*[@id='province']/following-sibling::div").click()
    time.sleep(1)
    driver.find_element_by_xpath("//*[@id='province']/following-sibling::div//dd[.='"+ city +"']").click()
    time.sleep(1)
    driver.find_element_by_xpath("//*[@id='city']/following-sibling::div").click()
    time.sleep(1)
    driver.find_element_by_xpath("//*[@id='city']/following-sibling::div//dd[.='"+ area +"']").click()
    time.sleep(1)
    driver.find_element_by_id("addressJD").send_keys(street)
    driver.find_element_by_id("address").send_keys(address)
    driver.find_element_by_xpath("//input[@name='contact' and @value='noLivingHighRisk']/following-sibling::div").click()
    driver.find_element_by_xpath("//input[@name='fever' and @value='false']/following-sibling::div").click()
    temperature = random.choice(["36.1","36.2","36.3","36.4","36.5","36.6","36.7","36.8","36.9"])
    driver.find_element_by_id("temperature").send_keys(temperature)
    driver.find_element_by_xpath("//input[@name='nodata' and @value='false']/following-sibling::div").click()
    num = 0
    for drug in druglist:
      driver.find_element_by_id("addDrug").click()
      num = num + 1
      driver.find_element_by_xpath("//*[@id='drugList']/tr["+ str(num) +"]//select/following-sibling::div").click()
      time.sleep(1)
      driver.find_element_by_xpath("//*[@id='drugList']/tr["+ str(num) +"]//select/following-sibling::div//dd[.='"+  drug["ProductName"] +"']").click()
      driver.find_element_by_xpath("//*[@id='drugList']/tr["+ str(num) +"]//input[@name='purchaseNum']").send_keys(drug["Amount"])
    driver.find_element_by_id("saveBtn").click()
    time.sleep(1)
    timeadd = 0
    while True:
      timeadd = timeadd + 1
      text = ''
      try:
        text = driver.find_element_by_class_name("layui-layer-msg").text
      except:
        print("")
      finally:
        print(timeadd)
      if (text !=""):
        print("上报发热订单"+ OrdersCode +"信息："+ purchaseFullName + "失败,失败原因："+ text)
        time.sleep(1)
        return  { "State": False, "Message": text }
        break
      time.sleep(1)
      if timeadd > 8:
        break
    print("上报发热订单"+ OrdersCode +"信息："+ purchaseFullName + "成功")
    return { "State": True, "Message": text }
  except Exception as e:
    print(e)
    return { "State": False, "Message": str(e) }
if __name__== "__main__":
  init()
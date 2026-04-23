from enum import Enum
import time
import pandas as pd
import requests
import queue
from reportenum import signEnum
from reportenum import errorEnum
q = queue.Queue()
q.put('18550109050')
class Utils():
  def IsYouXianCompany(name):
    return  "有限公司" in name or "有限责任公司" in name

  def IsNeedRegistry(companyName):
    res = requests.post('http://cnpn.gzaic.gov.cn:9080/aiceps/initLiaisonsLoginInput.html?&regNo='+ companyName)
    content = res.content.decode('utf-8')
    if content == "\"联络人不存在，请重新输入\"":
      return True
    return False

  def isAlertPersent(driver):
    try:
      driver.switch_to.alert
      return True
    except Exception as e:
      return False

  def readCodeMessage(timeout = 60):
    changeWaitTime = 0
    changemsgCount=len(open('phoneCode.txt').readlines())
    while(len(open('phoneCode.txt').readlines())==changemsgCount):
      time.sleep(1)
      changeWaitTime=changeWaitTime+1
      if(changeWaitTime > timeout):
        return ''
    else:
      with open('phoneCode.txt', 'r') as f:  #打开文件
        last_line = f.readlines()[-1] #读取所有行
        return last_line

  def readLastCodeMessage():
    with open('phoneCode.txt', 'r') as f:  #打开文件
      last_line = f.readlines()[-1]
      return last_line

  def getMobole():
    mobile = q.get()
    q.put(mobile)
    return mobile

  def dataRecord(reports, row ,error):
    try:
      print(error)
      if error == '':
        reports.loc[row, '是否申报'] = signEnum.success.value
      elif error == errorEnum.norecord or error == errorEnum.failchangelian:
        reports.loc[row, '是否申报'] = signEnum.neitherbe.value
        reports.loc[row, '备注'] = error.value
      elif error == errorEnum.succeed:
        reports.loc[row, '是否申报'] = signEnum.succeed.value
        reports.loc[row, '备注'] =''
      elif isinstance(error, Enum):
        reports.loc[row, '是否申报'] = signEnum.fail.value
        reports.loc[row, '备注'] = error.value
      else:
        reports.loc[row, '是否申报'] = signEnum.fail.value
        reports.loc[row, '备注'] = error

      reports['注册证号']=reports['注册证号'].astype(str)
      reports['联络员电话']=reports['联络员电话'].astype(str)
      reports['法定代表人身份证']= reports['法定代表人身份证'].astype(str)
      reports['联络员身份证']= reports['联络员身份证'].astype(str)
    except Exception as e:
      print(e)
    with pd.ExcelWriter('report.xlsx') as writer:
      reports.to_excel(writer,index = False, header= True)

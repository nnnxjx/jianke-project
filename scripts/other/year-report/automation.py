from enum import Enum
import time
from requests import request
from selenium import webdriver
from selenium.webdriver.support.ui import Select
import pandas as pd
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.remote.webdriver import WebDriver
import numpy as np
from reportenum import signEnum, errorEnum
from common import Utils
from user import User
from page.company import Company
from page.asset import Asset
from page.equitychange import Equitychange
from page.guarantee import Guarantee
from page.list import List
from page.outboundInvestment import OutboundInvestment
from page.partybuilding import Partybuilding
from page.previewBefore import PreviewBefore
from page.shareholder import Shareholder
from page.socialSecurity import SocialSecurity
from page.specialequipment import SpecialEquipment
from page.website import Website
year='2022'
zipCode='510000'
gudongDate= '2050-07-01'


def init():
  driver = webdriver.Chrome()
  driver.maximize_window()
  np.set_printoptions(formatter={'all': lambda x: str(x)})
  np.set_printoptions(suppress=True)
  reports = pd.read_excel('report.xlsx', dtype=str)
  row = 0
  for data in reports.values:
    signVal = '' if len(data)<=10 else str(data[10])
    if signVal == '' or signVal == 'nan' or signVal == signEnum.fail.value:
      error = stream(driver, data)
      Utils.dataRecord(reports, row ,error= error)
    row = row + 1


def stream(driver: WebDriver, data):
  try:
    companyName, regNo, leRep, certId, liaName, liaCertId, mobile,address = str(data[0]), str(data[1]), str(data[3]), str(data[5]), str(data[6]), str(data[7]),str(data[8]) ,str(data[9])
    isyouxian = Utils.IsYouXianCompany(companyName)
    isneedregistry = Utils.IsNeedRegistry(regNo)
    if isneedregistry:
      error = User().lianRegistry(drive=driver, regNo = regNo, leRep=leRep,certId=certId,liaName=liaName,liaCertId=liaCertId)
      if error != '':
        return error
    else:
      error = User().lianChange(driver=driver,regNo = regNo, leRep=leRep,certId=certId,liaName=liaName,liaCertId=liaCertId)
      if error != '':
        return error
    error = User().lianLogin(driver=driver, regNo=regNo)
    if error != '':
      return error
    
    #page
    error = List.page(driver=driver, year=year) # 列表
    if error != '':
      return error
    if isyouxian:
      Company.page(driver=driver, address=address, mobile=mobile) #企业信息
      SpecialEquipment.page(driver=driver) # 特种设备
      Shareholder.page(driver=driver,leRep=leRep) # 股东信息
      Website.page(driver=driver) # 网站信息
      Equitychange.page(driver=driver) #股权变更信息
      OutboundInvestment.page(driver=driver) #对外投资
      Asset.page(driver=driver) #资产信息
      Guarantee.page(driver=driver) #对外担保
      SocialSecurity.page(driver=driver) # 社保
      try:
        Partybuilding.page(driver=driver) # 党建
      except Exception as e:
        time.sleep(0.5)
      PreviewBefore.page(driver=driver) # 预览
    else:
      Company.page(driver=driver, address=address, mobile=mobile) #企业信息
      SpecialEquipment.page(driver=driver) # 特种设备
      Website.page(driver=driver) # 网站信息
      Asset.page(driver=driver) #资产信息
      OutboundInvestment.page(driver=driver) #对外投资
      Guarantee.page(driver=driver) #对外担保
      SocialSecurity.page(driver=driver) # 社保
      try:
        Partybuilding.page(driver=driver) # 党建
      except Exception as e:
        time.sleep(0.5)
      PreviewBefore.page(driver=driver) # 预览
    return ''
  except Exception as e:
    print(e)
    return e

# if __name__ == "__main__":
#   init()
init()


import time
from selenium import webdriver
from selenium.webdriver.support.ui import Select
import pandas as pd
import ddddocr
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
import queue
from common import Utils
from reportenum import signEnum, errorEnum
class User():
  def lianRegistry(self, driver, regNo, leRep, certId, liaName, liaCertId):
    driver.get('https://portal.scjgj.gz.gov.cn/aiceps/record/registUser.html')
    WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.ID, 'RecordForm')))
    driver.find_element_by_xpath('//*[@id="regNo"]').send_keys(str(regNo))
    driver.find_element_by_xpath('//*[@id="leRep"]').send_keys(str(leRep))
    driver.find_element_by_xpath('//*[@id="certId"]').send_keys(str(certId))
    driver.find_element_by_xpath('//*[@id="liaName"]').send_keys(str(liaName))
    dropdown = Select(driver.find_element_by_id('cerIdType'))
    dropdown.select_by_value('中华人民共和国居民身份证')
    driver.find_element_by_xpath('//*[@id="liaCertId"]').send_keys(str(liaCertId))
    phonecall = Utils.getMobole()
    driver.find_element_by_xpath('//*[@id="mobileTel"]').send_keys(phonecall)
    btnElement = driver.find_element_by_id('subBtn')
    code = Utils.readCodeMessage()
    if code != '':
      driver.find_element_by_id('verifyCode').send_keys(code)
    else:
      return errorEnum.nomessage
    if Utils.isAlertPersent(driver=driver):
      driver.switch_to.alert.accpet()
    return ''

  def lianChange(self,driver,regNo,leRep,certId, liaName,liaCertId):
    driver.get('https://portal.scjgj.gz.gov.cn/aiceps/record/initResetLiaison.html')
    WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.ID, 'login_3')))
    
    time.sleep(1)
    driver.find_element_by_id('regNo').send_keys(str(regNo))
    driver.find_element_by_id('login_3').click()
    timewait = 0
    while driver.execute_script('return $("#shieldTraName").val();')=='':
      timewait= timewait + 1
      time.sleep(1)
      if timewait>= 60:
        return errorEnum.timeout
    
    driver.find_element_by_id('leRep').send_keys(leRep)
    driver.find_element_by_id('certId').send_keys(str(certId))
    driver.find_element_by_id('liaName_xin').send_keys(str(liaName))
    dropdown = Select(driver.find_element_by_id('cerIdType_xin'))
    dropdown.select_by_value('中华人民共和国居民身份证')
    driver.find_element_by_id('liaCertId_xin').send_keys(str(liaCertId))
    phoneCall = Utils.getMobole()
    driver.find_element_by_id('mobileTel_xin').send_keys(str(phoneCall))
    inputElement = driver.find_element_by_id('verifyCode')
    driver.find_element_by_xpath('//*[@id="butn"]').click()
    btnElement = driver.find_element_by_id('subBtn')
    WebDriverWait(driver, 10).until(EC.alert_is_present())
    timealert = driver.switch_to.alert
    if '验证码在有效期' in timealert.text:
      timealert.accept()
      time.sleep(5)
      self.lianChange(driver,regNo,leRep,certId, liaName,liaCertId)
    else:
      timealert.accept()
    #等短信2分钟获取不到自动失败
    code = Utils.readCodeMessage()
    if code != '':
      inputElement.send_keys(str(code))
    else:
      return errorEnum.nomessage
    btnElement.click()
    WebDriverWait(driver, 10).until(EC.alert_is_present())
    #您好，您所录入的证件号码与您办理登记业务时登记的证件号码不一致，建议您到登记机关核对或更新证件号码，具体可以咨询相应登记机关!
    alert = driver.switch_to.alert
    if '证件号码不一致' in alert.text:
      alert.accept()
      return errorEnum.failchangelian
    alert.accept()
    return ''

  def lianLogin(self, driver, regNo):
    driver.get('https://portal.scjgj.gz.gov.cn/aiceps/liaisonsLogin.html')
    WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.ID, 'LiaisonsLoginForm')))
    time.sleep(1)
    driver.find_element_by_id('divClose').click()
    driver.find_element_by_id('denglu-div2').click()
    driver.find_element_by_id('regNo').send_keys(str(regNo))
    driver.find_element_by_xpath('//*[@id="ptvcode"]').click()
    time.sleep(1)
    timewait = 0
    while driver.execute_script('return $("#shieldlLiaName").val();') == '':
      time.sleep(1)
      timewait= timewait +1
      if timewait> 60 :
        return errorEnum.timeout
    latestCode = Utils.readLastCodeMessage()
    if latestCode !='':
      driver.find_element_by_id('vcode').send_keys(str(latestCode))
    time.sleep(1)
    if(Utils.isAlertPersent(driver=driver) and "验证码" in driver.switch_to.alert.text):
      driver.switch_to.alert.text.accept()
      driver.find_element_by_xpath('//*[@id="ptvcode"]/div/a').click()
      WebDriverWait(driver, 60).until(EC.visibility_of_element_located((By.ID, 'vimgs')))
      time.sleep(1)
      verifyE2lement = driver.find_element_by_id('vimgs')
      input2Element = driver.find_element_by_id('verifyCode')
      btn2Element = driver.find_element_by_xpath('//*[@id="woaicss_con1"]/div[2]/a')

      error = self.getVerifyCodeAndSubmit(driver, verifyE2lement, input2Element, btn2Element)
      if error != '':
        return error
      #等短信2分钟获取不到自动失败
      code = Utils.readCodeMessage()
      if code != '':
        driver.find_element_by_id('vcode').send_keys(str(code))
      else:
        return errorEnum.nomessage
    time.sleep(1)
    driver.find_element_by_xpath('//*[@id="ptDiv"]/a[1]').click()
    time.sleep(1)
    if(Utils.isAlertPersent(driver=driver) and driver.switch_to.alert.text == "该企业为注销状态"):
      time.sleep(1)
      driver.switch_to.alert.accept()
      return errorEnum.norecord
    return ''

  def getVerifyCodeAndSubmit(self, driver, verifyElement: WebElement, inputElement: WebElement, butnElement: WebElement):
    verifyImg = verifyElement.screenshot('verify.png')
    ocr=ddddocr.DdddOcr()
    with open('verify.png', 'rb') as f:
      img_bytes = f.read()
    code = ocr.classification(img_bytes)
    # code.replace('o','0')
    inputElement.clear()
    inputElement.send_keys(str(code))
    time.sleep(1)
    butnElement.click()
    WebDriverWait(driver, 60).until(EC.alert_is_present())
    time.sleep(1)
    alert = driver.switch_to.alert
    if("验证码" in alert.text):
      alert.accept()
      time.sleep(1)
      verifyElement.click()
      time.sleep(1)
      self.getVerifyCodeAndSubmit(driver,verifyElement, inputElement, butnElement )
    elif alert.text == "企业为注销或吊销状态！":
      alert.accept()
      return errorEnum.norecord
    else:
      alert.accept()
    return ''
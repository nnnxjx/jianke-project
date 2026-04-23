import os
import time
import openpyxl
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
from datetime import datetime,timedelta
from requests.auth import HTTPBasicAuth
from selenium.webdriver.common.action_chains import ActionChains
from bs4 import BeautifulSoup
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import load_der_public_key
import base64
from urllib.parse import urlparse, parse_qs
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives import padding
class utils:
  # def __init__(self, driver) -> None:
  #   self.browser = driver

  def detection(self):
    chrome_option = webdriver.ChromeOptions()
    chrome_option.add_argument("disable-blink-features=AutomationControlled")
    self.browser =webdriver.Chrome(options=chrome_option)
    print(os.curdir)
    print(os.getcwd())
    with open("./stealth.min.js", "r", encoding="utf-8") as f:
      js_code = f.read()
  #防止selenium被认出来,隐藏其特征
    self.browser.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
      "source": js_code
    })
    self.browser.maximize_window()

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
  
  def readJson(self, file):
    result={}
    with open(file, 'r') as f:
      result = json.load(f)
    return result

  def writeJson(self, file, content):
    with open(file, 'w') as f:
      json.dump(content, f)

  def readFiles(self,excel):
    workbook = openpyxl.load_workbook(excel) 
    # 选择第一个工作表  
    worksheet = workbook.active  # 或者使用 workbook.worksheets[0]  
      
    # 提取数据  
    data = []  
    for row in worksheet.iter_rows(values_only=True):  
        data.append(row)  
      
    # 假设第一行是列名  
    header = data[0]  
    data = data[1:]  # 移除标题行  
      
    # 创建 DataFrame  
    df = pd.DataFrame(data, columns=header)  
    return df

  def writeFiles(self, excel, dfs: pd.DataFrame):
      with pd.ExcelWriter(excel) as writer:
        dfs.to_excel(writer,index = False, header= True)

  def getItemImages(self, images):
    useimages = list(filter(lambda image: ('isAppDisplay' not in image or image['isAppDisplay'] !=1) and ('imageUsage' not in image or image['imageUsage'] !=3 and image['imageUsage'] !=4 and image['imageUsage'] !=5), images))
    return list(map(lambda image: image['imageUrl'] if 'http' in image['imageUrl'] else 'https://img.tianditao.com'+image['imageUrl'] + '?x-oss-process=style/img800', useimages))

  def getwapManual(self, wapManual):
    imgs = []
    html = BeautifulSoup(wapManual, 'html.parser')
    imgTags = html.find_all('img')
    for imgTag in imgTags:
      imgs.append(imgTag.get('src'))
    return imgs
  
  def generateKeyPairs(self):
    private_key = ec.generate_private_key(ec.SECP256K1(), default_backend())
    public_key = private_key.public_key()

    base64_public_key = base64.b64encode(public_key.public_bytes(
      encoding=serialization.Encoding.X962,
      format=serialization.PublicFormat.UncompressedPoint,
    )).decode()
    return  private_key, base64_public_key

  def derive(self, private_key: ec.EllipticCurvePrivateKey, public_key_str: str):
    # public_key_str = 'MFYwEAYHKoZIzj0CAQYFK4EEAAoDQgAEsY2K9udQiBzjXnqmj995NR42KIYMKooIMMZUEKsnCKpIdwzv2XCCuW4FuODE4sG0Oma7fh/f5GtTOx8EgkQZnQ=='
    public_key = load_der_public_key(base64.b64decode(public_key_str))
    
    return base64.b64encode(private_key.exchange(ec.ECDH(), public_key))
  

  def getParamsToken(self, url, redirect_param):
    parsed_url = urlparse(url)

    # 从查询字符串中解析参数
    query_params = parse_qs(parsed_url.query)

    # 获取token的值
    # 注意：parse_qs返回的是列表，即使参数只有单个值
    redirect_url = query_params.get(redirect_param, [None])[0]

    parsed_redirect_url = urlparse(redirect_url)

    # 从查询字符串中解析参数
    query_redirect_params = parse_qs(parsed_redirect_url.query)
    token = query_redirect_params.get('token', [None])[0]
    return token
  
  def decryptAES256(self, content: str, sharekey: str):
    textparams = content.split(':')
    iv = bytes.fromhex(textparams[0])
    encrypted_data = bytes.fromhex(textparams[1])
    key = sharekey[:32]
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv), backend=default_backend())
    decryptor = cipher.decryptor()
    padder = padding.PKCS7(algorithms.AES.block_size).unpadder()
    decrypted_padded_data = decryptor.update(encrypted_data) + decryptor.finalize()
    result = padder.update(decrypted_padded_data) + padder.finalize()
    return result.decode('utf-8')
  # privatekey, pubkey = generateKeyPairs()
  # print(derive(privatekey,''))
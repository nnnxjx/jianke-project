import requests
import time
import hashlib
import json
def getHeaders(timestamp):
  key = str(timestamp) + "fTN2pfuisxTavbTuYVSsNJHetwq5bJvCQkjjtiLM2dCratiA" + str(timestamp)
  hash = hashlib.sha256()
  hash.update(key.encode("utf-8"))
  signature = hash.hexdigest().upper()
  return {
       "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/107.0.0.0 Safari/537.36",
       "Referer": "http://bmfw.www.gov.cn/yqfxdjcx/risk.html",
       "Host": "bmfw.www.gov.cn",
       "Origin": "http://bmfw.www.gov.cn",
       "x-wif-nonce": "QkjjtiLM2dCratiA",
       "x-wif-paasid": "smt-application",
       "x-wif-signature": signature,
       "x-wif-timestamp": str(timestamp),
       "Content-Type": "application/json;charset=UTF-8"
  }
def getData(timestamp):
  j = "243D215B2CA449ECABF1E6C93B7D973C"
  x = "2CA32596474B4077834CCC191D351839"
  O = "3C502C97ABDA40D0A60FBEE50FAAD1DA"
  r= "23y0ufFl5YxIyGrI8hWRUZmKkvtSjLQA"
  s ="123456789abcdefg"
  o = "zdww"
  key = str(timestamp) + r + s + str(timestamp)
  hash = hashlib.sha256()
  hash.update(key.encode("utf-8"))
  signature = hash.hexdigest().upper()
  return {
      "key":O,
      "appId": "NcApplication",
      "paasHeader": o,
      "timestampHeader": str(timestamp),
      "nonceHeader": s,
      "signatureHeader": signature
  }
def init():
    timestamp = round(time.time())
    headers = getHeaders(timestamp)
    data = getData(timestamp)
    result = requests.post('http://bmfw.www.gov.cn/bjww/interface/interfaceJson',data=json.dumps(data) ,headers=headers)
    print(result)
    content = result.content.decode('utf-8')
    jsonData = json.loads(content)




if __name__== "__main__":
  init()
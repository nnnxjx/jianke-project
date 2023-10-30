import time
import re
import json
from tencentcloud.common import credential
from tencentcloud.common.profile.client_profile import ClientProfile
from tencentcloud.common.profile.http_profile import HttpProfile
from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException
from tencentcloud.ims.v20201229 import ims_client, models
import pandas as pd
import csv
import threading
import xlrd
import pymysql
from pymysql.converters import escape_string
db = pymysql.connect(host='172.17.250.112', user='develop', password='jianke@123', database='mall_product')
cursor = db.cursor()
def open_file():
  with open('setting-20230901.json') as f:
    for line in f:
      print(line)
      time.sleep(1000)

def regex_img(content):
  pattern = "https?://(img|image).*?\.(jpg|jpeg|png|gif|bmp)"
  imglist = re.findall(pattern=pattern, string= content)
  return imglist

def get_completed_img(url):
  if 'http' in url:
    return url
  else:
    return 'https://img.jianke.com' + url

def readFiles(excel):
  wb = xlrd.open_workbook(excel, encoding_override='utf-8')
  dfs = pd.read_excel(wb, dtype=str, header=0)
  return dfs

def writeFiles(excel, dfs: pd.DataFrame):
    with pd.ExcelWriter(excel) as writer:
      dfs.to_excel(writer,index = False, header= True)


def check_img(url):
  try: 
    cred = credential.Credential("AKIDfL5maJzkeZP6jGlCiDmJmG2ndL3iIvT4", "a3SiroaBfzCUijV7at46z1ujS6ay992u")
    httpProfile = HttpProfile()
    httpProfile.endpoint = "ims.tencentcloudapi.com"
    clientProfile = ClientProfile()
    clientProfile.httpProfile = httpProfile
    client = ims_client.ImsClient(cred, "ap-guangzhou", clientProfile)
    req = models.ImageModerationRequest()
    params = {
      "FileUrl": url
    }
    req.from_json_string(json.dumps(params))
    resp = client.ImageModeration(req)
    return resp
  except TencentCloudSDKException as err:
    print(err)

def read_csv():
  data = []
  with open('data.csv', 'r') as file:
      reader = csv.reader(file)
      for line in reader:
        if reader.line_num == 1:
          continue
        data.append(line)
      return data


def write_csv(slice, data):
  with open('result{}.csv'.format(slice), 'w') as file:
    writer=csv.writer(file)
    writer.writerows(data)

def check():
  while True:
    data = readData(100)
    if  len(data)==0:
      break
    # for i in range(1, 9):
    #   length = len(data)
    #   part = int(length/8)
    #   child_data = data[part * (i-1) : part * i]
    #   t = threading.Thread(target=run, args=(child_data,))
    #   t.start()
    run(data)

def readData(count):
  cursor.execute('select productcode, image from product_image_scan_result where ISNULL(tencent_suggestion) and productcode < 565000 order by productcode desc limit {}'.format(count))
  results = cursor.fetchall()
  return results

def insertData(db, cursor,productcode, suggestion, label, score, result):
  cursor.execute('update product_image_scan_result set tencent_suggestion="{}" , tencent_label="{}" , tencent_score={} , tencent_result="{}" where productcode={}'.format(suggestion,label,score, escape_string(str(result)), productcode))
  db.commit()
def run(data):
  for d in data:
    productcode = d[0]
    url = d[1]
    check_result = check_img(url)
    if not not check_result:
        suggestion = check_result.Suggestion
        label = check_result.Label
        score = check_result.Score
        result = check_result
        insertData(db,cursor,productcode,suggestion,label,score,result)
  print(data[0][0])



# check_img('https://img.jianke.com/mall/product/202204/bb3721c3e11f4397aaefef6043b8892f.jpg')
check()
cursor.close()
db.close()
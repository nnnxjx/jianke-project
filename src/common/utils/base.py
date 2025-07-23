import os
import sys
from urllib.parse import parse_qs, urlparse
import re
import pandas as pd
import requests
import json
from functools import reduce
from bs4 import BeautifulSoup
  
# def downloadImgByUrl(url):
#   dir_name = './images'
#   if not os.path.exists(dir_name):
#     os.makedirs(dir_name)
#   smallUrl = url.split('?')[0]
#   imageName = re.findall(r'[^/]+(?!.*\/)', smallUrl)[0]
#   if('.jpg' not in imageName):
#     imageName = imageName.split('.')[0]+ '.jpg'
#   if os.path.exists(dir_name + '/'+imageName):
#     file_path = os.path.join(os.getcwd(),dir_name, imageName)
#     return os.path.normpath(file_path)
#   r = requests.get(url)
#   with open(dir_name + '/'+imageName, 'wb') as f:
#     f.write(r.content)
#   file_path = os.path.join(os.getcwd(),dir_name, imageName)
#   return os.path.normpath(file_path)

def downloadImgByUrl(url, imageName=None):
  dir_name = './images'
  if not os.path.exists(dir_name):
    os.makedirs(dir_name)
  smallUrl = url.split('?')[0]
  imageName = re.findall(r'[^/]+(?!.*\/)', smallUrl)[0] if imageName is None else imageName
  if('.jpg' not in imageName):
    imageName = imageName.split('.')[0]+ '.jpg'
  if os.path.exists(dir_name + '/'+imageName):
    file_path = os.path.join(os.getcwd(),dir_name, imageName)
    return os.path.normpath(file_path)
  r = requests.get(url)
  with open(dir_name + '/'+imageName, 'wb') as f:
    f.write(r.content)
  file_path = os.path.join(os.getcwd(),dir_name, imageName)
  return os.path.normpath(file_path)   

def readJson(file):
  result={}
  with open(file, 'r') as f:
    result = json.load(f)
  return result

def writeJson(file, content):
  with open(file, 'w') as f:
    json.dump(content, f)

def readFiles(excel):
    dfs = pd.read_excel(excel, dtype=str, header=0)
    return dfs

def writeFiles(excel, dfs: pd.DataFrame):
    with pd.ExcelWriter(excel) as writer:
      dfs.to_excel(writer,index = False, header= True)

def getItemImages(images):
  useimages = list(filter(lambda image: ('isAppDisplay' not in image or image['isAppDisplay'] !=1) and ('imageUsage' not in image or image['imageUsage'] !=3 and image['imageUsage'] !=4 and image['imageUsage'] !=5), images))
  return list(map(lambda image: image['imageUrl'] if 'http' in image['imageUrl'] else 'https://img.tianditao.com'+image['imageUrl'] + '?x-oss-process=style/img800', useimages))

def getwapManual(wapManual):
  imgs = []
  html = BeautifulSoup(wapManual, 'html.parser')
  imgTags = html.find_all('img')
  for imgTag in imgTags:
    imgs.append(imgTag.get('src'))
  return imgs

def getParamsToken(url, redirect_param):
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

def get_resource_path(relative_path):
  """获取资源文件的绝对路径"""
  try:
      base_path = sys._MEIPASS  # PyInstaller 的临时文件夹
  except Exception:
      base_path = os.getcwd()
  full_path = os.path.join(base_path, *relative_path.split('/'))
    
  if not os.path.exists(full_path):
      raise FileNotFoundError(f"Resource not found: {full_path}")
    
  return full_path


def getFloatFromStr(text):
    try:
      pattern = r'\d+\.?\d?'
      evaluateMatch = re.search(pattern, text)
      result = float(evaluateMatch.group())
    except:
      result = 0
    return result

def getSpecTotal(spec):
  if spec is None:
    return 0
  packing_nums = list(map(int, re.findall(r'\d+', spec)))
  packing_reduce = reduce(lambda x,y: x*y, packing_nums) if packing_nums else 0
  return packing_reduce
  
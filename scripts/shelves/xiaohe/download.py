import json
import requests 
import os
import re
import pandas as pd
def downloadImgById(id):
  dir_name = './product/'+str(id)
  if not os.path.exists(dir_name):
    os.makedirs(dir_name)
  else:
    return
  data = requests.get('https://fe-acgi.jianke.com/v3/products/'+id)
  content = data.content.decode('utf-8')
  jsonData = json.loads(content)
  images = jsonData['mainData']['images']
  if len(images)>0:
    for image in images:
      smallUrl = image['smaImageUrl'].split('?')[0]
      print(smallUrl)
      imageName = re.findall(r'[^/]+(?!.*\/)', smallUrl)[0]
      if('.jpg' not in imageName):
        imageName = imageName.split('.')[0]+ '.jpg'
      r = requests.get(smallUrl)
      with open(dir_name + '/'+imageName, 'wb') as f:
        f.write(r.content)
    print(str(id)+'已下载')


def main(excel):
  dfs = pd.read_excel(excel, dtype=str, header=0)
  for df in dfs.values:
    downloadImgById(df[0])

main('data.xlsx')

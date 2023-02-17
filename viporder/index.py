import json
import pandas as pd
import requests
import os
reports = pd.read_excel('order.xlsx', dtype=str)
for r in reports.values:
  ordercode, rxcode, name = r[0] , r[1] , r[2]
  data = { 
     "processId": "63a30b7501027aa99e37cac4",
     "title": "创建移动医疗VIP工单（系统）,订单号："+ str(ordercode),
     "data": {
        "orderCode": ordercode,
        "23248c3a1c0e839a3eb3": rxcode,
        "d4ea98b54169be74fbe9": [ ]
     }
   }
  list = os.listdir("./order/"+ name)
  for l in list:
    data["data"]["d4ea98b54169be74fbe9"].append({
                  "name": "",
              "status": "done",
              "type": "image/jpeg",
              "uid": "0346f2eb-e799-466c-8a40-08771d8e3c67",
              "url": "https://img.jianke.com/2023viporder/"+ name + "/" + l
    })
  print(data)
  result = requests.post("http://service-gateway.internal.jianke.com/issue-track/v2/sys/tickets", data = json.dumps(data), headers={
    "Authorization": "Basic bWFsbF9hcHA6SkthcHAuMTIz",
    "Content-Type" :"application/json"
  })
  print(result.content.decode('utf-8'))

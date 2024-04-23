import json
import requests
from datetime import datetime
class Service:
  
  def getNoPresriptionOrders(self, partnerid):
     data = requests.get('http://ofc-order-business.internal.jianke.com/svc/thirdOrderSyncPrescription/list?syncStatus=0&thirdStoreCode={}'.format(partnerid))
     content = data.content.decode('utf-8')
     result = json.loads(content)
     return result['data']

  def presriptionReport(self, orderCode, prescriptionNumber, prescriptionFile):
    data = {
      "orderCode": orderCode,
      "prescriptionFile": [prescriptionFile],
      "prescriptionNumber": prescriptionNumber,
    }
    result = requests.post('http://ofc-order-business.internal.jianke.com/svc/thirdOrderSyncPrescription/sync', json.dumps(data),
    headers={
        "Content-Type" :"application/json"
    })
    content = result.content.decode('utf-8')
    return json.loads(content)

  def getProduct(self, productId):
    data = requests.get('http://app-gateway-v3.internal.jianke.com/details/api/app/mainData/'+str(productId))
    content = data.content.decode('utf-8')
    jsonData = json.loads(content)
    return jsonData

  def rpawxwebhook(self, platform, partnername):
    data = {
      "msgtype": "text",
      "text": {
        "content": "{}店铺{}获取处方单rpa异常关闭，请相关人员注意并重启".format(platform,partnername)
      }
    }
    result = requests.post('https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=1bbba490-d020-4884-9593-e72909b0fadb',data=json.dumps(data),
        headers={
        "Content-Type" :"application/json"
    })
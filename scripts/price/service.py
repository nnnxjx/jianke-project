import json
from requests.auth import HTTPBasicAuth
import requests
class Service:
  
  def getWaitCheckData(self, platform):
    data = requests.get('http://service-gateway.internal.jianke.com/inspection/prices/waitforcheck/{}'.format(str(platform)),
    # data = requests.get('http://127.0.0.1:8080/svc/prices/waitforcheck/{}'.format(str(platform)),
    auth= HTTPBasicAuth("mall_app","JKapp.123"),
    )
    content = data.content.decode('utf-8')
    result = json.loads(content)
    return result

  def priceReport(self, data):
    result = requests.post('http://service-gateway.internal.jianke.com/inspection/prices/thdata', auth=
    # result = requests.post('http://127.0.0.1:8080/svc/prices/thdata', auth=
      HTTPBasicAuth("mall_app","JKapp.123"), json = data,
    )
    
    content = result.content.decode('utf-8')
    return content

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
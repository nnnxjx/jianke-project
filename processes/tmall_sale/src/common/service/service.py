import os

import base64

import json
import requests
from requests.auth import HTTPBasicAuth


def _gateway_auth():
    username = os.getenv("BANNED_CHANNEL_USERNAME", "mall_app")
    password = os.getenv("BANNED_CHANNEL_PASSWORD", "JKapp.123")
    return HTTPBasicAuth(username, password)


def getNoPresriptionOrders(partnerid):
     data = requests.get('http://ofc-order-business.internal.jianke.com/svc/thirdOrderSyncPrescription/list?syncStatus=0&thirdStoreCode={}'.format(partnerid))
     content = data.content.decode('utf-8')
     result = json.loads(content)
     return result['data']

def presriptionReport(data):
    result = requests.post('http://ofc-order-business.internal.jianke.com/svc/thirdOrderSyncPrescription/syncBatch', json.dumps(data),
    headers={
        "Content-Type" :"application/json"
    })
    content = result.content.decode('utf-8')
    return json.loads(content)
  
def getShopPublicKey():
    data = requests.get('http://service-gateway.tst.jianke.com/inspection/ecdh/public', 
     auth=_gateway_auth(),
    )
    content = data.content.decode('utf-8')
    result = json.loads(content)
    return result['publickey'], result['token']

def getShopAccount(token, headers):
     data = requests.get('http://service-gateway.tst.jianke.com/inspection/rpa/accountbytoken/{}'.format(token), headers = headers,
                         auth=_gateway_auth(),
     )
     content = data.content.decode('utf-8')
     result = json.loads(content)
     return result

def getProduct(productId):
    try:
        data = requests.get('https://acgi.jianke.com/details/api/app/mainData/'+str(productId))
        content = data.content.decode('utf-8')
        jsonData = json.loads(content)
        return jsonData
    except:
        return None


def rpawxwebhook(platform, partnername):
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



PRODUCT_DETAIL_URL = "http://service-gateway.internal.jianke.com/products/"

def get_product_tag(product_id):
    """取商品官网关键词 productTag；任何异常/无值都返回空字符串，便于调用方跳过。"""
    try:
        username = os.getenv("BANNED_CHANNEL_USERNAME", "mall_app")
        password = os.getenv("BANNED_CHANNEL_PASSWORD", "JKapp.123")
        credential = base64.b64encode(
            "{}:{}".format(username, password).encode()
        ).decode()
        response = requests.get(
            PRODUCT_DETAIL_URL + str(product_id),
            headers={"Authorization": "Basic {}".format(credential)},
            timeout=10,
        )
        response.raise_for_status()
        tag = (response.json() or {}).get("productTag")
        return str(tag).strip() if tag else ""
    except Exception:
        return ""

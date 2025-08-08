import json
import requests
from requests.auth import HTTPBasicAuth

def getWaitTaskProducts(platform, shardIndex, shardTotal):
    params = {
        'shardIndex': shardIndex,
        'shardTotal': shardTotal
    }
    data = requests.get('http://service-gateway.internal.jianke.com/pfp/product-task/waitexcute/'+str(platform),
    auth=HTTPBasicAuth('mall_app', 'JKapp.123'), params=params)
    content = data.content.decode('utf-8')
    result = json.loads(content)
    return result


def reportPriceData(data):
    result = requests.post('http://service-gateway.internal.jianke.com/pfp/product-task/store',
    auth=HTTPBasicAuth('mall_app', 'JKapp.123'),
    headers={
        "Content-Type" :"application/json"
    },
    data=json.dumps(data))
    content = result.content.decode('utf-8')
    return json.loads(content)
    
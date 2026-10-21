# -*- coding: utf-8 -*-
# @Time   : 2026/10/10 09:34
# @Author : Hwj
# @Notice :
import requests

def get_product_class_code(product_code: int):
    """调用商品详情接口，通过商品ID获取classCode"""
    url = "http://app-gateway-v3.internal.jianke.com/details/api/app/mainData"
    res = requests.get(url, params={"productCode": product_code}, timeout=10)
    res.raise_for_status()
    data = res.json()
    class_code = data["product"]["classCode"]
    return class_code


def get_platform_category(class_code: str, platform_code: str):
    """调用类目映射接口，用内部classCode+平台编码，拿到平台类目ID"""
    url = "你的类目映射接口地址"
    res = requests.get(url, params={
        "product_category_code": class_code,
        "platform_code": platform_code
    }, timeout=10)
    res.raise_for_status()
    return res.json()


# ==========主流程调用==========
if __name__ == "__main__":
    # 任务参数（来自RPA任务队列）
    task_product_code = 910332
    task_platform = "dy" # 本次上架目标平台

    # 第一步：拿商品ID获取classCode
    inner_class_code = get_product_class_code(task_product_code)
    print(f"内部类目编码：{inner_class_code}")

    # 第二步：拿classCode+平台，调用类目接口
    cate_info = get_platform_category(inner_class_code, task_platform)
    print("平台类目信息：", cate_info)

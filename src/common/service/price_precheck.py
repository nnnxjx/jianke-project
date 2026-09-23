# -*- coding: utf-8 -*-
"""
控价预检模块
登录拼多多 → 读店铺信息 → 调接口检查所有商品 → 返回合格商品列表
"""
# 导入pandas，读写Excel
import pandas as pd
# 导入requests，调HTTP接口
import requests
# 导入base64，做鉴权编码
import base64

# ============ 配置 ============
# 最低限价查询接口地址
API_URL = "http://jksoft-servicegateway-erp2.tst.jianke.com/api/v1/pms/controlled-sales/lowest-price-query"
# 鉴权：mall_app:app_password 转Base64
AUTH = base64.b64encode(b"mall_app:app_password").decode()
# 请求头
HEADERS = {
    "Authorization": f"Basic {AUTH}",
    "Content-Type": "application/json"
}

# ============ 平台列名映射表 ============
# 每个平台的Excel列名不一样，用这个映射表统一
PLATFORM_CONFIG = {
    "pdd": {
        "product_id": "产品ID",
        "product_name": "药品通用名",
        "spec_name": "规格名称",
        "price": "拼单价",
        "spec_is_text": True,  # 规格是文字，要正则提取数字（如"1盒装【...】"）
        "single_spec_only": False,  # 有多个规格
    },
    "jd": {
        "product_id": "商品ID",
        "product_name": "通用名",
        "spec_name": "规格",
        "price": "价格",
        "spec_is_text": False,  # 规格是纯数字（如1、3、5）
        "single_spec_only": False,
    },
    "ks": {
        "product_id": "商品ID",
        "product_name": "通用名",
        "spec_name": "规格",
        "price": "价格",
        "spec_is_text": False,
        "single_spec_only": False,
    },
    "tmall": {
        "product_id": "商品编码",
        "product_name": "商品名称",
        "spec_name": "规格",
        "price": "价格",
        "spec_is_text": False,
        "single_spec_only": True,  # 天猫只有单规格
    },
    "douyin": {
        "product_id": "商品ID",  # 抖音的商品ID列名
        "product_name": "商品名称",  # 抖音的商品名称列名
        "spec_name": "规格",  # 抖音的规格列名
        "price": "价格",  # 抖音的价格列名
        "spec_is_text": False,  # 规格是纯数字还是文字
        "single_spec_only": False,  # 有没有多规格
    },
}


def fetch_price_rule(product_id):
    """调规则比对接口，返回完整控价规则"""
    # 请求参数
    data = {
        "productId": str(product_id)
    }

    try:
        # 发POST请求，超时30秒
        resp = requests.post(API_URL, json=data, headers=HEADERS, timeout=30)
        # 返回JSON转字典
        result = resp.json()
    except Exception as e:
        # 请求失败
        return None, f"接口调用失败: {e}"

    # 检查是否成功
    if not result.get("success"):
        # 获取错误信息
        error_code = result.get("code", "未知错误码")
        error_msg = result.get("message", "未知错误")

        # 根据错误码给出具体提示
        if error_code == "A401":
            return None, f"认证失败：账号或密码错误"
        elif error_code == "B002":
            return None, f"参数错误：{error_msg}"
        elif error_code == "S999":
            return None, f"服务器错误：{error_msg}"
        else:
            return None, f"接口错误[{error_code}]：{error_msg}"

    # 取出业务数据
    d = result.get("data")

    # 如果没有规则（ruleStatus为null），返回None
    if not d or not d.get("ruleStatus"):
        return None, None

    # 返回完整规则数据
    return d, None


def check_shop_scope(shop_scopes, current_platform, shop_name=None, channel_code=None, client=None):
    """
    判断当前店铺是否在控价范围内
    优先用channelCode匹配，没有就用shopName匹配
    返回: True=要控价, False=不用控价
    """

    # 如果没有传入 client，创建新的
    if client is None:
        from common.service.banned_channel import BannedChannelClient
        client = BannedChannelClient()

    # 从缓存中获取 channel_code
    if channel_code is None:
        from common.service.banned_channel import normalize_platform, normalize_shop_name
        key = (normalize_platform(current_platform), normalize_shop_name(shop_name))

        # 如果缓存中没有，先调用 get_shop_configs()
        if key not in client._config_cache:
            client.get_shop_configs(current_platform, shop_name)

        # 从缓存中获取配置
        cached_configs = client._config_cache.get(key)
        channel_code = None
        if cached_configs:
            channel_code = cached_configs[0].get("channel_code")

    print(f"Channel Code: {channel_code}")

    #  放在方法最前面：先检查有没有店铺信息
    if not shop_name and not channel_code:
        # 连店铺信息都没有，直接报错，防止误上架
        raise ValueError("店铺信息缺失：shop_name 和 channel_code 都为空")

    # 如果没有店铺范围，不用控价
    if not shop_scopes:
        return False

    # 遍历每个平台的范围
    for scope in shop_scopes:
        # 只看当前平台（比如pdd）
        if scope.get("platform") != current_platform:
            continue

        # selectAll=true：这个平台所有店铺都要控价
        if scope.get("selectAll"):
            return True

        # selectAll=false：只看items里列的店铺
        items = scope.get("items", [])

        # 遍历items，匹配店铺
        for item in items:
            # 优先用channelCode匹配
            if channel_code and item.get("channelCode") == channel_code:
                return True
            # 没有channelCode就用店铺名匹配
            if shop_name and item.get("shopName") == shop_name:
                return True

        # 当前平台在shopScopes里，但店铺不在items里 → 不用控价
        return False

    # 当前平台不在shopScopes里 → 不用控价
    return False


def match_ladder_price(ladder, buy_quantity):
    """从阶梯价列表中匹配当前数量对应的最低单价"""
    if not ladder:
        return None
    # 从大到小排序，找第一个 minBuyQty <= 数量 的档位
    for tier in sorted(ladder, key=lambda x: -x["minBuyQty"]):
        if buy_quantity >= tier["minBuyQty"]:
            return tier["unitMinPrice"]
    return None


import re


def get_specs(row, platform="pdd"):
    """
    从Excel行中提取所有规格
    :param row: Excel的一行数据
    :param platform: 平台名（pdd/jd/ks/tmall）
    """
    # 获取当前平台的列名配置
    config = PLATFORM_CONFIG.get(platform, PLATFORM_CONFIG["pdd"])

    specs = []
    spec_num = 0
    while True:
        # 根据平台取列名
        if spec_num == 0:
            qty_col = config["spec_name"]
            price_col = config["price"]
        else:
            qty_col = f"{config['spec_name']}.{spec_num}"
            price_col = f"{config['price']}.{spec_num}"

        if qty_col not in row or price_col not in row:
            break

        qty = row.get(qty_col)
        price = row.get(price_col)
        if pd.isna(qty) or pd.isna(price) or qty == "" or price == "":
            break

        # 根据平台判断规格值格式
        if config.get("spec_is_text"):
            # 拼多多：从"1盒装【...】"提取数字1
            match = re.search(r'(\d+)', str(qty))
            qty_num = float(match.group(1)) if match else 1.0
        else:
            # 京东/快手/天猫：直接是数字
            qty_num = float(qty)

        specs.append({
            "index": spec_num + 1,
            "qty": qty_num,
            "price": float(price)
        })
        spec_num += 1

        # 天猫只有单规格，跳出循环
        if config.get("single_spec_only"):
            break

    return specs


def check_one_product(row, platform, shop_name=None, channel_code=None):
    """
    检查单个商品是否符合控价规则
    返回: (是否合格, 错误信息)
        True, "" → 合格，可以上架
        False, "错误原因" → 不合格，不能上架
    """
    # 1. 获取当前平台的列名配置
    config = PLATFORM_CONFIG.get(platform, PLATFORM_CONFIG["pdd"])

    # 2. 读取商品ID
    product_id = str(row.get(config["product_id"], "")).strip()
    if not product_id or product_id == "nan":
        return False, "商品ID为空"

    # 3. 提取规格
    specs = get_specs(row, platform)
    if not specs:
        return False, "无规格信息"

    # 4. 调接口拿控价规则
    rule_data, err = fetch_price_rule(product_id)
    if err:
        return False, f"控价检查失败: {err}"

    # 5. 无控价规则，直接通过
    if rule_data is None:
        return True, ""

    # 6. 检查当前店铺是否在控价范围内
    shop_scopes = rule_data.get("shopScopes", [])
    try:
        need_control = check_shop_scope(shop_scopes, platform, shop_name, channel_code)
    except ValueError as e:
        return False, str(e)

    # 7. 不在控价范围，直接通过
    if not need_control:
        return True, ""

    # 8. 在控价范围内，检查每个规格价格
    ladder = rule_data.get("ladderPrices", [])
    pricing_mode = rule_data.get("pricingMode")
    errors = []

    for spec in specs:
        if pricing_mode == 1:
            min_price = ladder[0].get("unitMinPrice") if ladder else None
        else:
            min_price = match_ladder_price(ladder, spec["qty"])

        if min_price is None:
            continue

        unit_price = spec["price"] / spec["qty"]
        if unit_price < min_price:
            errors.append(
                f"规格{spec['index']}单价{unit_price:.2f}元低于最低{min_price}元"
            )

    # 9. 返回结果
    if errors:
        return False, "控价不通过: " + "; ".join(errors)
    else:
        return True, ""




# -*- coding: utf-8 -*-
"""
控价预检模块
登录拼多多 → 读店铺信息 → 调接口检查所有商品 → 返回合格商品列表
"""
# 导入base64，做鉴权编码
import base64
import os
import re

# 导入pandas，读写Excel
import pandas as pd
# 导入requests，调HTTP接口
import requests

from common.service.banned_channel import BannedChannelClient

# ============ 配置 ============
# 最低限价查询接口地址
API_URL = "http://jksoft-servicegateway.internal.jianke.com/api/v1/pms/controlled-sales/lowest-price-query"
# API_URL = "http://127.0.0.1:8000/api/v1/pms/controlled-sales/lowest-price-query/4"
# 鉴权凭据：默认 ofc_app:f9b2b1dcd9c928de（格式 user:password），可用环境变量 PRICE_PRECHECK_AUTH 覆盖；内部 Base64
def _price_auth() -> str:
    raw = os.getenv("PRICE_PRECHECK_AUTH", "ofc_app:f9b2b1dcd9c928de")
    return base64.b64encode(raw.encode()).decode()


HEADERS = {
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
        "spec_is_text": True,
        "single_spec_only": False,
    },
    "tmall": {
        "product_id": "商品编码",
        "product_name": "商品名称",
        "spec_name": "规格",
        "price": "价格",
        "spec_is_text": False,
        "single_spec_only": True,  # 天猫只有单规格
        # 规格列是"100mg*60片"这类描述文本，商品本身就是最小销售单位，
        # 购买数量恒为 1；不可从文本里抠数字，否则单价与限价档位口径错配
        "qty_is_fixed_one": True,
    },
    "douyin": {
        "product_id": "产品ID",  # 与抖音上架、禁售检查使用同一商品编号列
        "product_name": "商品名称",  # 抖音的商品名称列名
        "spec_name": "规格",  # 抖音的规格列名
        "price": "价格",  # 抖音的价格列名
        "spec_is_text": True,  # 规格是销售包装描述，不是购买件数
        "single_spec_only": True,  # 每行上架一个 SKU
        "qty_is_fixed_one": True,  # 价格对应一个完整销售包装
    },
}

# ============ 店铺配置共享客户端 ============
# BannedChannelClient 的配置缓存是实例级的（self._config_cache），跟随实例生命周期。
# 若在 check_shop_scope 内按商品行逐个 new，缓存寿命就只有一次函数调用，
# 每行商品都会真发一次 HTTP 查店铺配置。这里提升为进程级单例。
#
# 各上架流程在 make_preflight(..., client=get_shared_client()) 注入同一实例，
# 于是「禁售校验」与「控价」两条链路共用一份缓存，整轮上架只查一次店铺配置。
_SHOP_CONFIG_CLIENT = None


def get_shared_client():
    """返回进程内共享的 BannedChannelClient（懒加载）。

    同一实例可复用两样东西：
      1. _config_cache  —— 店铺配置字典缓存，避免重复查列表接口
      2. requests.Session —— 底层 TCP 连接池，避免重复握手

    目前被两处使用，二者拿到的是同一个实例：
      - 调用方 make_preflight(client=...)      → 禁售校验
      - check_shop_scope 兜底（未显式注入时）  → 控价
    """
    global _SHOP_CONFIG_CLIENT
    if _SHOP_CONFIG_CLIENT is None:
        # 延迟导入：避免模块顶层引入 selenium 依赖链，且只在真正用到时才加载
        from common.service.banned_channel import BannedChannelClient
        _SHOP_CONFIG_CLIENT = BannedChannelClient()
    return _SHOP_CONFIG_CLIENT


def fetch_price_rule(product_id, buy_quantity=None, query_time=None):
    """调规则比对接口（V1.5 批量入口，单商品查询 items 传 1 条），返回完整控价规则"""
    item = {"productId": str(product_id)}
    if buy_quantity is not None:
        item["buyQuantity"] = int(buy_quantity)
    data = {"items": [item]}
    if query_time:
        data["queryTime"] = query_time

    try:
        resp = requests.post(
            API_URL, json=data,
            headers={**HEADERS, "Authorization": f"Basic {_price_auth()}"},
            timeout=30,
        )
        result = resp.json()
    except Exception as e:
        return None, f"接口调用失败: {e}"

    # 判定成败以 success + code 为准
    if not result.get("success"):
        error_code = result.get("code", "未知错误码")
        error_msg = result.get("message", "未知错误")
        if error_code == "A401":
            return None, "认证失败：账号或密码错误"
        elif error_code == "B002":
            return None, f"参数错误：{error_msg}"
        elif error_code == "S999":
            return None, f"服务器错误：{error_msg}"
        else:
            return None, f"接口错误[{error_code}]：{error_msg}"

    # V1.5：data.items 与请求条目一一对应、恒返回
    d = result.get("data") or {}
    items = d.get("items") or []
    if not items:
        return None, None
    entry = items[0]

    # 无有效规则：条目 ruleStatus 为 null，字段 null/[]，仍 success=true → 放行
    if not entry.get("ruleStatus"):
        return None, None

    # 可选：不限价时段内 → 放行（V1.5 timeWindows 语义）
    if query_time:
        for window in entry.get("timeWindows") or []:
            start, end = window.get("startTime"), window.get("endTime")
            if start and end and start <= query_time[11:19] <= end:
                return None, None

    return entry, None


def check_shop_scope(shop_scopes, current_platform, shop_name=None, channel_code=None, client=None):
    """
    判断当前店铺是否在控价范围内
    优先用channelCode匹配，没有就用shopName匹配
    返回: True=要控价, False=不用控价
    """

    # 没传 client 时用进程级共享实例：BannedChannelClient 的缓存是实例级的，
    # 每次新建会让缓存寿命缩短到一次函数调用，导致每行商品都真发一次 HTTP。
    client = client or get_shared_client()

    # 支持两种共享客户端契约：旧版返回 (configs, channel_code)，
    # 新版返回 configs；两者都复用同一份店铺配置缓存。
    if channel_code is None:
        shop_config_result = client.get_shop_configs(current_platform, shop_name)
        if (
                isinstance(shop_config_result, tuple)
                and len(shop_config_result) == 2
                and isinstance(shop_config_result[0], (list, tuple))
                and all(isinstance(item, dict) for item in shop_config_result[0])
                and (
                shop_config_result[1] is None
                or isinstance(shop_config_result[1], str)
        )
        ):
            configs, channel_code = shop_config_result
        else:
            configs = shop_config_result or ()
            channel_code = configs[0].get("channelCode") if configs else None

    print(f"Channel Code: {channel_code}")

    #  放在方法最前面：先检查有没有店铺信息
    if not shop_name and not channel_code:
        # 连店铺信息都没有，直接报错，防止误上架
        print("店铺信息缺失：shop_name 和 channel_code 都为空")
        raise ValueError("店铺信息缺失：shop_name 和 channel_code 都为空")

    # 如果没有店铺范围，不用控价
    if not shop_scopes:
        print("该店铺不在平台控价范围内，不需要控价")
        return False

    # 遍历每个平台的范围
    for scope in shop_scopes:
        # 只看当前平台（比如pdd）
        if scope.get("platform") != current_platform:
            continue

        # selectAll=true：这个平台所有店铺都要控价
        if scope.get("selectAll"):
            print("该平台所有店铺都需要控价")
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
        print("当前平台在shopScopes里，但店铺不在items里 → 不用控价")
        return False

    # 当前平台不在shopScopes里 → 不用控价
    print("当前平台不在shopScopes里 → 不用控价")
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


def get_specs(row, platform="pdd"):
    """
    从Excel行中提取所有规格
    :param row: Excel的一行数据
    :param platform: 平台名（pdd/jd/ks/tmall/douyin）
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
        if config.get("qty_is_fixed_one"):
            # 单规格平台（天猫）：规格列是"100mg*60片"这类描述文本，
            # 商品本身就是最小销售单位，购买数量恒为 1。
            # 不可从文本中提取数字：限价档位 minBuyQty 按"件"计，
            # 抠出 60 会让单价缩小 60 倍，导致控价误判。
            qty_num = 1.0
        elif config.get("spec_is_text"):
            # 拼多多：从"1盒装【...】"提取数字1
            match = re.search(r'(\d+)', str(qty))
            qty_num = float(match.group(1)) if match else 1.0
        else:
            # 京东/快手/抖音：直接是数字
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

    print(f"[控价] 商品ID={product_id} 平台={platform} 规格={specs}")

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

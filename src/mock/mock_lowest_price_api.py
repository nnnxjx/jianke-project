# -*- coding: utf-8 -*-
"""最低限价查询接口（V1.4）本地 Mock —— 24 场景（12 规则形态 + 12 价格分支）

启动:  python mock_lowest_price_api.py
地址:  http://127.0.0.1:8000/api/v1/pms/controlled-sales/lowest-price-query

URL 两种用法（二选一，可混用）:
  1) POST /api/v1/pms/controlled-sales/lowest-price-query        → 顺序循环模式
     第 1~24 个请求依次返回场景 1~24，循环往复（重启回到场景1）
  2) POST /api/v1/pms/controlled-sales/lowest-price-query/<N>    → 直接返回第 N 个场景
     例: .../query/13 → 直接测"价格分支·低于(1盒档22.00)"
     指定模式不消耗循环计数，两种模式混用互不干扰

多平台: 顶部 PLATFORM_SCOPES 按平台配置真实店铺(channelCode/shopName)：
  - pdd / jd 已填真实值；tmall / ks / douyin 留空 = 该平台流程走"控价范围为空→放行"
  - 拦截场景(2~8, 13~24)返回全平台分组，各平台流程只匹配自己平台的分组

E2E 对应: Excel 第 N 行商品 = 顺序循环第 N 个请求；或用 URL/N 单独验证某条。
  拼单价 = 规格总价（如 10盒装 199.00 → 单价 19.9）；
  价格分支场景(13~24)建议该行只填一个规格（"规格名称"列），其余规格列留空。

特殊:  请求体不是合法 JSON 时恒定返回 B002（HTTP 层契约，不进循环）
日志:  打印 请求序号/场景名/Excel数据要求/时间/来源/请求头/请求体/响应状态/完整响应体
"""
import json
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from itertools import cycle

API_PATH = "/api/v1/pms/controlled-sales/lowest-price-query"
PORT = 8000

# ============ 多平台店铺配置（按你的实际店铺填，留空=该平台流程放行） ============
PLATFORM_SCOPES = {
    "pdd": [{"channelCode": "2025063000000001", "shopName": "启石大药房旗舰店"}],
    "jd": [{"channelCode": "JD001", "shopName": "方舟云康大药房旗舰店"}],
    # TODO: 填淘宝/快手/抖音店铺（channelCode + shopName）
    "tmall": [],
    "ks": [],
    "douyin": [],
}

ALL_SCOPES = [{"selectAll": False, "platform": plat, "items": items}
              for plat, items in PLATFORM_SCOPES.items()]
EMPTY_SCOPES = [{"selectAll": False, "platform": plat, "items": []}
                for plat in PLATFORM_SCOPES]
ALL_SELECTALL = [{"selectAll": True, "platform": plat, "items": []}
                 for plat in PLATFORM_SCOPES]


def make_success(data):
    return {"statusCode": 200, "code": "0", "data": data,
            "success": True, "message": "成功", "timestamp": int(time.time() * 1000)}


def make_error(http_status, code, message):
    return {"statusCode": http_status, "code": code, "data": None,
            "success": False, "message": message, "timestamp": int(time.time() * 1000)}


def ladder_2():
    return [{"minBuyQty": 1, "unitMinPrice": 299.00},
            {"minBuyQty": 10, "unitMinPrice": 19.90},
            {"minBuyQty": 20, "unitMinPrice": 17.50}]


def base_success(pricing_mode=2, ladder=None, scopes=None, time_windows=None, strict=True):
    return {
        "ruleStatus": 50,
        "unitMinPrice": None,              # 不传 buyQuantity 时为 null
        "pricingMode": pricing_mode,
        "ladderPrices": ladder if ladder is not None else ladder_2(),
        "strictPriceControl": strict,
        "timeWindows": time_windows if time_windows is not None else [],
        "shopScopes": scopes if scopes is not None else EMPTY_SCOPES,
    }


def success_response(base, body):
    """成功场景统一套外壳，并处理 buyQuantity → 命中档单价"""
    if body.get("buyQuantity"):
        qty = int(body["buyQuantity"])
        for tier in reversed(base["ladderPrices"]):   # 升序，取满足的最大档
            if qty >= tier["minBuyQty"]:
                base["unitMinPrice"] = tier["unitMinPrice"]
                break
    return 200, make_success(base)


def price_branch(min_price, pricing_mode=2):
    """价格分支场景：单档阶梯价（任何规格数量都命中同一最低价）"""
    ladder = [{"minBuyQty": 1, "unitMinPrice": min_price}]
    return lambda body: success_response(
        base_success(pricing_mode=pricing_mode, ladder=ladder, scopes=ALL_SCOPES), body)


# ---------------- 24 种可能结果（按顺序） ----------------
# 每条: (场景名, Excel 数据要求, 处理函数)
SCENARIOS = [
    # ===== 第 1~12 个请求：规则形态场景 =====
    ("1. 放行：有规则但控价范围为空",
     "任意规格/价格（预期放行）",
     lambda body: success_response(base_success(), body)),
    ("2. 阶梯价拦截（items 含当前店铺）",
     "任选一档低价（如 规格=1盒装,拼单价=12；或 10盒装=190；20盒装=340）→ 拦截",
     lambda body: success_response(base_success(scopes=ALL_SCOPES), body)),
    ("3. 统一价拦截（pricingMode=1）",
     "规格=1盒装, 拼单价=12（低于22）→ 拦截",
     lambda body: success_response(
         base_success(pricing_mode=1,
                      ladder=[{"minBuyQty": 1, "unitMinPrice": 300.00}],
                      scopes=ALL_SCOPES),
         body)),
    ("4. selectAll 全店控价",
     "规格=1盒装, 拼单价=12 → 拦截",
     lambda body: success_response(base_success(scopes=ALL_SELECTALL), body)),
    ("5. 多平台多店铺（jd+pdd）",
     "规格=1盒装, 拼单价=12 → 拦截",
     lambda body: success_response(
         base_success(scopes=[
             {"selectAll": False, "platform": "jd", "items": PLATFORM_SCOPES["jd"]},
             {"selectAll": False, "platform": "pdd", "items": PLATFORM_SCOPES["pdd"]},
         ]), body)),
    ("6. 每日不限价时段（22:00-23:30）",
     "规格=1盒装, 拼单价=12 → 拦截（当前代码未实现时段，等同场景2）",
     lambda body: success_response(
         base_success(time_windows=[{"startTime": "22:00:00", "endTime": "23:30:00"}],
                      scopes=ALL_SCOPES), body)),
    ("7. 全天控价（timeWindows=[]）",
     "规格=1盒装, 拼单价=12 → 拦截",
     lambda body: success_response(base_success(scopes=ALL_SCOPES), body)),
    ("8. 非严格控价（strictPriceControl=false）",
     "规格=1盒装, 拼单价=12 → 拦截（代码未读取该字段，等同场景2）",
     lambda body: success_response(base_success(strict=False, scopes=ALL_SCOPES), body)),
    ("9. 无有效规则（data=null）",
     "任意规格/价格（预期放行）",
     lambda body: (200, make_success(None))),
    ("10. 认证失败 A401",
     "任意（接口直接报错，不进价格判定）→ 控价检查失败",
     lambda body: (401, make_error(401, "A401", "认证失败"))),
    ("11. 参数校验失败 B002",
     "任意 → 控价检查失败",
     lambda body: (400, make_error(400, "B002", "购买数量必须大于等于1"))),
    ("12. 服务端异常 S999",
     "任意 → 控价检查失败",
     lambda body: (500, make_error(500, "S999", "服务端异常"))),

    # ===== 第 13~24 个请求：价格判定分支场景 =====
    # 单档阶梯价：任何规格数量都命中同一最低价，Excel 只需按"规格名称 + 拼单价(总价)"填
    ("13. 价格分支·低于(1盒档 22.00)",
     "规格=1盒装, 拼单价=12.00 → 单价12 < 22 → 拦截",
     price_branch(22.00)),
    ("14. 价格分支·等于(1盒档 22.00)",
     "规格=1盒装, 拼单价=22.00 → 单价=22 → 放行(边界)",
     price_branch(22.00)),
    ("15. 价格分支·高于(1盒档 22.00)",
     "规格=1盒装, 拼单价=25.00 → 单价25 > 22 → 放行",
     price_branch(22.00)),
    ("16. 价格分支·低于(10盒档 19.90)",
     "规格=10盒装, 拼单价=190.00 → 单价19 < 19.9 → 拦截",
     price_branch(19.90)),
    ("17. 价格分支·等于(10盒档 19.90)",
     "规格=10盒装, 拼单价=199.00 → 单价19.9 = 最低 → 放行(边界)",
     price_branch(19.90)),
    ("18. 价格分支·高于(10盒档 19.90)",
     "规格=10盒装, 拼单价=200.00 → 单价20 > 19.9 → 放行",
     price_branch(19.90)),
    ("19. 价格分支·低于(20盒档 17.50)",
     "规格=20盒装, 拼单价=340.00 → 单价17 < 17.5 → 拦截",
     price_branch(17.50)),
    ("20. 价格分支·等于(20盒档 17.50)",
     "规格=20盒装, 拼单价=350.00 → 单价17.5 = 最低 → 放行(边界)",
     price_branch(17.50)),
    ("21. 价格分支·高于(20盒档 17.50)",
     "规格=20盒装, 拼单价=360.00 → 单价18 > 17.5 → 放行",
     price_branch(17.50)),
    ("22. 价格分支·统一价 低于(恒22.00)",
     "规格任意(如 1盒装), 拼单价=15.00 → 单价15 < 22 → 拦截",
     price_branch(22.00, pricing_mode=1)),
    ("23. 价格分支·统一价 等于(恒22.00)",
     "规格任意(如 1盒装), 拼单价=22.00 → 单价=22 → 放行(边界)",
     price_branch(22.00, pricing_mode=1)),
    ("24. 价格分支·统一价 高于(恒22.00)",
     "规格任意(如 1盒装), 拼单价=25.00 → 单价25 > 22 → 放行",
     price_branch(22.00, pricing_mode=1)),
]

_scenario_iter = cycle(SCENARIOS)
_request_count = 0


def parse_path(path):
    """解析 URL: 返回 ('cycle', None) / ('direct', 序号) / ('invalid', None)"""
    if path == API_PATH:
        return "cycle", None
    prefix = API_PATH + "/"
    if path.startswith(prefix):
        tail = path[len(prefix):]
        if tail.isdigit():
            n = int(tail)
            if 1 <= n <= len(SCENARIOS):
                return "direct", n
    return "invalid", None


class Handler(BaseHTTPRequestHandler):
    def _dump_request(self, body, seq, name, req="", mode=""):
        print("=" * 60)
        print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {self.command} {self.path}")
        print(f"第 {seq} 个请求 → 场景: {name}（{mode}）")
        if req:
            print(f"Excel 数据要求: {req}")
        print(f"来源: {self.client_address[0]}:{self.client_address[1]}")
        print("请求头:")
        for key, value in self.headers.items():
            print(f"  {key}: {value}")
        print("请求体:")
        try:
            parsed = json.loads(body or b"{}")
            print(json.dumps(parsed, ensure_ascii=False, indent=2))
        except Exception:
            print(f"  (非合法JSON原文) {body!r}")

    def do_POST(self):
        global _request_count
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)

        try:
            payload = json.loads(body or b"{}")
        except Exception:
            status, resp = 400, make_error(400, "B002", "请求体不是合法JSON")
            self._dump_request(body, _request_count + 1, "特殊：请求体不是合法JSON", mode="固定B002")
        else:
            mode, idx = parse_path(self.path)
            _request_count += 1
            if mode == "direct":
                name, req, fn = SCENARIOS[idx - 1]
                self._dump_request(body, _request_count, name, req, mode=f"URL指定#{idx}")
                status, resp = fn(payload)
            elif mode == "cycle":
                name, req, fn = next(_scenario_iter)
                self._dump_request(body, _request_count, name, req, mode="顺序循环")
                status, resp = fn(payload)
            else:
                resp = {"statusCode": 404, "code": "B004", "data": None,
                        "success": False,
                        "message": f"不支持的路径: {self.path}（用 {API_PATH} 或 {API_PATH}/1~{len(SCENARIOS)}）",
                        "timestamp": int(time.time() * 1000)}
                status = 404
                self._dump_request(body, _request_count, "404：路径不存在", mode="invalid")

        print(f"[mock] 响应状态 -> HTTP {status}, code={resp.get('code')}, message={resp.get('message')}")
        print("响应体:")
        print(json.dumps(resp, ensure_ascii=False, indent=2))
        print("=" * 60)

        raw = json.dumps(resp, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"Mock 服务启动: http://127.0.0.1:{PORT}{API_PATH}")
    print(f"共 {len(SCENARIOS)} 种场景（1-12 规则形态，13-24 价格分支）")
    print(f"URL 用法: POST {API_PATH}        → 顺序循环（每个请求下一种，重启回场景1）")
    print(f"          POST {API_PATH}/<N>    → 直接返回第 N 个场景（N=1~{len(SCENARIOS)}，不消耗循环）")
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
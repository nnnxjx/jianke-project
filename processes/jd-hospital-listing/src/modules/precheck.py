"""「禁售 + 控价」前置检查：复用仓库级 common.service，本流程零新增接口逻辑。

为什么这样接：
- 本流程用 DrissionPage，而 common.service.banned_channel.make_preflight 依赖 Selenium
  从页面读店铺名；因此这里只复用其 *HTTP 检查* 部分（BannedChannelPreflight /
  price_precheck.check_one_product），店铺名改用 DrissionPage 读取（或入参 shopName 直给）。
- common.service 的导入做成懒加载：模块被 import 时不触发（避免无 pandas / 无仓库 src
  时直接报错），仅在真正执行前置检查时才加载，便于单元测试用桩替换。

依赖：运行时需把仓库 src 加入 sys.path，并安装 pandas（price_precheck 顶层依赖）。
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

import requests  # noqa: F401  # 仅用于明确声明运行时依赖

from rpa_sdk import log


# 京东店铺名在商家后台首页的 DOM 锚点（与 banned_channel._SHOP_SELECTORS["jd"] 一致）。
_JD_SHOP_NAME_SELECTORS = (
    ".shop-menu-accountV1__right-account-top-name",
)

# 懒加载后填充的模块级引用；被 monkeypatch 时可直接替换，无需触碰真实 common.service。
BannedChannelPreflight = None
check_one_product = None
_COMMON_LOADED = False


def _ensure_common_importable():
    """优先用流程自带的 common 副本（平台包自包含），退回仓库根 common（本地/EXE）。

    本文件在 <流程>/src/modules/precheck.py：
    - 本地副本 = <流程>/src/common/service（与本文件同级的 src 下）
    - 仓库副本 = 从本文件向上找 <仓库>/src/common/service
    """
    here = Path(__file__).resolve()
    local_service = here.parent.parent / "common" / "service"
    candidates = [local_service]
    for parent in [here, *here.parents]:
        candidate = parent / "src" / "common" / "service"
        if candidate not in candidates:
            candidates.append(candidate)
    for service_dir in candidates:
        if service_dir.is_dir():
            root = str(service_dir.parent.parent.resolve())   # .../src
            if root not in sys.path:
                sys.path.insert(0, root)
            return
    raise RuntimeError("未找到 src/common/service（流程本地副本与仓库根均不存在），无法导入公共检查模块")


def _load_common():
    """懒加载 common.service 的禁售/控价检查符号；只加载一次。"""
    global BannedChannelPreflight, check_one_product, _COMMON_LOADED
    if _COMMON_LOADED:
        return
    _ensure_common_importable()
    # 注意：banned_channel 没有 get_shared_client（那是 price_precheck 里的，且返回的
    # 是控价客户端，类型与 BannedChannelClient 不兼容）。BannedChannelPreflight 内部会
    # 自建带进程内缓存的 BannedChannelClient，这里只导入它本身即可。
    from common.service.banned_channel import BannedChannelPreflight as _B  # noqa: E402
    from common.service.price_precheck import check_one_product as _C  # noqa: E402
    BannedChannelPreflight, check_one_product = _B, _C
    _COMMON_LOADED = True


def read_jd_shop_name(page, timeout: int = 30) -> str:
    """用 DrissionPage 从已登录的京东商家后台读取店铺名。

    Selenium 版见 common.service.banned_channel.read_shop_name；本流程用 DrissionPage，
    仅复用其选择器与归一化规则。超时或读不到抛 RuntimeError（fail-closed）。
    """
    def clean(value):
        return re.sub(r"\s+", " ", (value or "").replace("\u00a0", " ")).strip()

    deadline = time.monotonic() + max(1, int(timeout))
    while time.monotonic() < deadline:
        for selector in _JD_SHOP_NAME_SELECTORS:
            try:
                element = page.ele(f"css:{selector}", timeout=1)
            except Exception:
                element = None
            if element is None:
                continue
            value = clean(getattr(element, "text", "") or "")
            if value:
                return value
        time.sleep(1)
    raise RuntimeError("登录后页面未获取到店铺名称")


def build_preflight(page, inputs, timeout: float = 600):
    """构造禁售前置检查器；precheckEnabled=false 时返回 None（跳过全部前置检查）。

    店铺名优先用入参 shopName（便于联调/测试），否则从已登录页面读取。
    """
    if not inputs.get("precheckEnabled", True):
        log.get_logger("precheck", "SYSTEM").info(
            "precheck.disabled", "前置检查已关闭（precheckEnabled=false），跳过禁售/控价", step="precheck")
        return None
    _load_common()
    shop_name = (inputs.get("shopName") or "").strip()
    if not shop_name:
        shop_name = read_jd_shop_name(page, timeout=int(timeout))
    log.get_logger("precheck", "SYSTEM").info(
        "precheck.shop_resolved", f"前置检查店铺名：{shop_name}", step="precheck", shopName=shop_name)
    return BannedChannelPreflight("jd", shop_name)


def _qty_from_spec(spec_text) -> str:
    """从规格文本提取购买数量（首个整数），如 '1盒装'->'1'、'2瓶装'->'2'。

    控价接口的「规格」列语义是购买数量（纯数字），但 Excel 的 SKU 规格列常带单位
    （'1盒装'/'2瓶装'），须抠出数字才能 float 成功、用于 单价 = 价格 / 数量 的计算。
    提取不到或提取到 0 时回退 '1'，避免 float 失败或除零导致整批被 fail-closed 拦截。
    """
    if spec_text is None:
        return "1"
    match = re.search(r"(\d+)", str(spec_text))
    if not match:
        return "1"
    value = int(match.group(1))
    return str(value) if value > 0 else "1"


def price_check_row(product: dict, shop_name: str) -> tuple[bool, str]:
    """为单个商品构造控价检查所需的行字典，并调用公共 check_one_product。

    列名对应 common.service.price_precheck.PLATFORM_CONFIG["jd"]：
    商品ID / 通用名 / 规格 / 价格（多 SKU 续列用 规格.1 / 价格.1）。

    关键：「规格」列语义是「购买数量（纯数字）」，控价用它算单价 = 价格 / 数量。
    这里取 SKU 的「规格」列（Excel E 列，常见 '1盒装'/'2瓶装' 带单位），用
    _qty_from_spec 抠出数字作为数量；不要直接传原始规格文本（如 "2瓶装"），
    否则 float 转换失败、整批被 fail-closed 拦截。
    """
    _load_common()
    skus = product.get("skus") or []
    if not skus:
        skus = [{"spec": "1", "price": product.get("price", "")}]
    row = {
        "商品ID": product.get("productId", ""),
        "通用名": product.get("drugName", ""),
    }
    for index, sku in enumerate(skus):
        suffix = "" if index == 0 else f".{index}"
        row[f"规格{suffix}"] = _qty_from_spec(sku.get("spec"))
        row[f"价格{suffix}"] = sku.get("price") or ""
    return check_one_product(row, platform="jd", shop_name=shop_name)


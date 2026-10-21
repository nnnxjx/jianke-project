"""只读 Excel 导入、京东售价换算与商品图片下载。"""
from __future__ import annotations

import json
import os
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin

import requests
from openpyxl import load_workbook
from PIL import Image
from rpa_sdk import log

# 商品详情接口：取商品基本信息、主图，以及类目查询所需的 classCode
# （响应结构 mainData.product.classCode；无 mainData 包裹时取顶层 product）
PRODUCT_API_ENV = "PRODUCT_API_BASE_URL"
DEFAULT_PRODUCT_API = "http://app-gateway-v3.internal.jianke.com/details/api/app/mainData/"
IMAGE_BASE = "https://img.tianditao.com/"
# 类目不再从 Excel 读取，统一由 price-pulse 类目接口提供（见 fetch_category_path）
ATTRIBUTE_COLUMNS = ("通用名", "剂型", "药品剂型", "商品类别", "国产/进口", "药品分类",
                     "使用剂量", "产品名称", "生产厂家", "包装形式", "是否保健食品",
                     "储存条件", "存储条件", "用法用量")
DRUG_MARKERS = ("医药", "药品", "OTC", "处方药", "中药材")
# 类目接口（price-pulse）：Excel 未填「类目一/二/三/四」时用它查询京东类目路径
CATEGORY_API_ENV = "PRICE_PULSE_BASE_URL"
DEFAULT_CATEGORY_API = "http://127.0.0.1:8000"
# 类目接口的路径模板。按 classCode 查询时常见两种形式，切换只需改这一行：
#   查询参数式（当前）: "/api/rpa/products/{productId}/platform-category"   → 再带 ?classCode=xxx
#   路径参数式        : "/api/rpa/categories/{classCode}/platform-category"
# 两个占位符都会传入，写哪种都能正确 format
CATEGORY_API_PATH = "/api/rpa/products/{productId}/platform-category"
# 类目明细日志开关：入参 logCategory 优先；也可用环境变量 CATEGORY_LOG=0 全局关闭
CATEGORY_LOG_ENV = "CATEGORY_LOG"
# TODO(业务确认): 京东商品标题上限待确认，当前沿用拼多多流程的 60 字符口径。
TITLE_MAX_LENGTH = 60


class FlowError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def optional(value):
    """Excel 由 pandas 导出时空值会落成字符串 nan。"""
    result = text(value)
    return "" if result.lower() == "nan" else result


def display_length(value):
    return sum(2 if ord(c) > 127 else 1 for c in value)


def number(value):
    try:
        result = Decimal(text(value))
        if not result.is_finite():
            raise InvalidOperation
        return result
    except InvalidOperation as exc:
        raise FlowError("INPUT_INVALID", "价格或库存不是有效数字") from exc


def money(value, field):
    amount = number(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if amount <= 0:
        raise FlowError("INPUT_INVALID", f"{field}必须大于零")
    return amount


def prices(row, pricing):
    # 表格的“价格”列即市场价；京东价来自“京东价”列或 pricing.jdPriceMultiplier。
    base = optional(row.get("价格"))
    jd = optional(row.get("京东价"))
    if not jd:
        if not base:
            raise FlowError("INPUT_INVALID", "缺少价格")
        if "jdPriceMultiplier" not in pricing:
            raise FlowError("PRICING_REQUIRED", "缺少京东价列及 pricing.jdPriceMultiplier")
        jd = number(base) * number(pricing["jdPriceMultiplier"])
    market = optional(row.get("市场价")) or base
    if not market:
        raise FlowError("INPUT_INVALID", "缺少市场价或价格")
    jd_price, market_price = money(jd, "京东价"), money(market, "市场价")
    if jd_price > market_price:
        raise FlowError("INPUT_INVALID", "京东价不得高于市场价")
    return {"jdPrice": str(jd_price), "marketPrice": str(market_price)}


_category_cache = {}


def fetch_category_path(product_id, class_code=None, platform_code="jd", session=None, base=None, verbose=None):
    """调用 price-pulse 类目接口，返回叶子类目的完整路径。

    接口契约（Apifox「查询类目」）：
        GET /api/rpa/products/{productId}/platform-category?platformCode=jd
    只需 productId 与 platformCode；服务端内部按商品的 classCode 匹配映射，
    并在响应里回带 classCode。

    class_code 由调用方从商品详情接口取来，仅用于**核对**：与响应回带的
    classCode 比对，不一致说明映射可能错乱（如精华液被映射到
    「收纳用品 > 收纳盒 > 化妆品收纳盒」），告警并继续，便于人工复核。
    商品详情未取到 classCode 时只告警、不阻断查询。

    约定：先取 isLeaf=true；无叶子则失败（不选非叶子）；多个叶子取第一条并告警。

    :param class_code: 商品详情接口返回的 classCode，仅用于核对，可为空
    :param verbose: 是否打印类目明细日志；None 时取环境变量 CATEGORY_LOG（默认开）
    """
    # 日志开关：入参优先，未指定则看环境变量（设 CATEGORY_LOG=0 可关闭）
    if verbose is None:
        verbose = os.getenv(CATEGORY_LOG_ENV, "1") != "0"
    logger = log.get_logger("category", "SYSTEM")

    # 平台编码归一化：接口对大小写与空格不敏感，本地统一后避免缓存键分裂
    platform_code = str(platform_code or "").strip().lower() or "jd"

    if not class_code:
        logger.warning("category.class_code_missing",
                       f"商品{product_id} 商品详情未返回 classCode，无法做映射核对",
                       step="category", productId=product_id)

    # 缓存键按请求维度 (productId, platformCode)，与服务端的查询口径一致
    cache_key = (str(product_id), platform_code)
    if cache_key in _category_cache:
        if verbose:
            logger.info("category.cached",
                        f"类目命中缓存: {product_id} -> {' > '.join(_category_cache[cache_key])}",
                        step="category", productId=product_id)
        return _category_cache[cache_key]

    base = base or os.getenv(CATEGORY_API_ENV) or DEFAULT_CATEGORY_API
    url = base.rstrip("/") + CATEGORY_API_PATH.format(productId=product_id, classCode=class_code)
    if verbose:
        logger.info("category.query",
                    f"类目查询 商品={product_id} classCode={class_code} 平台={platform_code} url={url}",
                    step="category", productId=product_id,
                    classCode=class_code, platformCode=platform_code, url=url)
    session = session or requests.Session()
    try:
        response = session.get(url, params={"platformCode": platform_code},
                               timeout=(5, 10))
    except requests.RequestException as exc:
        raise FlowError("UPSTREAM_ERROR", f"类目接口调用失败: {exc}") from exc

    payload = response.json() if response.content else {}
    if response.status_code != 200:
        detail = payload.get("detail") if isinstance(payload, dict) else None
        if isinstance(detail, dict):
            raise FlowError(detail.get("code") or "UPSTREAM_ERROR",
                            detail.get("message") or response.text[:200])
        raise FlowError("UPSTREAM_ERROR", f"类目接口 HTTP {response.status_code}")

    # 核对：接口回带的 classCode 应与商品详情一致，不一致说明映射可能错乱
    resp_class_code = text(payload.get("classCode"))
    if class_code and resp_class_code and resp_class_code != class_code:
        logger.warning("category.class_code_mismatch",
                       f"类目接口回带 classCode={resp_class_code} 与商品详情 classCode={class_code} 不一致，"
                       f"映射可能错乱，请人工复核所选类目",
                       step="category", productId=product_id,
                       detailClassCode=resp_class_code, productClassCode=class_code)

    candidates = payload.get("candidates") or []
    if verbose:
        logger.info("category.result",
                    f"类目返回 classCode={payload.get('classCode')} 候选数={len(candidates)}",
                    step="category", productId=product_id,
                    classCode=payload.get("classCode"), count=len(candidates))
        for order, item in enumerate(candidates, 1):
            logger.info(
                "category.candidate",
                f"  候选{order} id={item.get('platformCategoryId')} "
                f"名称={item.get('categoryName')} 层级={item.get('categoryLevel')} "
                f"路径={' > '.join(text(x) for x in (item.get('categoryPath') or []))} "
                f"叶子={item.get('isLeaf')}",
                step="category", productId=product_id, order=order,
                platformCategoryId=item.get("platformCategoryId"),
                categoryName=item.get("categoryName"),
                categoryLevel=item.get("categoryLevel"),
                isLeaf=item.get("isLeaf"))
    leaves = [item for item in candidates if item.get("isLeaf")]
    if not leaves:
        # 错误码刻意与接口的 CATEGORY_NOT_FOUND（映射有但类目 is_active=0）区分开：
        # 这里是接口已返回候选、但候选里没有 isLeaf=true 的，属于另一种情况
        raise FlowError("NO_LEAF_CATEGORY",
                        f"候选无叶子类目: 商品{product_id} classCode={payload.get('classCode')} "
                        f"候选数={len(candidates)}")
    if len(leaves) > 1:
        log.get_logger("category", "SYSTEM").warning(
            "category.multiple_leaves",
            f"多个叶子类目，取第一条: {[item.get('categoryName') for item in leaves]}",
            step="category", productId=product_id)
    path = [text(item) for item in (leaves[0].get("categoryPath") or []) if text(item)]
    if verbose:
        reason = "唯一叶子" if len(leaves) == 1 else f"多个叶子取第一条（共 {len(leaves)} 个）"
        logger.info("category.selected",
                    f"已选 id={leaves[0].get('platformCategoryId')} "
                    f"路径={' > '.join(path)}（{reason}）",
                    step="category", productId=product_id,
                    platformCategoryId=leaves[0].get("platformCategoryId"),
                    path=" > ".join(path))
    _category_cache[cache_key] = path
    return path


def read_products(inputs):
    workbook = load_workbook(inputs["excelPath"], read_only=True, data_only=True)
    try:
        sheet = workbook[inputs["sheetName"]] if inputs.get("sheetName") else workbook.active
        rows = iter(sheet.values)
        headers = [text(v) for v in next(rows)]
        if len(set(headers)) != len(headers):
            raise FlowError("INPUT_INVALID", "Excel 表头存在空列或重复列")
        selected = {text(x) for x in inputs.get("productIds", [])}
        # 简表（data.xlsx：ID/商品名称/规格/价格）没有库存列，改由入参 stock 统一提供。
        # 注意：类目不走入参，统一由 price-pulse 接口提供（见 main.py 的 category 阶段）。
        default_stock = inputs.get("stock")
        result, seen, skipped = [], set(), set()
        for index, values in enumerate(rows, 2):
            row = dict(zip(headers, values))
            if not any(text(v) for v in values):
                continue
            product_id = text(row.get("商品ID") or row.get("ID") or row.get("id"))
            if selected and product_id not in selected:
                continue
            if not product_id:
                raise FlowError("INPUT_INVALID", f"第 {index} 行商品 ID 缺失")
            # 「结果」列已有值说明该行处理过（上次可能中断后重跑），跳过避免重复上架
            if optional(row.get("结果")):
                skipped.add(product_id)
                log.get_logger("excel", "SYSTEM").warning(
                    "excel.skip_result",
                    f"第 {index} 行已有结果，跳过（如需重跑请清空该行「结果」）",
                    step="excel", productId=product_id, row=index)
                continue
            if product_id in seen:
                if not inputs.get("skipDuplicates"):
                    raise FlowError("INPUT_INVALID", f"第 {index} 行商品 ID {product_id} 重复，可设置 skipDuplicates=true 跳过重复行")
                log.get_logger("excel", "SYSTEM").warning("excel.duplicate", "跳过重复商品 ID", step="excel", productId=product_id, row=index)
                continue
            seen.add(product_id)
            # 类目统一由流程内调用 price-pulse 类目接口获取（见 main.py 的 category 阶段）。
            # 刻意不做 Excel 类目列 / 入参 categories 的兜底：
            # 接口查不到时直接失败，由外层把原因写入「结果」列，
            # 避免拿着可能过期的本地类目去上架。
            categories = []
            # 完整表（data/jd.xlsx）没有商品名称列，标题为可选；缺省不改写页面标题。
            name = optional(row.get("商品名称"))
            product_spec = optional(row.get("商品规格")) or optional(row.get("规格"))
            # 同时存在商品规格与规格列时，规格列才是销售规格值；简表没有销售规格。
            sale_spec = optional(row.get("规格")) if "商品规格" in headers else ""
            title = optional(row.get("商品标题") or row.get("标题")) or name
            if title and display_length(title) > TITLE_MAX_LENGTH:
                raise FlowError("INPUT_INVALID", f"第 {index} 行标题超过 {TITLE_MAX_LENGTH} 字符")
            stock_value = row.get("库存")
            if not optional(stock_value):
                if default_stock is None:
                    raise FlowError("INPUT_INVALID", f"第 {index} 行缺少库存，且未提供 stock 入参")
                stock_value = default_stock
            stock = number(stock_value)
            if stock < 0 or stock != stock.to_integral_value():
                raise FlowError("INPUT_INVALID", f"第 {index} 行库存须为非负整数")
            result.append({"row": index, "productId": product_id, "title": title,
                           "categories": categories, "productSpec": product_spec, "spec": sale_spec,
                           "approvalNo": optional(row.get("批准文号")),
                           "stock": str(int(stock)),
                           "skuCode": optional(row.get("商家sku") or row.get("商家商品编号")) or product_id,
                           "brand": optional(row.get("品牌")) or text(inputs.get("brand")),
                           "attributes": {key: optional(row.get(key)) for key in ATTRIBUTE_COLUMNS if optional(row.get(key))},
                           **prices(row, inputs.get("pricing", {}))})
        if selected - (seen | skipped):
            raise FlowError("INPUT_INVALID", "指定的商品 ID 未全部出现在 Excel 中")
        if not result:
            raise FlowError("INPUT_INVALID", "Excel 无可处理商品")
        limit = inputs.get("limit", len(result))
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise FlowError("INPUT_INVALID", "limit 须为正整数")
        return result[:limit]
    finally:
        workbook.close()


def image_urls(data):
    payload = data.get("mainData", data)
    if not isinstance(payload, dict) or not isinstance(payload.get("product"), dict):
        raise FlowError("PRODUCT_DATA_INVALID", "商品接口缺少 product")
    product = payload["product"]
    if product.get("drug") or product.get("isRX") or product.get("isOTC"):
        raise FlowError("NON_DRUG_REQUIRED", "商品接口标记为药品")
    urls = []
    for item in payload.get("images", []):
        if item.get("imageUsage") in (3, 4, 5):
            continue
        value = text(item.get("smaImageUrl") or item.get("imageUrl"))
        if not value:
            continue
        url = value if value.startswith(("http://", "https://")) else urljoin(IMAGE_BASE, value)
        url = url.replace("img750", "img800")
        if url not in urls:
            urls.append(url)
    if not urls:
        raise FlowError("PRODUCT_DATA_INVALID", "商品接口没有可用主图")
    return product, urls[:10]


def extract_form_fields(product):
    """从商品详情 product 对象提取「商品基本信息」页所需字段。

    字段映射（京东非药商品编辑页）：
      标题     ← productName（缺失退回 commonTitle）
      品牌     ← brandName
      型号     ← packingProduct（如"30克/支"），退回 packing
      资质     ← approvalNumber，退回 standards（执行标准）
      用法     ← dosage
      适用对象 ← productUseCrowd（接口可能为空，空则该属性留给人工）
    """
    title = text(product.get("productName")) or text(product.get("commonTitle"))
    # 京东标题有长度上限，超长按展示宽度逐字截断
    while title and display_length(title) > TITLE_MAX_LENGTH:
        title = title[:-1]
    return {
        "title": title,
        "brand": text(product.get("brandName")),
        "model": text(product.get("packingProduct")) or text(product.get("packing")),
        "qualification": text(product.get("approvalNumber")) or text(product.get("standards")),
        "usage": text(product.get("dosage")),
        "usageCrowd": text(product.get("productUseCrowd")),
        "formulation": text(product.get("formulation")),
        "manufacturer": text(product.get("manufacturer")),
        "storage": text(product.get("storage")),
        "summary": text(product.get("introductionSummary")),
        "unit": text(product.get("unit")),
    }


def fetch_product(product_id, directory, session=None, base=None):
    session = session or requests.Session()
    base = base or os.getenv(PRODUCT_API_ENV) or DEFAULT_PRODUCT_API
    response = session.get(base + str(product_id), timeout=(10, 30))
    response.raise_for_status()
    product, urls = image_urls(response.json())
    fields = extract_form_fields(product)
    product["formFields"] = fields
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    # 持久化基本信息：中断恢复或人工核对时可直接查看，无需重复调接口
    (directory / "form-fields.json").write_text(
        json.dumps(fields, ensure_ascii=False, indent=2), encoding="utf-8")
    files = []
    for index, url in enumerate(urls):
        with session.get(url, timeout=(10, 30), stream=True) as image_response:
            image_response.raise_for_status()
            chunks = bytearray()
            for chunk in image_response.iter_content(65536):
                chunks.extend(chunk)
                if len(chunks) > 3 * 1024 * 1024:
                    raise FlowError("IMAGE_INVALID", "主图超过 3MB")
        try:
            with Image.open(BytesIO(chunks)) as picture:
                width, height = picture.size
                extension = {"JPEG": "jpg", "PNG": "png"}.get(picture.format)
                picture.verify()
            if not extension or min(width, height) <= 480 or min(abs(width / height - 1), abs(width / height - .75)) > .015:
                raise ValueError("图片格式、尺寸或比例不满足页面要求")
        except Exception as exc:
            raise FlowError("IMAGE_INVALID", "主图须为 JPEG/PNG、宽高大于480、比例1:1或3:4") from exc
        path = directory / f"{index + 1:02d}.{extension}"
        path.write_bytes(chunks)
        files.append(str(path.resolve()))
    return product, files


def format_result(item):
    """单个商品的处理结果 → 写入「结果」列的文案。

    原则：有问题就写问题。除了状态，还要把「哪些字段没填上、为什么」
    写进单元格——只给个固定状态（如「已填写，待提交」）的话，
    出错的字段在 Excel 里根本看不出来，只能去翻日志。
    """
    status = item.get("status")
    code, message = item.get("errorCode") or "", item.get("message") or ""
    skipped = item.get("skipped") or []
    # 页面没有的字段（如本类目不出现的批准文号/产品规格/发货地）属预期缺失，
    # 不算填写失败，从「未填」摘要里剔除，避免误导；详细原因见运行时 WARNING 日志。
    skipped = [s for s in skipped
               if not str(s).rstrip().endswith("(页面无此字段)")]

    # 未填字段的原因摘要：限长，避免单元格里塞一篇作文
    if skipped:
        detail = "、".join(str(s) for s in skipped)
        if len(detail) > 120:
            detail = detail[:117] + "..."
        pending = f"未填[{detail}]"
    else:
        pending = ""

    if status == "SUCCEEDED":
        # 提交动作不同，结果含义完全不同：草稿 ≠ 上架成功。
        # 之前固定写「上架成功」，draft 模式下是错的。
        base = {"draft": "已保存草稿", "noList": "已提交待上架",
                "list": "上架成功"}.get(item.get("submitAction") or "list", "提交成功")
        return f"{base};{pending}" if pending else base
    if status == "SKIPPED":
        return "已上架，跳过"
    if status == "PREPARED":
        return f"已填写，待提交;{pending}" if pending else "已填写，待提交"
    if status == "VALIDATED":
        return "输入校验通过"
    if status == "SUBMIT_UNKNOWN":
        head = f"待人工核对,{code}: {message}".strip(": ")
        return f"{head};{pending}" if pending else head
    detail = f"{code}: {message}".strip(": ")
    head = f"失败,{detail}" if detail else "失败"
    return f"{head};{pending}" if pending else head


def write_results(excel_path, sheet_name, items):
    """把每个商品的处理结果写回 Excel 已有的「结果」列。

    「结果」列必须已存在（表头含"结果"），否则只告警、不新增列。
    写入失败不影响主流程结果（Excel 可能被占用或只读），仅记录告警。
    """
    logger = log.get_logger("excel", "SYSTEM")
    if not items:
        return False
    try:
        workbook = load_workbook(excel_path)
    except Exception as exc:
        logger.warning("excel.write_failed", f"打开 Excel 失败，结果未写回: {exc}", step="result")
        return False
    try:
        sheet = workbook[sheet_name] if sheet_name and sheet_name in workbook.sheetnames else workbook.active
        headers = [text(cell.value) for cell in sheet[1]]
        if "结果" not in headers:
            logger.warning("excel.no_result_column", "Excel 表头缺少「结果」列，未写回", step="result")
            return False
        column = headers.index("结果") + 1
        for item in items:
            sheet.cell(row=item["row"], column=column, value=format_result(item))
        workbook.save(excel_path)
        return True
    except Exception as exc:
        logger.warning("excel.write_failed", f"结果写回失败: {exc}", step="result")
        return False
    finally:
        workbook.close()

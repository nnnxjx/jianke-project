"""只读 Excel 导入、字段映射、固定格式标题拼装与结果写回。

Excel 列（本流程专用，见 README / DESIGN）：
  id/商品ID(必填) / 品牌 / 商品名称或药品名称(必填) / 商品规格(商品级，用于标题/控价)
  / 成本价(必填,单卡面值，缺省用第 1 组价格)
  / 规格 + 价格 + 库存 + 商家sku（第 1 组 SKU；.1 / .2 为第 2、3 组，最多 3 组）
  / 白底图 / JFS / 详情图（可选覆盖） / 结果（写回列，须已存在）
  兼容旧表头：无「商品规格」时「规格」列即商品级规格；无「规格.1/.2」时按单 SKU 处理。
  图片默认按商品ID调接口获取（mainData.product.productImageUrl / productImageList）；
  白底图(本地路径) / JFS(链接) / 详情图(分号分隔) 仅作可选覆盖。
"""
from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from openpyxl import load_workbook
from rpa_sdk import log

# 固定格式标题：红字 + 药品名称(中间) + 规格 + 红字
TITLE_PREFIX = "【付款后联系客服】"
TITLE_SUFFIX = "挂号诊疗拿药预约服务"

# 固定类目路径（末级为「其他便民预约核销卡」）
DEFAULT_CATEGORY_PATH = ["医药", "药品卡药品", "便民预约核销卡", "其他便民预约核销卡"]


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
    result = text(value)
    return "" if result.lower() == "nan" else result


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
    return str(amount)


def quantity(spec_text):
    """从 SKU 规格（语义为购买数量）里抠出首个正整数：'1'->1、'3盒'->3、'2瓶装'->2。"""
    match = re.search(r"(\d+)", text(spec_text))
    value = int(match.group(1)) if match else 1
    return value if value > 0 else 1


def build_title(product):
    """固定格式标题：红字（前后缀不可改）+ 品牌 + 药品名称 + 规格 + 红字。

    示例：【付款后联系客服】美扶 伊曲康唑胶囊 0.1g*14粒 挂号诊疗拿药预约服务
    品牌/药品名称/规格用空格分隔；品牌或规格为空时自动省略，避免出现多余空格。
    """
    brand = (product.get("brand") or "").strip()
    drug = (product.get("drugName") or "").strip()
    spec = (product.get("spec") or "").strip()
    if not drug:
        raise FlowError("INPUT_INVALID", "缺少药品名称，无法拼装标题")
    middle = " ".join(x for x in (brand, drug, spec) if x)
    return f"{TITLE_PREFIX}{middle} {TITLE_SUFFIX}".strip()


def read_products(inputs):
    workbook = load_workbook(inputs["excelPath"], read_only=True, data_only=True)
    try:
        sheet = workbook[inputs["sheetName"]] if inputs.get("sheetName") else workbook.active
        rows = iter(sheet.values)
        headers = [text(v) for v in next(rows)]
        if len(set(headers)) != len(headers):
            raise FlowError("INPUT_INVALID", "Excel 表头存在空列或重复列")
        selected = {text(x) for x in inputs.get("productIds", [])}
        result, seen, skipped = [], set(), set()
        base_dir = Path(inputs["excelPath"]).resolve().parent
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
                    "excel.skip_result", f"第 {index} 行已有结果，跳过", step="excel",
                    productId=product_id, row=index)
                continue
            if product_id in seen:
                if not inputs.get("skipDuplicates"):
                    raise FlowError("INPUT_INVALID", f"第 {index} 行商品 ID {product_id} 重复")
                log.get_logger("excel", "SYSTEM").warning("excel.duplicate", "跳过重复商品 ID",
                                                         step="excel", productId=product_id, row=index)
                continue
            seen.add(product_id)
            drug_name = optional(row.get("药品名称") or row.get("商品名称"))
            if not drug_name:
                raise FlowError("INPUT_INVALID", f"第 {index} 行缺少药品名称/商品名称")
            # 商品级规格：新表头「商品规格」(如 0.3g*50片) 用于标题与控价；
            # 旧表头没有该列时回退「规格」列（其值同样是商品级规格）。
            spec = optional(row.get("商品规格")) or optional(row.get("规格"))
            skus = []
            # SKU 组：规格/价格/库存/商家sku（「规格」为第1组，.1/.2 为第2、3组）。
            groups = []
            for suffix in ("", ".1", ".2"):
                sku_spec = optional(row.get(f"规格{suffix}"))
                if sku_spec:
                    groups.append({
                        "suffix": suffix,
                        "label": f"规格{suffix}" if suffix else "规格",
                        "spec": sku_spec,
                        "price": optional(row.get(f"价格{suffix}")),
                        "stock": row.get(f"库存{suffix}"),
                    })

            # 基准单价 = 第一组价格 ÷ 第一组数量；第一组没价格则无法推算后续组。
            unit_price = None
            if groups and groups[0]["price"]:
                unit_price = number(groups[0]["price"]) / Decimal(quantity(groups[0]["spec"]))

            for group in groups:
                label, group_spec = group["label"], group["spec"]
                price_raw, stock_raw = group["price"], group["stock"]
                # 表格有价格直接用；只有空值时才按「基准单价 × 本组数量」自动计算。
                if not price_raw and unit_price is not None:
                    price_raw = str((unit_price * Decimal(quantity(group_spec))).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP))
                    log.get_logger("excel", "SYSTEM").info(
                        "excel.price_derived", f"第 {index} 行 {label} 价格缺省，按单价×数量自动计算",
                        step="excel", row=index, sku=label, price=price_raw)
                if not price_raw:
                    raise FlowError("INPUT_INVALID",
                                    f"第 {index} 行 {label} 缺少价格，且第一组无价格可推算单价")
                # 库存表格有值用表格的，空值继承第一组。
                if not optional(stock_raw) and skus:
                    stock_raw = skus[0]["stock"]
                    log.get_logger("excel", "SYSTEM").warning(
                        "excel.stock_inherited", f"第 {index} 行 {label} 缺库存，继承第一组",
                        step="excel", row=index, sku=label, stock=stock_raw)
                if not optional(stock_raw):
                    raise FlowError("INPUT_INVALID", f"第 {index} 行 {label} 缺少库存")
                sku_stock = number(stock_raw)
                if sku_stock < 0 or sku_stock != sku_stock.to_integral_value():
                    raise FlowError("INPUT_INVALID", f"第 {index} 行 {label} 库存须为非负整数")
                skus.append({
                    "spec": group_spec,
                    "price": money(price_raw, "价格"),
                    "stock": str(int(sku_stock)),
                    "skuCode": (optional(row.get(f"商家sku{group['suffix']}"))
                                or optional(row.get(f"商家SKU{group['suffix']}")) or product_id),
                })
            if not skus:
                # 旧格式兜底：没有「规格」组时，用整行的 价格/库存 作为唯一 SKU。
                price_raw = optional(row.get("价格"))
                if not price_raw:
                    raise FlowError("INPUT_INVALID", f"第 {index} 行缺少价格")
                stock_raw = row.get("库存")
                if not optional(stock_raw):
                    raise FlowError("INPUT_INVALID", f"第 {index} 行缺少库存")
                stock = number(stock_raw)
                if stock < 0 or stock != stock.to_integral_value():
                    raise FlowError("INPUT_INVALID", f"第 {index} 行库存须为非负整数")
                skus.append({
                    "spec": spec or "1",
                    "price": money(price_raw, "价格"),
                    "stock": str(int(stock)),
                    "skuCode": (optional(row.get("商家SKU") or row.get("商家sku")
                                         or row.get("商家商品编号")) or product_id),
                })
            first = skus[0]
            white_bg = optional(row.get("白底图"))
            detail = optional(row.get("详情图"))
            # 单卡面值（成本价）缺省时用第 1 组价格兜底（核销卡面值通常≈售价），无需告警。
            cost = optional(row.get("成本价")) or first["price"]
            result.append({
                "row": index,
                "productId": product_id,
                "drugName": drug_name,
                "spec": spec,
                "brand": optional(row.get("品牌")) or text(inputs.get("brand")),
                "costPrice": money(cost, "成本价"),
                "price": first["price"],
                "stock": first["stock"],
                "skuCode": first["skuCode"],
                "skus": skus,
                "whiteBgPath": str((base_dir / white_bg).resolve()) if white_bg else "",
                "jfs": optional(row.get("JFS")),
                "detailImages": [d.strip() for d in detail.split(";") if d.strip()] if detail else [],
                "title": "",
            })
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


def format_result(item):
    """单个商品的处理结果 → 写入「结果」列的文案。"""
    status = item.get("status")
    code, message = item.get("errorCode") or "", item.get("message") or ""
    skipped = item.get("skipped") or []
    skipped = [s for s in skipped if not str(s).rstrip().endswith("(页面无此字段)")]
    if skipped:
        detail = "、".join(str(s) for s in skipped)
        if len(detail) > 120:
            detail = detail[:117] + "..."
        pending = f"未填[{detail}]"
    else:
        pending = ""

    if status == "SUCCEEDED":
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
    if status == "BLOCKED":
        # 禁售 / 控价前置检查未通过：直接写接口返回的拦截原因，不套"失败"前缀。
        return message or "前置检查未通过"
    detail = f"{code}: {message}".strip(": ")
    head = f"失败,{detail}" if detail else "失败"
    return f"{head};{pending}" if pending else head


def write_results(excel_path, sheet_name, items):
    """把每个商品的处理结果写回 Excel 已有的「结果」列。"""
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

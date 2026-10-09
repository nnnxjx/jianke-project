"""只读 Excel 导入、明确售价换算与健客图片下载。"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin

import requests
from openpyxl import load_workbook
from PIL import Image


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


def number(value, *, location="输入"):
    try:
        result = Decimal(text(value))
        if not result.is_finite():
            raise InvalidOperation
        return result
    except InvalidOperation as exc:
        raise FlowError("EXCEL_DATA", f"{location}必须是有效数字，当前值={text(value) or '空'}") from exc


def prices(row, *, sheet_name, excel_path, row_number):
    column = "价格"
    if column not in row:
        raise FlowError("EXCEL_FORMAT", f"Excel格式错误：文件={excel_path}，工作表={sheet_name}，缺少字段：价格；请在表头增加该列")
    location = f"Excel文件={excel_path}，工作表={sheet_name}，第{row_number}行，字段=价格"
    amount = number(row.get(column), location=location).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if amount <= 0:
        raise FlowError("EXCEL_DATA", f"{location}必须大于0，当前值={text(row.get(column)) or '空'}")
    return {"groupPrice": str(amount), "singlePrice": str((amount + Decimal("5")).quantize(Decimal("0.01"))), "referencePrice": ""}


def read_products(inputs):
    workbook = load_workbook(inputs["excelPath"], read_only=True, data_only=True)
    try:
        requested_sheet = text(inputs.get("sheetName"))
        if requested_sheet and requested_sheet in workbook.sheetnames:
            sheet = workbook[requested_sheet]
        else:
            non_empty = [candidate for candidate in workbook.worksheets if candidate.max_row and candidate.max_column]
            if not non_empty:
                raise FlowError("EXCEL_FORMAT", f"Excel格式错误：文件={inputs['excelPath']}没有可用工作表")
            sheet = non_empty[0]
        rows = iter(sheet.values)
        try:
            headers = [text(v) for v in next(rows)]
        except StopIteration as exc:
            raise FlowError("EXCEL_FORMAT", f"Excel格式错误：文件={inputs['excelPath']}，工作表={sheet.title}没有表头") from exc
        if "" in headers or len(set(headers)) != len(headers):
            raise FlowError("EXCEL_FORMAT", f"Excel格式错误：文件={inputs['excelPath']}，工作表={sheet.title}表头存在空列或重复列")
        aliases = {"ID": "id", "产品ID": "id", "商品ID": "id"}
        headers = [aliases.get(header, header) for header in headers]
        required_headers = ("id", "价格")
        missing_headers = [name for name in required_headers if name not in headers]
        if missing_headers:
            raise FlowError(
                "EXCEL_FORMAT",
                f"Excel格式错误：文件={inputs['excelPath']}，工作表={sheet.title}，缺少字段：{'、'.join(missing_headers)}；请在第一行表头增加这些列",
            )
        selected = {text(x) for x in inputs.get("productIds", [])}
        result = []
        for index, values in enumerate(rows, 2):
            row = dict(zip(headers, values))
            if not any(text(v) for v in values):
                continue
            product_id = text(row.get("id"))
            if selected and product_id not in selected:
                continue
            if not product_id.isdigit():
                raise FlowError("EXCEL_DATA", f"Excel文件={inputs['excelPath']}，工作表={sheet.title}，第{index}行ID必须是数字")
            name = text(row.get("商品名称"))
            spec = text(row.get("规格"))
            # The two-column source gets title/spec from the detail API later.
            title = text(row.get("商品标题")) or f"{name} {spec}".strip() or product_id
            stock = number(row.get("库存", 10), location=f"Excel文件={inputs['excelPath']}，工作表={sheet.title}，第{index}行，字段=库存")
            if stock < 0 or stock != stock.to_integral_value():
                raise FlowError("EXCEL_DATA", f"Excel文件={inputs['excelPath']}，工作表={sheet.title}，第{index}行库存须为非负整数")
            result.append({"row": index, "productId": product_id, "title": title,
                           "searchName": text(row.get("通用名")) or name,
                           "stock": str(int(stock)), "spec": spec,
                           "skuCode": text(row.get("规格编码") or row.get("商家商品编号")) or product_id,
                           "brand": text(row.get("品牌")) or text(inputs.get("brand")),
                           **prices(row, sheet_name=sheet.title, excel_path=inputs["excelPath"], row_number=index)})
        selected_ids = {text(item["productId"]) for item in result}
        if selected - selected_ids:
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
        if item.get("isAppDisplay") == 1 or item.get("imageUsage") in (3, 4, 5):
            continue
        value = text(item.get("imageUrl"))
        if not value:
            continue
        url = value if value.startswith(("http://", "https://")) else urljoin("https://img.tianditao.com/", value) + "?x-oss-process=style/img800"
        if url not in urls:
            urls.append(url)
    if not urls:
        raise FlowError("PRODUCT_DATA_INVALID", "商品接口没有可用轮播图")
    return product, urls[:10]


def fetch_product(product_id, directory, session=None):
    session = session or requests.Session()
    response = session.get("http://app-gateway-v3.internal.jianke.com/details/api/app/mainData/" + product_id, timeout=(10, 30))
    response.raise_for_status()
    product, urls = image_urls(response.json())
    if text(product.get("productCode")) != product_id:
        raise FlowError("PRODUCT_DATA_INVALID", "接口商品 ID 不匹配")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    files = []
    for index, url in enumerate(urls):
        with session.get(url, timeout=(10, 30), stream=True) as image_response:
            image_response.raise_for_status()
            chunks = bytearray()
            for chunk in image_response.iter_content(65536):
                chunks.extend(chunk)
                if len(chunks) > 3 * 1024 * 1024:
                    raise FlowError("IMAGE_INVALID", "轮播图片超过 3MB")
        try:
            with Image.open(BytesIO(chunks)) as picture:
                width, height = picture.size
                extension = {"JPEG": "jpg", "PNG": "png"}.get(picture.format)
                picture.verify()
            if not extension or min(width, height) <= 480 or min(abs(width / height - 1), abs(width / height - .75)) > .015:
                raise ValueError("图片格式、尺寸或比例不满足页面要求")
        except Exception as exc:
            raise FlowError("IMAGE_INVALID", "轮播图须为 JPEG/PNG、宽高大于480、比例1:1或3:4") from exc
        path = directory / f"{index + 1:02d}.{extension}"
        path.write_bytes(chunks)
        files.append(str(path.resolve()))
    return product, files

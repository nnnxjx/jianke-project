from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import Workbook

from modules.catalog import FlowError, build_title, read_products

COLUMNS = ["商品ID", "品牌", "药品名称", "规格", "成本价", "价格", "库存",
           "商家SKU", "白底图", "JFS", "详情图", "结果"]


def _make_xlsx(path: Path, rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(COLUMNS)
    for row in rows:
        ws.append(row)
    wb.save(path)


def test_read_products(tmp_path):
    xlsx = tmp_path / "data.xlsx"
    _make_xlsx(xlsx, [["P123", "某品牌", "美扶 伊曲康唑胶囊", "0.1g*14粒",
                       "9.9", "19.9", "100", "SKU1", "", "", "", ""]])
    products = read_products({"excelPath": str(xlsx), "sheetName": "Sheet1"})
    assert len(products) == 1
    p = products[0]
    assert p["productId"] == "P123"
    assert p["costPrice"] == "9.90"
    assert p["price"] == "19.90"
    assert p["stock"] == "100"
    assert p["skuCode"] == "SKU1"


def test_build_title():
    title = build_title({"brand": "美扶", "drugName": "伊曲康唑胶囊", "spec": "0.1g*14粒"})
    assert title == "【付款后联系客服】美扶 伊曲康唑胶囊 0.1g*14粒 挂号诊疗拿药预约服务"


def test_build_title_without_brand():
    # 无品牌时不产生多余空格，自动省略品牌段。
    title = build_title({"drugName": "伊曲康唑胶囊", "spec": "0.1g*14粒"})
    assert title == "【付款后联系客服】伊曲康唑胶囊 0.1g*14粒 挂号诊疗拿药预约服务"


def test_missing_drug_name(tmp_path):
    xlsx = tmp_path / "data.xlsx"
    _make_xlsx(xlsx, [["P1", "", "", "", "9.9", "19.9", "10", "", "", "", "", ""]])
    with pytest.raises(FlowError):
        read_products({"excelPath": str(xlsx), "sheetName": "Sheet1"})


def test_cost_price_fallback(tmp_path):
    # 缺「成本价」时用「价格」兜底作为单卡面值（核销卡面值通常≈售价）。
    xlsx = tmp_path / "data.xlsx"
    _make_xlsx(xlsx, [["P1", "", "某药", "", "", "19.9", "10", "", "", "", "", ""]])
    products = read_products({"excelPath": str(xlsx), "sheetName": "Sheet1"})
    assert len(products) == 1
    assert products[0]["costPrice"] == "19.90"
    assert products[0]["price"] == "19.90"


def test_drug_name_and_id_alias(tmp_path):
    # 兼容真实导出表头：id + 商品名称（而非 商品ID/药品名称）。
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["id", "商品名称", "规格", "价格", "库存", "结果"])
    ws.append(["870245", "奥卡西平片", "0.3g", "150", "1938", ""])
    xlsx = tmp_path / "data.xlsx"
    wb.save(xlsx)
    products = read_products({"excelPath": str(xlsx), "sheetName": "Sheet1"})
    assert len(products) == 1
    assert products[0]["productId"] == "870245"
    assert products[0]["drugName"] == "奥卡西平片"


MULTI_HEADERS = ["id", "品牌", "商品名称", "商品规格", "规格", "价格", "库存", "商家sku",
                 "规格.1", "价格.1", "库存.1", "商家sku.1", "结果"]


def test_multi_sku_new_headers(tmp_path):
    # 新表头：商品规格=商品级规格（标题/控价），规格(+.1/.2) 为最多 3 组 SKU。
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(MULTI_HEADERS)
    ws.append(["870245", "曲莱", "奥卡西平片(曲莱)", "0.3g*50片", "1", "150", "1938", "870245",
               "3盒", "400", "50", "870245-3", ""])
    xlsx = tmp_path / "multi.xlsx"
    wb.save(xlsx)
    product = read_products({"excelPath": str(xlsx), "sheetName": "Sheet1"})[0]
    assert product["spec"] == "0.3g*50片"
    assert product["costPrice"] == "150.00"
    assert product["price"] == "150.00"
    assert product["stock"] == "1938"
    assert product["skuCode"] == "870245"
    assert [s["spec"] for s in product["skus"]] == ["1", "3盒"]
    assert product["skus"][1]["price"] == "400.00"
    assert product["skus"][1]["stock"] == "50"
    assert product["skus"][1]["skuCode"] == "870245-3"


def test_multi_sku_missing_group_price_derived(tmp_path):
    # 规格.1 有值但价格.1/库存.1 空 → 价格按单价×数量自动算，库存继承第一组。
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(MULTI_HEADERS)
    ws.append(["870245", "曲莱", "奥卡西平片(曲莱)", "0.3g*50片", "1", "150", "1938", "870245",
               "3盒", "", "", "", ""])
    xlsx = tmp_path / "multi.xlsx"
    wb.save(xlsx)
    product = read_products({"excelPath": str(xlsx), "sheetName": "Sheet1"})[0]
    assert product["skus"][1]["price"] == "450.00"  # 150÷1×3
    assert product["skus"][1]["stock"] == "1938"


def test_multi_sku_uses_sheet_price_when_present(tmp_path):
    # 表格填了价格.1 → 优先用表格值，不按单价×数量覆盖。
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(MULTI_HEADERS)
    ws.append(["870245", "曲莱", "奥卡西平片(曲莱)", "0.3g*50片", "1", "150", "1938", "870245",
               "3盒", "400", "50", "870245-3", ""])
    xlsx = tmp_path / "multi.xlsx"
    wb.save(xlsx)
    product = read_products({"excelPath": str(xlsx), "sheetName": "Sheet1"})[0]
    assert product["skus"][1]["price"] == "400.00"


def test_multi_sku_all_missing_price_still_fails(tmp_path):
    # 第一组也没价格 → 无基准单价可推算，仍明确报错。
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(MULTI_HEADERS)
    ws.append(["870245", "曲莱", "奥卡西平片(曲莱)", "0.3g*50片", "1", "", "1938", "870245",
               "3盒", "", "", "", ""])
    xlsx = tmp_path / "multi.xlsx"
    wb.save(xlsx)
    with pytest.raises(FlowError):
        read_products({"excelPath": str(xlsx), "sheetName": "Sheet1"})

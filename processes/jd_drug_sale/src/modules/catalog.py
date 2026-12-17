# -*- coding: utf-8 -*-
"""Excel 读写与规格解析（与 src/jd_health_create 的列口径一致）。

列口径：
  规格 / 价格 / 库存 / 商家sku 为第一组，第二组起是 规格.1 / 价格.1 …（后缀递增）。
  最大组号由列名后缀探测得到，传给 get_specs 逐个解析。
"""
from __future__ import annotations

from os import replace
from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd


class FlowError(Exception):
    """流程错误：code 写进 Excel「结果」列，便于批量跑完统一看。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


SPEC_FIELDS = ("规格", "价格", "库存", "商家sku")


def read_rows(path: str) -> pd.DataFrame:
    return pd.read_excel(path, dtype=str, header=0)


def max_spec_num(df: pd.DataFrame) -> int:
    """探测最大规格组号（列名后缀 .1/.2 …），第一组无后缀。"""
    biggest = 0
    for column in df.columns:
        if "." not in str(column):
            continue
        parts = str(column).split(".")
        if len(parts) == 2 and parts[0] in SPEC_FIELDS and parts[1].isdigit():
            biggest = max(biggest, int(parts[1]))
    return biggest


def get_specs(row, max_num: int) -> list[dict]:
    """解析每组的 规格/价格/库存/商家sku，整组都为空则不算一组。"""
    specs = []
    for number in range(max_num + 1):
        suffix = "" if number == 0 else f".{number}"
        data = {field: row.get(field + suffix) for field in SPEC_FIELDS}
        if any(pd.notna(value) and str(value).strip() not in ("", "nan")
               for value in data.values()):
            specs.append(data)
    return specs


def write_results(path: str, df: pd.DataFrame) -> None:
    """写完临时工作簿再替换原表，保留上一次完整写回。"""
    with NamedTemporaryFile(dir=Path(path).parent, suffix=".tmp.xlsx", delete_on_close=False) as temporary:
        df.to_excel(temporary, index=False)
        temporary.close()
        replace(temporary.name, path)

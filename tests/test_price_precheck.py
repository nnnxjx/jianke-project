# -*- coding: utf-8 -*-
import os

import pandas as pd
import sys

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from common.service.price_precheck import run_price_check


def test_price_precheck():
    excel_path = os.path.join(os.path.dirname(__file__), "..", "data", "pdd.xlsx")

    # 调试：看看Excel里有什么列
    df = pd.read_excel(excel_path, dtype=str)
    print("所有列名:", df.columns.tolist())
    print("第1行数据:", df.iloc[0].to_dict())

    df, pass_list = run_price_check(
        excel_path=excel_path,
        current_platform="pdd",
        shop_name="启石大药房旗舰店123"
    )
    print(f"\n合格商品索引: {pass_list}")
    assert len(pass_list) > 0

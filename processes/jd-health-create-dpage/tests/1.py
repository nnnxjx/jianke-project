from DrissionPage import ChromiumPage, ChromiumOptions
import os

# 账号A，独立文件夹+独立端口
opt_a = ChromiumOptions().new_env()
path_a = r"C:\Users\hwj\AppData\Local\Chromium\rpa_jd_acc01"
os.makedirs(path_a, exist_ok=True)
opt_a.set_user_data_path(path_a)
opt_a.set_local_port(9222)
page_a = ChromiumPage(opt_a)
page_a.get("https://shop.jd.com/")

# 账号B，全新空白文件夹、全新端口！
opt_b = ChromiumOptions().new_env()
path_b = r"C:\Users\hwj\AppData\Local\Chromium\rpa_jd_acc02"
os.makedirs(path_b, exist_ok=True)
opt_b.set_user_data_path(path_b)
opt_b.set_local_port(9223)
page_b = ChromiumPage(opt_b)
page_b.get("https://shop.jd.com/")
# -*- coding: utf-8 -*-
# @Time   : 2026/11/20 18:12
# @Author : Hwj
# @Notice :

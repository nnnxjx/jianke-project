# -*- coding: utf-8 -*-
"""
简化版调试脚本 - 用于检查页面结构
"""
import sys
import os

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)

import time
from selenium.webdriver.common.by import By
from common.utils.driver import undriver_detection

def debug_page_structure():
    """调试页面结构"""
    print("="*80)
    print("拼多多分类页面结构调试")
    print("="*80)

    # 启动浏览器
    print("\n启动浏览器...")
    browser = undriver_detection()
    print("✓ 浏览器启动成功")

    # 打开页面
    print("\n打开拼多多分类页面...")
    browser.get("https://mms.pinduoduo.com/goods/category?msfrom=mms_sidenav")

    # 等待页面加载
    time.sleep(5)

    print(f"\n当前URL: {browser.current_url}")
    print(f"页面标题: {browser.title}")

    # 检查各种可能的元素
    print("\n检查页面元素:")

    elements_to_check = [
        ('//div[@id="__next"]', '__next容器'),
        ('//div[@class="cate-container"]', 'cate-container'),
        ('//div[@class="cate-container-v2"]', 'cate-container-v2'),
        ('//div[contains(@class,"mf-mms-goods-container")]', 'mf-mms-goods-container'),
        ('//*[@id="goodsCarouselId"]', 'AB版图片上传区'),
        ('//*[@id="goodsNameId"]', 'AB版商品名称区'),
        ('//*[@id="standardPropertyId"]', 'AB版标品属性区'),
        ('//div[@class="keywords-search"]', '关键词搜索框'),
        ('//input[@placeholder="请输入标品名称"]', '标品名称输入框'),
    ]

    for xpath, name in elements_to_check:
        try:
            element = browser.find_element(By.XPATH, xpath)
            print(f"  ✓ 找到: {name}")
        except:
            print(f"  ✗ 未找到: {name}")

    # 尝试查找所有输入框
    print("\n查找所有输入框:")
    try:
        inputs = browser.find_elements(By.XPATH, '//input')
        print(f"  找到 {len(inputs)} 个输入框")
        for i, inp in enumerate(inputs[:10]):  # 只显示前10个
            placeholder = inp.get_attribute('placeholder') or ''
            input_id = inp.get_attribute('id') or ''
            input_type = inp.get_attribute('type') or ''
            if placeholder or input_id:
                print(f"    [{i}] type={input_type}, id={input_id}, placeholder={placeholder}")
    except Exception as e:
        print(f"  查找输入框失败: {e}")

    print("\n按回车键关闭浏览器...")
    input()
    browser.quit()

if __name__ == "__main__":
    try:
        debug_page_structure()
    except Exception as e:
        print(f"\n出错: {e}")
        import traceback
        traceback.print_exc()
        input("\n按回车键退出...")

# -*- coding: utf-8 -*-
"""
调试脚本 - 检查选择分类后的页面元素
"""
import sys
import os

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)

import time
from selenium.webdriver.common.by import By
from common.utils.driver import undriver_detection

def debug_after_category_selection():
    """调试选择分类后的页面结构"""
    print("="*80)
    print("分类选择后页面结构调试")
    print("="*80)

    # 启动浏览器
    print("\n启动浏览器...")
    browser = undriver_detection()
    print("✓ 浏览器启动成功")

    # 打开页面
    print("\n打开拼多多分类页面...")
    browser.get("https://mms.pinduoduo.com/goods/category?msfrom=mms_sidenav")
    time.sleep(3)

    # 输入通用名
    print("\n输入通用名：复方氨酚烷胺胶囊")
    search_input = browser.find_element(By.XPATH, '//div[@class="keywords-search"]//input')
    search_input.clear()
    search_input.send_keys("复方氨酚烷胺胶囊")
    time.sleep(1)

    # 点击触发下拉
    print("点击搜索框...")
    search_input.click()
    time.sleep(2)

    # 选择分类
    print("选择OTC分类...")
    try:
        category = browser.find_element(
            By.XPATH,
            '//div[@data-testid="beast-core-input-autoComplete-dropdown"]//ul/li[contains(@class,"searchItem") and contains(.,"OTC药品")]'
        )
        category.click()
        print("✓ 已点击OTC分类")
    except Exception as e:
        print(f"✗ 选择分类失败: {e}")
        input("\n按回车键退出...")
        browser.quit()
        return

    # 等待表单展开
    print("\n等待5秒，让表单完全展开...")
    time.sleep(5)

    print(f"\n当前URL: {browser.current_url}")

    # 查找所有包含"批准"的元素
    print("\n查找包含'批准'文字的元素:")
    try:
        elements = browser.find_elements(By.XPATH, '//*[contains(text(),"批准")]')
        print(f"  找到 {len(elements)} 个包含'批准'的元素")
        for i, elem in enumerate(elements[:5]):
            print(f"    [{i}] {elem.tag_name}: {elem.text[:50]}")
    except Exception as e:
        print(f"  查找失败: {e}")

    # 查找所有label元素
    print("\n查找所有label元素:")
    try:
        labels = browser.find_elements(By.XPATH, '//label')
        print(f"  找到 {len(labels)} 个label元素")
        for i, label in enumerate(labels[:20]):
            text = label.text.strip()
            if text:
                print(f"    [{i}] {text}")
    except Exception as e:
        print(f"  查找失败: {e}")

    # 查找所有输入框
    print("\n查找所有输入框:")
    try:
        inputs = browser.find_elements(By.XPATH, '//input')
        print(f"  找到 {len(inputs)} 个输入框")
        for i, inp in enumerate(inputs[:15]):
            placeholder = inp.get_attribute('placeholder') or ''
            input_id = inp.get_attribute('id') or ''
            input_type = inp.get_attribute('type') or ''
            if placeholder or input_id or inp.is_displayed():
                visible = "可见" if inp.is_displayed() else "隐藏"
                print(f"    [{i}] {visible} - type={input_type}, id={input_id}, placeholder={placeholder}")
    except Exception as e:
        print(f"  查找失败: {e}")

    # 尝试不同的XPath
    print("\n测试不同的XPath查找批准文号输入框:")
    xpaths_to_test = [
        '//label[contains(.,"批准文号")]/ancestor::*[@data-testid="beast-core-form-item"][1]//input[@data-testid="beast-core-input-htmlInput"]',
        '//label[contains(.,"批准文号")]/../../following-sibling::div//input',
        '//label[contains(.,"批准文号")]/../following-sibling::div//input',
        '//label[contains(.,"批准文号")]/parent::*/parent::*/following-sibling::*//input',
        '//div[@id="property"]//label[contains(.,"批准文号")]/parent::*/parent::*/parent::*//input',
        '//*[contains(@class,"property-item") and .//label[contains(.,"批准文号")]]//input',
    ]

    for i, xpath in enumerate(xpaths_to_test):
        try:
            element = browser.find_element(By.XPATH, xpath)
            print(f"  ✓ XPath {i+1} 找到元素！")
            print(f"    XPath: {xpath}")
            print(f"    可见: {element.is_displayed()}")
            print(f"    placeholder: {element.get_attribute('placeholder')}")
        except:
            print(f"  ✗ XPath {i+1} 未找到")

    print("\n调试完成！")
    print("请检查上面的输出，找到正确的XPath")
    input("\n按回车键关闭浏览器...")
    browser.quit()

if __name__ == "__main__":
    try:
        debug_after_category_selection()
    except Exception as e:
        print(f"\n出错: {e}")
        import traceback
        traceback.print_exc()
        input("\n按回车键退出...")

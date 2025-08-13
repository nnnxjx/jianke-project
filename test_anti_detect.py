#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
反检测测试脚本
用于测试新的反检测措施是否有效
"""

import sys
import os
import time
from src.common.utils.anti_detect import AntiDetectDriver
from src.common.utils.driver import detection, sincerely_detection

def test_anti_detect():
    """测试反检测效果"""
    
    print("=== 反检测测试开始 ===")
    
    # 测试1: 使用新的AntiDetectDriver
    print("\n1. 测试新的AntiDetectDriver...")
    try:
        anti_driver = AntiDetectDriver()
        driver = anti_driver.create_driver(maximize=False)
        
        # 访问检测网站
        test_urls = [
            "https://bot.sannysoft.com/",
            "https://arh.antoinevastel.com/bots/areyouheadless",
            "https://hmaker.github.io/selenium-detector/"
        ]
        
        for url in test_urls:
            print(f"   访问: {url}")
            driver.get(url)
            time.sleep(5)  # 等待页面加载
            
            # 保存截图
            filename = f"anti_detect_test_{int(time.time())}.png"
            driver.save_screenshot(filename)
            print(f"   截图保存: {filename}")
            
            input("   按回车键继续下一个测试...")
        
        driver.quit()
        print("   ✅ AntiDetectDriver测试完成")
        
    except Exception as e:
        print(f"   ❌ AntiDetectDriver测试失败: {e}")
    
    # 测试2: 使用旧的detection函数
    print("\n2. 测试旧的detection函数...")
    try:
        old_driver = detection("TestUserData")
        
        url = "https://bot.sannysoft.com/"
        print(f"   访问: {url}")
        old_driver.get(url)
        time.sleep(5)
        
        filename = f"old_detect_test_{int(time.time())}.png"
        old_driver.save_screenshot(filename)
        print(f"   截图保存: {filename}")
        
        old_driver.quit()
        print("   ✅ 旧detection函数测试完成")
        
    except Exception as e:
        print(f"   ❌ 旧detection函数测试失败: {e}")
    
    # 测试3: 使用sincerely_detection函数
    print("\n3. 测试sincerely_detection函数...")
    try:
        sincerely_driver = sincerely_detection()
        
        url = "https://bot.sannysoft.com/"
        print(f"   访问: {url}")
        sincerely_driver.get(url)
        time.sleep(5)
        
        filename = f"sincerely_detect_test_{int(time.time())}.png"
        sincerely_driver.save_screenshot(filename)
        print(f"   截图保存: {filename}")
        
        sincerely_driver.quit()
        print("   ✅ sincerely_detection函数测试完成")
        
    except Exception as e:
        print(f"   ❌ sincerely_detection函数测试失败: {e}")
    
    print("\n=== 反检测测试完成 ===")
    print("请查看生成的截图文件，检查反检测效果")
    print("在检测网站上，绿色表示通过检测，红色表示被检测到")

def main():
    """主函数"""
    
    print("反检测测试工具")
    print("=" * 50)
    print("1. 运行反检测测试")
    print("2. 查看使用说明")
    print("3. 退出")
    
    choice = input("请选择操作 (1-3): ").strip()
    
    if choice == "1":
        test_anti_detect()
    elif choice == "2":
        print("\n使用说明:")
        print("- 测试将访问常见的反检测网站")
        print("- 每个测试都会保存截图")
        print("- 绿色表示通过检测，红色表示被检测到")
        print("- 新的AntiDetectDriver应该能更好地通过检测")
    else:
        print("退出程序")

if __name__ == "__main__":
    # 添加项目根目录到Python路径
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, project_root)
    
    main()
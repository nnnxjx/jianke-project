#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试项目内模块导入的脚本
"""

import os
import sys

# 添加项目根目录到Python路径
project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, project_root)

def test_imports():
    """测试各种导入方式"""
    
    print("=== 测试模块导入 ===")
    print(f"项目根目录: {project_root}")
    print(f"Python路径: {sys.path[:3]}")
    
    try:
        # 测试1: 从src目录导入
        from src.common.utils import base
        print("✅ 成功导入: src.common.utils.base")
    except ImportError as e:
        print(f"❌ 导入失败: {e}")
    
    try:
        # 测试2: 直接导入（需要正确路径）
        import src.common.utils.base as base
        print("✅ 成功导入: src.common.utils.base (直接)")
    except ImportError as e:
        print(f"❌ 导入失败: {e}")
    
    try:
        # 测试3: 从当前文件目录导入
        sys.path.insert(0, os.path.join(project_root, 'src'))
        from common.utils import base
        print("✅ 成功导入: common.utils.base")
    except ImportError as e:
        print(f"❌ 导入失败: {e}")
    
    try:
        # 测试4: 使用绝对路径导入
        sys.path.insert(0, os.path.join(project_root, 'src', 'common', 'utils'))
        import base
        print("✅ 成功导入: base (绝对路径)")
    except ImportError as e:
        print(f"❌ 导入失败: {e}")

def test_anti_detect_import():
    """测试AntiDetectDriver导入"""
    
    print("\n=== 测试AntiDetectDriver导入 ===")
    
    try:
        from src.common.utils.anti_detect import AntiDetectDriver
        print("✅ 成功导入: AntiDetectDriver")
        
        # 测试创建实例
        anti_driver = AntiDetectDriver()
        print("✅ 成功创建AntiDetectDriver实例")
        
    except ImportError as e:
        print(f"❌ 导入失败: {e}")
    except Exception as e:
        print(f"❌ 实例化失败: {e}")

if __name__ == "__main__":
    test_imports()
    test_anti_detect_import()
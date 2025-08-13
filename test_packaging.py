#!/usr/bin/env python3
"""
打包兼容性测试脚本
用于验证代码在打包前后的兼容性
"""
import os
import sys
import tempfile
from pathlib import Path

def test_import_compatibility():
    """测试导入兼容性"""
    print("🧪 测试导入兼容性...")
    
    try:
        # 测试打包兼容的导入
        from src.common.utils.import_helper import get_resource_path, setup_import_path
        print("✅ import_helper 导入成功")
        
        # 测试路径获取
        project_root = setup_import_path()
        print(f"✅ 项目根目录: {project_root}")
        
        # 测试资源路径
        chromedriver_path = get_resource_path('resources/chromedriver139.exe')
        print(f"✅ chromedriver路径: {chromedriver_path}")
        
        return True
        
    except Exception as e:
        print(f"❌ 导入测试失败: {e}")
        return False

def test_anti_detect_compatibility():
    """测试AntiDetectDriver兼容性"""
    print("🧪 测试AntiDetectDriver兼容性...")
    
    try:
        from src.common.utils.anti_detect import AntiDetectDriver
        print("✅ AntiDetectDriver 导入成功")
        
        # 测试创建实例（不实际启动浏览器）
        driver = AntiDetectDriver(headless=True, test_mode=True)
        print("✅ AntiDetectDriver 实例创建成功")
        
        return True
        
    except Exception as e:
        print(f"❌ AntiDetectDriver测试失败: {e}")
        return False

def test_packaging_environment():
    """测试打包环境"""
    print("🧪 测试打包环境...")
    
    # 检查PyInstaller
    try:
        import PyInstaller
        print("✅ PyInstaller 已安装")
    except ImportError:
        print("⚠️  PyInstaller 未安装，运行: pip install pyinstaller")
        return False
    
    # 检查必要文件
    required_files = [
        'resources/chromedriver139.exe',
        'resources/stealth.min.js',
        'src/common/utils/import_helper.py',
        'src/common/utils/anti_detect.py'
    ]
    
    project_root = Path(__file__).parent
    missing_files = []
    
    for file_path in required_files:
        full_path = project_root / file_path
        if not full_path.exists():
            missing_files.append(file_path)
    
    if missing_files:
        print(f"❌ 缺失文件: {missing_files}")
        return False
    else:
        print("✅ 所有必要文件都存在")
    
    return True

def main():
    """主测试函数"""
    print("🔍 打包兼容性测试开始")
    print("=" * 50)
    
    # 测试环境
    tests = [
        ("打包环境", test_packaging_environment),
        ("导入兼容性", test_import_compatibility),
        ("AntiDetectDriver兼容性", test_anti_detect_compatibility),
    ]
    
    passed = 0
    total = len(tests)
    
    for test_name, test_func in tests:
        print(f"\n[{test_name}]")
        if test_func():
            passed += 1
        print()
    
    print("=" * 50)
    print(f"测试结果: {passed}/{total} 通过")
    
    if passed == total:
        print("🎉 所有测试通过，可以开始打包！")
        print("运行: python build_exe.py")
    else:
        print("⚠️  请修复上述问题后再打包")

if __name__ == '__main__':
    main()
"""
打包兼容的导入助手模块
支持PyInstaller打包后的exe文件
"""
import os
import sys
import inspect

def get_project_root():
    """
    获取项目根目录，兼容打包和开发环境
    """
    if getattr(sys, 'frozen', False):
        # 如果是打包后的exe
        return os.path.dirname(sys.executable)
    else:
        # 如果是开发环境
        current_file = inspect.getfile(inspect.currentframe())
        current_dir = os.path.dirname(os.path.abspath(current_file))
        return os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(current_dir))))

def setup_import_path():
    """
    设置导入路径，兼容打包环境
    """
    project_root = get_project_root()
    src_path = os.path.join(project_root, 'src')
    
    # 确保src目录在Python路径中
    if src_path not in sys.path:
        sys.path.insert(0, src_path)
    
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    
    return project_root

def get_resource_path(relative_path):
    """
    获取资源文件路径，兼容打包环境
    """
    if getattr(sys, 'frozen', False):
        # 打包后的exe
        base_path = sys._MEIPASS
    else:
        # 开发环境
        base_path = get_project_root()
    
    return os.path.join(base_path, relative_path)

# 自动设置导入路径
PROJECT_ROOT = setup_import_path()
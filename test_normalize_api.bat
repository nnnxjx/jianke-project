@echo off
chcp 65001 >nul
echo ===============================================================================
echo 归一化API测试工具
echo ===============================================================================
echo.
echo 使用说明:
echo 1. 确保已登录拼多多后台或测试时会自动打开登录页面
echo 2. 归一化API服务地址: http://172.17.240.85:8005/api/normalize
echo 3. 测试数据来源: data/pdd.xlsx
echo.
pause

uv run python src/pdd_sale/test_normalize_api.py

pause

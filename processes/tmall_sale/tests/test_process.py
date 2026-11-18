"""商品上架集成测试：需要真实浏览器与商家登录态，默认跳过。"""
import pytest

pytestmark = pytest.mark.skip(reason="需要真实浏览器与商家登录态，CI 中跳过")


def test_process_runs():
    # 真实运行需手动登录态；本地可用 `.\run-local.ps1 -LoginOnly` 完成登录后执行。
    raise AssertionError("未实现：需浏览器与登录态")

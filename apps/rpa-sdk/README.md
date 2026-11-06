# rpa-sdk 0.2.0

```powershell
python -m pip install -e apps/rpa-sdk
```

独立安装使用构建出的 rpa_sdk-0.2.0-py3-none-any.whl。日志只输出控制台，默认 text，可切换 json。

```python
from rpa_sdk import log, browser

log.configure(process_code="pdd-non-drug-sale", format="text")
business = log.get_logger("listing", category="BUSINESS")
with browser.open({"profileDir": "D:/rpa-work/profiles/shop-01", "keepOpen": False}) as session:
    with log.context(productId="888120", productName="芳香护理液", skuCode="888120"):
        with business.step("category", "选择商品分类"):
            session.page.get("https://mms.pinduoduo.com/goods/category")
```

configure 每次执行调用一次；既有 Logger 随新配置更新，不重复添加控制台 Handler。系统组件使用 category=SYSTEM。context 自动恢复，线程池显式传播上下文。step 记录代码步骤状态，不自动判定业务上架成功。

浏览器由 SDK 本地启动，不读取 RPA_BROWSER_SPEC_FILE。profileDir 持久化且独占；keepOpen 默认 true，保留窗口后下次运行需先关闭。headless 默认 false；executablePath 可选。SDK 仅关闭本次拥有的浏览器；启动失败释放资源，保留登录目录。

API 输入/业务字段不要包含原始密码、请求头或完整响应。SDK 目前保留已有的递归脱敏和异常摘要行为。日志 `category` 可暂时兼容传入 `SYSTEM/BUSINESS`，但已不输出来源分类；SDK 产生的所有日志统一输出 `logSource=PROCESS`。当前没有自动接管第三方根日志器或日志持久化；执行服务负责采集 stdout/stderr 并上传。

"""拼多多非药类目页面对象；原生 DrissionPage 输入、上传和点击。"""
from __future__ import annotations

import re
import time
from urllib.parse import urlparse

from modules.catalog import FlowError


SELECTORS = {
    "search": 'css:input[placeholder="请输入关键词搜索分类"]',
    "modal": 'css:[data-testid="beast-core-modal-inner"]',
    "firstCategory": 'xpath:(//*[@data-testid="beast-core-modal-inner"]//*[self::label or @role="radio"])[1]',
    "firstSuggestion": 'xpath:(//*[@role="option" and contains(.,">") and not(@aria-disabled="true")] | //li[contains(@data-testid,"option") and contains(.,">") and not(contains(@class,"disabled"))])[1]',
    "confirmCategory": 'xpath://*[@data-testid="beast-core-modal-inner"]//button[normalize-space(.)="确认" or normalize-space(.)="确定"]',
    "selectedCategory": 'css:.new-category-show .cate-text',
    "categoryPanel": 'css:.move-cate-container',
    "next": 'css:button[data-e2e-id="e2e-publish-button"]',
    "brand": 'css:input[placeholder="请输入品牌名称搜索"]',
    "title": 'css:input[data-tracking-click-viewid="title_input_area"]',
    "upload": 'css:input[data-tracking-click-viewid="carousel_img_localfile_upload"]',
    "uploadStatus": 'xpath://input[@data-tracking-click-viewid="carousel_img_localfile_upload"]/ancestor::div[contains(.,"已上传")][1]',
    "skuRows": 'css:[data-e2e-id="e2e-sku-table"] tbody tr',
    "reference": 'css:input[data-tracking-click-viewid="goods_advice_price"]',
    "discount": 'css:input[data-tracking-viewid="count_discount"]',
    "submit": 'xpath://div[contains(@class,"goods-footer")]//button[contains(.,"提交并上架")]',
    "success": 'xpath://*[self::h1 or self::h2 or self::div][normalize-space(.)="商品发布成功" or normalize-space(.)="发布成功"]',
}


def xpath_literal(value):
    if "'" not in value:
        return "'" + value + "'"
    return 'concat(' + ',"\'",'.join("'" + part + "'" for part in value.split("'")) + ')'


class PddPage:
    def __init__(self, page, runtime, timeout=40, selectors=None):
        self.page, self.runtime = page, runtime
        self.timeout = timeout
        self.selectors = {**SELECTORS, **(selectors or {})}
        self.step = "category"

    def find(self, key, timeout=0.1):
        return self.page.ele(self.selectors.get(key, key), timeout=timeout)

    def wait(self, predicate, message, timeout=None):
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(.25)
        raise FlowError("PAGE_TIMEOUT", message)

    def visible(self, key):
        element = self.find(key)
        return element if element and element.states.is_displayed else None

    def ready(self, key):
        element = self.visible(key)
        return element if element and element.states.is_enabled and element.attr("aria-disabled") != "true" and "disabled" not in (element.attr("class") or "").lower() else None

    def click(self, key):
        element = self.wait(lambda: self.ready(key), f"等待可点击控件超时：{key}")
        if element.click() is False:
            raise FlowError("PAGE_LAYOUT_CHANGED", f"点击失败：{key}")

    def fill(self, key, value):
        element = self.wait(lambda: self.ready(key), f"等待输入框超时：{key}")
        element.input(str(value), clear=True)
        element.run_js("this.blur()")
        self.wait(lambda: element.value == str(value), f"输入回读不一致：{key}")

    def brand(self, value):
        if not value:
            raise FlowError("INPUT_INVALID", "商品品牌缺失")
        self.fill("brand", value)
        self.click("brand")
        exact = xpath_literal(value)
        self.click(f'xpath://*[@role="option" and normalize-space(.)={exact}]')
        self.wait(lambda: self.find("brand").value == value, "品牌选择未生效")

    def category(self, product):
        self.step = "category"
        self.page.get("https://mms.pinduoduo.com/goods/category")
        search = self.wait(lambda: self.ready("search"), "分类搜索框未出现")
        search.input(product["searchName"], clear=True)
        # Saved site's current implementation searches on change (400ms debounce)
        # and uses an autocomplete popup; older layouts use a modal with confirm.
        first = self.wait(lambda: self.visible("firstCategory") or self.visible("firstSuggestion"), "分类搜索没有首个分类")
        category_text = first.text
        if any(word in category_text for word in ("OTC", "处方药", "中药材")):
            raise FlowError("NON_DRUG_REQUIRED", "首个搜索结果为药品类目")
        first.click()
        if self.visible("modal"):
            self.click("confirmCategory")
        self.wait(lambda: not self.visible("modal"), "分类弹窗未关闭")
        last, stable_since = None, time.monotonic()

        def loaded():
            nonlocal last, stable_since
            selected = self.visible("selectedCategory")
            panel = self.visible("categoryPanel")
            if not selected or not panel or not self.visible("next"):
                stable_since = time.monotonic()
                return False
            selected_text = selected.text.strip()
            if any(word in selected_text for word in ("OTC", "处方药", "中药材")):
                raise FlowError("NON_DRUG_REQUIRED", "已选类目为药品")
            loading = self.page.run_js('return [...document.querySelectorAll("[aria-busy=true], [data-testid*=loading], [data-testid*=spinner]")].some(e=>e.getClientRects().length>0)')
            state = (selected_text, panel.text)
            if loading or state != last or len(re.split(r"[>＞/]", selected_text)) < 3:
                last, stable_since = state, time.monotonic()
                return False
            return time.monotonic() - stable_since >= 1

        self.wait(loaded, "三级分类选择器未稳定加载")
        self.brand(product["brand"])
        self.runtime.log("category.selected", "分类和品牌已确认", self.step, productId=product["productId"], category=self.find("selectedCategory").text)
        self.click("next")
        self.wait(lambda: self.visible("title"), "确认发布该类商品后未进入商品编辑页")

    def form(self, product, files, discount=None):
        self.step = "images"
        upload = self.wait(lambda: self.find("upload"), "轮播图上传控件未出现")
        upload.input(files)

        def uploaded():
            element = self.find("uploadStatus")
            match = re.search(r"已上传\s*(\d+)\s*/\s*10", element.text) if element else None
            return match and int(match.group(1)) == len(files)

        self.wait(uploaded, "轮播图上传未完成", timeout=max(self.timeout, 90))
        self.runtime.log("images.uploaded", "商品轮播图上传完成", self.step, count=len(files), productId=product["productId"])
        self.step = "form"
        self.fill("title", product["title"])
        if self.visible("brand"):
            self.brand(product["brand"])
        rows = self.page.eles(self.selectors["skuRows"])
        if len(rows) != 1:
            raise FlowError("PAGE_LAYOUT_CHANGED", "预期单规格库存表一行")
        fields = rows[0].eles('css:td.sku-input input')
        if len(fields) != 5:
            raise FlowError("PAGE_LAYOUT_CHANGED", "库存表应包含库存、两种售价、规格编码、商品编码")
        for element, key in zip(fields, ("stock", "groupPrice", "singlePrice", "skuCode", "productId")):
            element.input(product[key], clear=True)
            element.run_js("this.blur()")
            self.wait(lambda e=element, k=key: e.value == product[k], f"库存表回读失败：{key}")
        self.fill("reference", product["referencePrice"])
        if discount is not None:
            self.fill("discount", discount)
        self.runtime.log("form.filled", "标题、价格、库存及规格编码填写完成", self.step, productId=product["productId"], stock=product["stock"], groupPrice=product["groupPrice"], singlePrice=product["singlePrice"], referencePrice=product["referencePrice"])

    def publish(self, product):
        self.step = "submit"
        self.wait(lambda: self.ready("submit"), "提交并上架按钮未就绪")
        self.runtime.checkpoint(product, "SUBMITTING")
        self.runtime.log("submit.started", "开始提交并上架", self.step, productId=product["productId"])
        # No retries after this boundary. A timeout can mean the server accepted it.
        try:
            self.click("submit")
            self.wait(self.succeeded, "提交结果待核对", timeout=max(self.timeout, 60))
        except Exception as exc:
            raise FlowError("SUBMIT_UNKNOWN", "已点击提交或提交状态不明确，请核对商家后台") from exc
        self.runtime.checkpoint(product, "SUCCEEDED", url=self.page.url)
        self.runtime.log("submit.succeeded", "商品发布成功", self.step, productId=product["productId"])

    def succeeded(self):
        url = urlparse(self.page.url)
        return url.hostname == "mms.pinduoduo.com" and (bool(re.search(r"/goods/(?:[^/]+/)*success(?:/|$)", url.path)) or bool(self.visible("success")))

    def screenshot(self, product_id):
        path = self.runtime.work / f"failure-{product_id}.png"
        self.page.get_screenshot(path=str(path))
        return str(path)

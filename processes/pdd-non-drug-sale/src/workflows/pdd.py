"""拼多多非药类目页面对象；原生 DrissionPage 输入、上传和点击。"""
from __future__ import annotations

import re
import random
import time
from datetime import datetime, timedelta, timezone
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
    "nutritionType": 'xpath://div[contains(@class,"property-item")][.//label[contains(normalize-space(.),"营养食品类型")]]//input[@placeholder="请选择"]',
    "standardCertificate": 'css:input[placeholder="请输入注册证号搜索标品"]',
    "standardDropdown": 'css:[data-testid="beast-core-input-autoComplete-dropdown"]',
    "title": 'css:input[data-tracking-click-viewid="title_input_area"]',
    "uploadEntry": 'css:.uploadImgEnter:not(.uploadImgEnterNew)',
    "upload": 'css:input[data-tracking-click-viewid="carousel_img_localfile_upload"]',
    "uploadStatus": 'xpath://input[@data-tracking-click-viewid="carousel_img_localfile_upload"]/ancestor::div[contains(.,"已上传")][1]',
    "skuRows": 'css:[data-e2e-id="e2e-sku-table"] tbody tr',
    "reference": 'css:input[data-tracking-click-viewid="goods_advice_price"]',
    "discount": 'css:input[data-tracking-viewid="count_discount"]',
    "datePicker": 'css:[data-testid="beast-core-datePicker-dropdown-contentRoot"]',
    "submit": 'xpath://div[contains(@class,"goods-footer")]//button[contains(.,"提交并上架")]',
    "success": 'xpath://*[self::h1 or self::h2 or self::div][normalize-space(.)="商品发布成功" or normalize-space(.)="发布成功"]',
}


def xpath_literal(value):
    if "'" not in value:
        return "'" + value + "'"
    return 'concat(' + ',"\'",'.join("'" + part + "'" for part in value.split("'")) + ')'


class PddPage:
    def __init__(self, page, runtime, timeout=40, selectors=None, page_settle_seconds=3.0, action_delay_min=1.0, action_delay_max=3.0):
        self.page, self.runtime = page, runtime
        self.timeout = timeout
        self.page_settle_seconds = page_settle_seconds
        self.action_delay_min = action_delay_min
        self.action_delay_max = action_delay_max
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

    def _action_pause(self):
        time.sleep(random.uniform(self.action_delay_min, self.action_delay_max))

    def _click_element(self, element, description):
        if element.click() is False:
            raise FlowError("PAGE_LAYOUT_CHANGED", f"点击失败：{description}")
        self._action_pause()

    def _input_element(self, element, value, description, clear=False, click=True):
        # File inputs must receive a path directly. Clicking them can open the
        # native picker and PDD's hidden uploader reports a layout change.
        if click:
            self._click_element(element, description)
        element.input(str(value), clear=clear)
        self._action_pause()

    @staticmethod
    def _value_matches(actual, expected):
        actual_text, expected_text = str(actual or "").strip(), str(expected or "").strip()
        if actual_text == expected_text:
            return True
        try:
            from decimal import Decimal
            return Decimal(actual_text) == Decimal(expected_text)
        except Exception:
            return False

    def click(self, key):
        element = self.wait(lambda: self.ready(key), f"等待可点击控件超时：{key}")
        self._click_element(element, key)

    def fill(self, key, value):
        element = self.wait(lambda: self.ready(key), f"等待输入框超时：{key}")
        self._input_element(element, value, key, clear=True)
        element.run_js("this.blur()")
        self.wait(lambda: self._value_matches(self.find(key).value, value), f"输入回读不一致：{key}")

    def brand(self, value):
        if not value:
            raise FlowError("INPUT_INVALID", "商品品牌缺失")
        brand = self.wait(lambda: self.ready("brand"), "品牌输入框未就绪")
        current = brand.value or ""
        if self._brand_match(current, value):
            self.runtime.log("brand.already_selected", "品牌已是目标值，跳过重复选择", self.step, brand=value)
            return
        # PDD's select input needs a real focus before React starts accepting
        # search text. The previous fill->blur sequence could run before the
        # dropdown mounted; a human click then appeared to fix it.
        self._click_element(brand, "brand")
        time.sleep(.5)
        self._input_element(brand, "", "brand", clear=True)
        self._input_element(brand, value, "brand")
        self.wait(lambda: self._brand_match(self._brand_value(), value), "品牌输入回读失败")
        time.sleep(.8)
        # Re-focus after the debounced search so the result list is visible.
        self._click_element(self.wait(lambda: self.ready("brand"), "品牌搜索框重载超时"), "brand")
        def no_brand_result():
            element = self.page.ele('xpath://ul[@role="listbox"]//*[contains(normalize-space(.),"暂无相关品牌")]', timeout=.1)
            if element and element.states.is_displayed:
                return True
            try:
                return "暂无相关品牌" in str(self.page.run_js("return document.body.innerText || ''"))
            except Exception:
                return False

        def exact_option():
            selectors = ('css:[role="option"]', 'css:li', 'css:[class*="option"]')
            seen = set()
            for selector in selectors:
                for option in self.page.eles(selector):
                    if id(option) in seen or not option.states.is_displayed:
                        continue
                    seen.add(id(option))
                    if self._brand_match(option.text, value):
                        return option
            return None

        def option_or_missing():
            if no_brand_result():
                return "MISSING"
            return exact_option()

        option = self.wait(option_or_missing, f"品牌搜索结果未出现：{value}")
        if option == "MISSING":
            raise FlowError("BRAND_NOT_FOUND", f"品牌不存在：{value}")
        self._click_element(option, "brand option")
        self.wait(lambda: self._brand_match(self._brand_value(), value), "品牌选择未生效")
        self.runtime.log("brand.selected", "品牌已选择", self.step, brand=value)

    @staticmethod
    def _brand_match(actual, expected):
        return str(actual or "").strip().casefold() == str(expected or "").strip().casefold()

    def _brand_value(self):
        try:
            element = self.find("brand")
            return element.value if element else ""
        except Exception:
            return ""

    @staticmethod
    def _property_root(label):
        literal = xpath_literal(label)
        return f'xpath:(//*[contains(concat(" ",normalize-space(@class)," ")," property-item ")][.//label[normalize-space(translate(.,"*＊",""))={literal}]])[1]'

    def _property_field(self, label):
        root = self.page.ele(self._property_root(label), timeout=.1)
        if not root or not root.states.is_displayed:
            return None
        field = root.ele('css:input', timeout=.1)
        return field if field and field.states.is_displayed else None

    @staticmethod
    def _production_date(effective_period_ms, mass_date_days):
        try:
            expiry = datetime.fromtimestamp(float(effective_period_ms) / 1000, tz=timezone.utc).date()
            days = int(float(mass_date_days))
            if days <= 0:
                raise ValueError("massDate须为正天数")
            return expiry - timedelta(days=days)
        except (TypeError, ValueError, OverflowError, OSError) as exc:
            raise FlowError("PRODUCT_DATA_INVALID", "详情接口的effectivePeriodDate或massDate无效，无法计算生产日期") from exc

    @staticmethod
    def _origin_from_approval(approval_number):
        approval = str(approval_number or "").strip().upper()
        marker = re.search(r"(?:国食健注\s*)?([GJ])(?=\s*\d)", approval)
        if not marker:
            raise FlowError("PRODUCT_DATA_INVALID", "详情接口批准文号未包含G/J，无法判断产地")
        return "中国大陆" if marker.group(1) == "G" else "其他海外地区"

    def _select_date(self, label, target_date):
        field = self._property_field(label)
        if not field:
            return False
        self._click_element(field, label)
        calendar = self.wait(lambda: self.visible("datePicker"), f"{label}日期面板未打开")
        year_input = calendar.ele('css:input[data-testid="beast-core-select-htmlInput"]', timeout=.2)
        month_label = calendar.ele('css:div[class*="RPR_headerSelector"] span', timeout=.2)
        if not year_input or not month_label:
            raise FlowError("PAGE_LAYOUT_CHANGED", f"{label}日期面板年月控件未出现")
        try:
            current_year = int(re.search(r"\d{4}", year_input.value).group())
            current_month = int(re.search(r"\d{1,2}", month_label.text).group())
        except (AttributeError, ValueError):
            raise FlowError("PAGE_LAYOUT_CHANGED", f"{label}日期面板年月无法识别")
        delta = (target_date.year - current_year) * 12 + target_date.month - current_month
        direction = "right" if delta > 0 else "left"
        for _ in range(abs(delta)):
            calendar = self.wait(lambda: self.visible("datePicker"), f"{label}日期面板已关闭")
            arrow = calendar.ele(f'css:[data-testid="beast-core-icon-{direction}"]', timeout=.2)
            if not arrow:
                raise FlowError("PAGE_LAYOUT_CHANGED", f"{label}日期面板月份导航控件未出现")
            self._click_element(arrow, f"{label}月份导航")
        calendar = self.wait(lambda: self.visible("datePicker"), f"{label}日期面板已关闭")
        day = calendar.ele(f'xpath:.//div[@title="{target_date.day}" and not(contains(@class,"RPR_disabled"))]', timeout=.2)
        if not day:
            raise FlowError("PAGE_LAYOUT_CHANGED", f"{label}目标日期不可选：{target_date.isoformat()}")
        self._click_element(day, f"{label}选择日期")
        self.wait(lambda: self._property_field(label).value.startswith(target_date.strftime("%Y-%m-%d")), f"{label}日期选择回读失败")
        return True

    def fill_product_attributes(self, product):
        """Fill only the supported property fields actually present on the page."""
        self.step = "attributes"
        shelf = self._property_field("保质期")
        if shelf:
            value = product.get("massDate")
            if value in (None, ""):
                raise FlowError("PRODUCT_DATA_INVALID", "详情接口缺少massDate，无法填写保质期")
            days = int(float(value))
            self._input_element(shelf, str(days), "保质期")
            shelf.run_js("this.blur()")
            self.runtime.log("attribute.filled", "商品属性已填写", self.step, name="保质期", value=str(days))

        production = self._property_field("生产日期")
        if production:
            date = self._production_date(product.get("effectivePeriodDate"), product.get("massDate"))
            self._select_date("生产日期", date)
            self.runtime.log("attribute.filled", "商品属性已填写", self.step, name="生产日期", value=date.isoformat())

        origin = self._property_field("产地")
        if origin:
            origin_value = self._origin_from_approval(product.get("approvalNumber"))
            self._select_property_option("产地", origin_value)
            self.runtime.log("attribute.filled", "商品属性已填写", self.step, name="产地", value=origin_value)

        license_field = self._property_field("食品生产许可证编号")
        if license_field:
            approval = str(product.get("approvalNumber") or "").strip()
            if not approval:
                raise FlowError("PRODUCT_DATA_INVALID", "详情接口缺少approvalNumber，无法填写食品生产许可证编号")
            self._input_element(license_field, approval, "食品生产许可证编号")
            license_field.run_js("this.blur()")
            self.runtime.log("attribute.filled", "商品属性已填写", self.step, name="食品生产许可证编号", value=approval)

    def _select_property_option(self, label, value):
        field = self._property_field(label)
        if not field:
            return False
        self._click_element(field, label)
        literal = xpath_literal(value)

        def option_ready():
            element = self.page.ele(f'xpath://ul[@role="listbox"]//li[@role="option" and normalize-space(.)={literal}]', timeout=.1)
            return element if element and element.states.is_displayed else None

        option = self.wait(option_ready, f"{label}下拉未出现选项：{value}")
        self._click_element(option, f"{label} option")
        self.wait(lambda: self._value_matches(self._property_field(label).value, value), f"{label}选择未生效")
        return True

    def standard_product(self, certificate):
        if not certificate:
            raise FlowError("PRODUCT_DATA_INVALID", "器械商品详情缺少注册证号")
        field = self.wait(lambda: self.ready("standardCertificate"), "器械标品注册证号输入框未出现")
        self._click_element(field, "standard certificate")
        time.sleep(.5)
        self._input_element(field, certificate, "standard certificate", clear=True)
        self.wait(lambda: self.find("standardCertificate").value == str(certificate), "注册证号输入回读失败")
        time.sleep(1.5)
        exact = xpath_literal(str(certificate))

        def exact_standard():
            selectors = (
                f'xpath://*[ @data-testid="beast-core-input-autoComplete-dropdown"]//li[normalize-space(.)={exact}]',
                f'xpath://*[ @data-testid="beast-core-input-autoComplete-dropdown"]//span[normalize-space(.)={exact}]',
                f'xpath://ul[@data-testid="beast-core-search-panel"]//li[normalize-space(.)={exact}]',
            )
            for selector in selectors:
                element = self.page.ele(selector, timeout=.1)
                if element and element.states.is_displayed:
                    return element
            return None

        option = self.wait(exact_standard, f"器械标品注册证号未匹配：{certificate}")
        self._click_element(option, "standard option")
        time.sleep(1.5)
        self.runtime.log("standard.selected", "器械标品已选择", self.step, certificate=certificate)

    def health_approval(self, approval):
        """填写分类页实际存在的保健品批准文号，并回读确认。"""
        label = "保健品批准文号"
        field = self._property_field(label)
        if not field:
            return False
        value = str(approval or "").strip()
        if not value:
            raise FlowError("PRODUCT_DATA_INVALID", "食品参考商品接口缺少批准文号，无法填写保健品批准文号")
        if not self._value_matches(field.value, value):
            self._input_element(field, value, label, clear=True)
            field.run_js("this.blur()")
        def applied():
            current = self._property_field(label)
            return current and self._value_matches(current.value, value)
        self.wait(applied, "保健品批准文号输入回读失败")
        self.runtime.log("health_approval.filled", "分类页保健品批准文号已填写", self.step, value=value)
        return True

    def nutrition_type(self):
        field = self.find("nutritionType")
        if not field or not field.states.is_displayed:
            return False
        current = str(field.value or "").strip()
        if current:
            self.runtime.log("nutrition_type.already_selected", "营养食品类型已有默认值，保留页面选择", self.step, value=current)
            return True
        self._click_element(field, "nutrition type")
        wanted = "普通膳食营养食品"
        option_selector = f'xpath://ul[@role="listbox"]//li[@role="option" and normalize-space(.)={xpath_literal(wanted)}]'
        def option_or_default():
            current_value = str(self.find("nutritionType").value or "").strip()
            if current_value:
                return "DEFAULT_SELECTED"
            candidate = self.page.ele(option_selector, timeout=.1)
            return candidate if candidate and candidate.states.is_displayed else None

        option = self.wait(option_or_default, "营养食品类型为空，且下拉未出现普通膳食营养食品")
        if option == "DEFAULT_SELECTED":
            current_value = str(self.find("nutritionType").value or "").strip()
            self.runtime.log("nutrition_type.default_selected", "营养食品类型下拉已呈现默认值，保留页面选择", self.step, value=current_value)
            return True
        self._click_element(option, "nutrition type option")
        self.wait(lambda: self._brand_match(self.find("nutritionType").value, wanted), "营养食品类型选择未生效")
        self.runtime.log("nutrition_type.selected", "营养食品类型已选择", self.step, value=wanted)
        return True

    @staticmethod
    def _needs_nutrition_type(category_value):
        first_level = re.split(r"[>＞]", str(category_value or ""), maxsplit=1)[0].strip()
        return first_level == "保健食品/膳食营养补充食品"

    def category(self, product):
        self.step = "category"
        try:
            # Match the legacy pdd_sale behavior: prevent the current form's
            # beforeunload guard from blocking navigation to the next product.
            self.page.run_js("window.onbeforeunload = function() {}; return true;")
        except Exception:
            pass
        self.page.get("https://mms.pinduoduo.com/goods/category")
        search = self.wait(lambda: self.ready("search"), "分类搜索框未出现")
        self._input_element(search, product["searchName"], "category search", clear=True)
        # PDD's autocomplete is debounced and its popup opens only after the
        # field receives focus again. Do both explicitly; input() alone can
        # update React state without opening the suggestion panel.
        time.sleep(1.0)
        self._click_element(search, "category search")
        self.runtime.log("category.search_triggered", "分类关键词输入完成并打开搜索结果", self.step, keyword=product["searchName"], productId=product["productId"])

        def first_result():
            for key in ("firstCategory", "firstSuggestion"):
                candidate = self.visible(key)
                if candidate and ">" in (candidate.text or ""):
                    return candidate
            # Some Sincerely builds omit role=option and expose the same
            # entries as plain list items with a search-result class.
            for selector in (
                'css:li[class*="search"]',
                'css:div[class*="searchItem"]',
                'css:div[class*="search-item"]',
                'css:[data-testid*="option"]',
            ):
                for candidate in self.page.eles(selector):
                    if candidate.states.is_displayed and ">" in (candidate.text or "") and "OTC" not in (candidate.text or ""):
                        return candidate
            return None

        first = self.wait(first_result, "分类搜索没有首个分类")
        category_text = first.text
        if any(word in category_text for word in ("OTC", "处方药", "中药材")):
            raise FlowError("NON_DRUG_REQUIRED", "首个搜索结果为药品类目")
        self._click_element(first, "category result")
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
        if any(word in self.find("selectedCategory").text for word in ("器械", "医疗器械")):
            self.standard_product(product.get("approvalNumber", ""))
            time.sleep(1.5)
        self.brand(product["brand"])
        category_value = self.find("selectedCategory").text.strip()
        if self._needs_nutrition_type(category_value):
            self.nutrition_type()
        self.runtime.log("category.selected", "分类和品牌已确认", self.step, productId=product["productId"], category=category_value)
        self.click("next")
        def form_ready():
            try:
                ready_state = self.page.run_js('return document.readyState === "complete"')
                busy = self.page.run_js('return [...document.querySelectorAll("[aria-busy=true], [data-testid*=loading], [data-testid*=spinner]")].some(e=>e.getClientRects().length>0)')
                return ready_state and not busy and self.visible("title") and self.visible("uploadEntry") and self.find("uploadStatus")
            except Exception:
                # React navigation can destroy the old execution context between
                # polls. The next poll should reacquire the new document.
                return False

        self.wait(form_ready, "商品编辑页未完全加载")
        time.sleep(self.page_settle_seconds)
        self.runtime.log("form.ready", "商品编辑页已完全加载，开始处理轮播图", self.step, productId=product["productId"])

    def form(self, product, files, discount=None, upload_settle_seconds=3.0):
        self.step = "images"
        # The page renders the real file input inside a hidden local-upload
        # section. First click the visible "上传图片" entry to expand that
        # section, then wait for the file input before setting files.
        entry = self.wait(lambda: self.visible("uploadEntry"), "轮播图上传入口未出现")
        self._click_element(entry, "upload entry")
        # Selenium/DrissionPage file inputs can remain CSS-hidden while the
        # page's upload widget is expanded, so presence is the correct check;
        # waiting for visibility would block the same path used by pdd_sale.
        def uploaded_count():
            element = self.find("uploadStatus")
            match = re.search(r"已上传\s*(\d+)\s*/\s*10", element.text) if element else None
            return int(match.group(1)) if match else 0

        for index, file_path in enumerate(files, 1):
            # The legacy pdd_sale flow uploads one file at a time. PDD's
            # gallery can replace the input node after each upload, so refetch
            # it for every image instead of assigning a multi-file batch.
            upload = self.wait(lambda: self.find("upload"), f"第{index}张图片上传控件未出现")
            self._input_element(upload, file_path, f"image {index}", click=False)
            self.runtime.log("images.files_selected", "已将图片文件交给页面上传控件", self.step, index=index, total=len(files), productId=product["productId"])
            self.wait(lambda i=index: uploaded_count() >= i, f"第{index}张图片上传计数未更新", timeout=max(self.timeout, 120))
            time.sleep(upload_settle_seconds)
            def stable_count(i=index):
                first = uploaded_count()
                if first < i:
                    return False
                time.sleep(.8)
                return uploaded_count() == first

            self.wait(stable_count, f"第{index}张图片上传未稳定", timeout=30)
        self.runtime.log("images.uploaded", "商品轮播图上传完成", self.step, count=len(files), productId=product["productId"])
        self.step = "form"
        self.fill("title", product["title"])
        if self.visible("brand"):
            self.brand(product["brand"])
        self.fill_product_attributes(product)
        rows = self.page.eles(self.selectors["skuRows"])
        if len(rows) != 1:
            raise FlowError("PAGE_LAYOUT_CHANGED", "预期单规格库存表一行")
        fields = rows[0].eles('css:td.sku-input input')
        if len(fields) != 5:
            raise FlowError("PAGE_LAYOUT_CHANGED", "库存表应包含库存、两种售价、规格编码、商品编码")
        for position, (element, key) in enumerate(zip(fields, ("stock", "groupPrice", "singlePrice", "skuCode", "productId"))):
            self._input_element(element, product[key], key, clear=True)
            element.run_js("this.blur()")
            self.wait(lambda k=key, pos=position: self._value_matches(self.page.eles(self.selectors["skuRows"])[0].eles('css:td.sku-input input')[pos].value, product[k]), f"库存表回读失败：{key}")
        if discount is not None:
            self.fill("discount", discount)
        self.runtime.log("form.filled", "标题、价格、库存及规格编码填写完成", self.step, productId=product["productId"], stock=product["stock"], groupPrice=product["groupPrice"], singlePrice=product["singlePrice"])

    def publish(self, product):
        self.step = "submit"
        self.wait(lambda: self.ready("submit"), "提交并上架按钮未就绪")
        self.runtime.log("submit.started", "开始提交并上架", self.step, productId=product["productId"])
        try:
            self.click("submit")
            self.wait(self.succeeded, "提交结果待核对", timeout=max(self.timeout, 60))
        except Exception as exc:
            raise FlowError("PAGE_TIMEOUT", "提交结果未确认") from exc
        self.runtime.checkpoint(product, "SUCCEEDED", url=self.page.url)
        self.runtime.log("submit.succeeded", "商品发布成功", self.step, productId=product["productId"])

    def succeeded(self):
        url = urlparse(self.page.url)
        return url.hostname == "mms.pinduoduo.com" and (bool(re.search(r"/goods/(?:[^/]+/)*success(?:/|$)", url.path)) or bool(self.visible("success")))

    def screenshot(self, product_id):
        path = self.runtime.work / f"failure-{product_id}.png"
        self.page.get_screenshot(path=str(path))
        return str(path)

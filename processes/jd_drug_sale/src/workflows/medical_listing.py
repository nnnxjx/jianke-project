"""复用旧京东发品脚本的医药分支，在同一浏览器会话完成发品。"""
import random
import re
import time
from decimal import Decimal
from unicodedata import normalize

import requests

from DrissionPage.errors import ElementLostError

from modules.catalog import FlowError, get_specs
from modules.precheck import _banned_auth
from modules.selectors import PRODUCT_TAG_API_URL
from modules.legacy_selectors import (
    medical_select_empty_xpath,
    medical_select_highlighted_option_xpath,
    medical_select_option_xpath,
    medical_sales_attribute_input_xpath,
    merchant_sku_checkbox_input_xpath,
    merchant_sku_checked_marker_xpath,
    merchant_sku_column_item_xpath,
    product_property_content_xpath,
    product_property_dropdown_option_xpath,
    product_property_dropdown_trigger_xpath,
    product_property_dropdown_value_xpath,
    standard_product_drawer_xpath,
    standard_product_setting_dialog_xpath,
    standard_product_setting_input_xpath,
)
from workflows.std_library import clean


PUBLISH_BUTTON = (
    '//div[contains(concat(" ", normalize-space(@class), " "), " btn-box ")]'
    '//button[normalize-space(.)="提交并上架"]'
)


def field_key(value):
    return "".join(normalize("NFKC", clean(value)).split())


def spec_key(value):
    text = re.sub(r"(?<=[0-9a-zA-Z])[×xX](?=\d)", "*", field_key(value))
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(mg|g)\*(\d+)(粒|片|丸|枚)", text, re.IGNORECASE)
    if match:
        dose, weight_unit, count, count_unit = match.groups()
        dose_mg = Decimal(dose) * (1000 if weight_unit.lower() == "g" else 1)
        return dose_mg, int(count), count_unit
    return text


def alternate_spec(product_spec, original_spec):
    expected_key = spec_key(product_spec)
    if (original_spec and field_key(original_spec) != field_key(product_spec)
            and spec_key(original_spec) == expected_key):
        return original_spec
    if isinstance(expected_key, tuple):
        dose_mg, count, count_unit = expected_key
        milligram_spec = f"{dose_mg.normalize():f}mg*{count}{count_unit}"
        if field_key(milligram_spec) != field_key(product_spec):
            return milligram_spec
    return None


class MedicalListing:
    def __init__(self, page, logger, spec_count):
        self.page = page
        self.logger = logger
        self.spec_count = spec_count
        self.error_message = ""

    def wait_random_time(self, min_seconds=1, max_seconds=3):
        time.sleep(random.uniform(min_seconds, max_seconds))

    def log(self, stage, message):
        self.logger.info(f"listing.{stage}", message)

    def wait_for(self, predicate, error, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if value := predicate():
                    return value
            except ElementLostError:
                pass
            time.sleep(0.25)
        raise FlowError("PUBLISH_PAGE_TIMEOUT", error)

    def find(self, xpath, timeout=0):
        return self.page.ele(f"xpath:{xpath}", timeout=timeout)

    def visible(self, xpath):
        element = self.find(xpath)
        return element if element and element.states.is_displayed else None

    def require(self, xpath, timeout=10):
        return self.wait_for(lambda: self.visible(xpath), f"未找到发品页面元素：{xpath}", timeout)

    def click(self, xpath):
        if self.require(xpath).click() is False:
            raise FlowError("PUBLISH_CLICK_FAILED", f"无法点击发品页面元素：{xpath}")

    def fill(self, xpath, value):
        self.require(xpath).input(str(value), clear=True)

    def run(self, row, *, query_approval, original_spec):
        self.error_message = ""
        if not self.handle_medical_process(row, query_approval, original_spec):
            raise FlowError("PRODUCT_FORM_FAILED", self.error_message or "医药发品填写失败")
        if not self.publish():
            raise FlowError("PUBLISH_UNCONFIRMED", "提交后未观察到京东发品成功页面")

    def fill_basic_info(self, df):
        self.log("fill_basic_info", "开始填写商品属性")
        element = self.require('//div[@title="商品属性"]')
        element.scroll.to_see(center=True)
        self.wait_random_time()
        self.page.scroll.to_location(0, 300)
        # 商品信息
        drug_dosage_form = clean(df.get("药品剂型"))
        country = clean(df.get("国产/进口"))
        dosage_form = clean(df.get("剂型"))
        goods_type = clean(df.get("商品类别"))
        drug_type = clean(df.get("药品分类"))
        attr_fallback_text = "详情见说明书"

        def ensure_input_property_value(field_name, fallback_text, should_replace):
            xpath = product_property_content_xpath(field_name)
            if not self.find(xpath):
                return
            input_element = self.require(xpath + "//input")
            current_value = input_element.property("value") or ""
            if should_replace(current_value):
                self.log(
                    "fill_basic_info",
                    f"字段 {field_name} 触发兜底填写, 当前长度={len(current_value.strip())}, 写入={fallback_text}",
                )
                input_element.input(fallback_text, clear=True)
                self.wait_random_time()

        property_fields = [
            ("使用剂量", attr_fallback_text, False),
            ("药品剂型", drug_dosage_form, True),
            ("国产/进口", country, True),
            ("剂型", dosage_form, True),
            ("商品类别", goods_type, True),
            ("药品分类", drug_type, True),
            ("库内是否按供应商管理", "是", True),
            ("库内是否按批号管理", "是", True),
        ]

        for field_name, field_value, is_dropdown in property_fields:
            xpath = product_property_content_xpath(field_name)
            if self.find(xpath):
                self.log(
                    "fill_basic_info",
                    f"检查属性字段: {field_name}, 目标值={field_value}, 类型={'下拉' if is_dropdown else '输入'}",
                )
                content_element = self.require(xpath)
                if is_dropdown:
                    value_xpath = product_property_dropdown_value_xpath(field_name)
                    if self.find(value_xpath):
                        current_value = self.require(value_xpath).text
                    else:
                        current_value = ""
                else:
                    current_value = content_element.ele("xpath:.//input").property("value") or ""
                self.log(
                    "fill_basic_info",
                    f"字段 {field_name} 当前值: {current_value if current_value else '空'}",
                )
                if not current_value:
                    if not field_value:
                        raise FlowError("PRODUCT_ATTRIBUTE_MISSING", f"Excel 缺少药品属性：{field_name}")
                    if is_dropdown:
                        self.log("fill_basic_info", f"点击下拉字段: {field_name}")
                        self.click(product_property_dropdown_trigger_xpath(field_name))
                        self.wait_random_time()
                    else:
                        self.log("fill_basic_info", f"填写输入字段: {field_name}={field_value}")
                        content_element.ele("xpath:.//input").input(
                            field_value
                        )
                    self.wait_random_time()
                    if is_dropdown:
                        self.log("fill_basic_info", f"选择下拉字段值: {field_name}={field_value}")
                        self.click(product_property_dropdown_option_xpath(field_value))
                        self.wait_random_time()

        ensure_input_property_value(
            "使用剂量", attr_fallback_text, lambda value: not value.strip()
        )
        ensure_input_property_value(
            "储存条件", attr_fallback_text, lambda value: len(value.strip()) > 25
        )
        ensure_input_property_value(
            "存储条件", attr_fallback_text, lambda value: len(value.strip()) > 25
        )

        # 解决系统默认用法用量超长问题
        usage_xpath = product_property_content_xpath("用法用量")
        if self.find(usage_xpath):
            usage_text = self.require(
                usage_xpath + "//input"
            ).property("value") or ""
            if len(usage_text) >= 25:
                self.log(
                    "fill_basic_info",
                    f"检测到用法用量默认值过长({len(usage_text)}), 准备覆盖",
                )
                self.fill(usage_xpath + "//input", "详情请见说明书，具体情况遵医嘱。")
        self._replace_overlong_other_attributes(element, attr_fallback_text)
        self.log("fill_basic_info", "商品属性填写完成")
        return True

    def _replace_overlong_other_attributes(self, product_attributes, fallback_text):
        section = product_attributes.ele('css:[componentcode="ATTR_OTHER"]', timeout=0)
        if not section:
            return
        expand = section.ele('css:[js-expand="false"]', timeout=0)
        if expand:
            expand.click()
            self.wait_for(
                lambda: section.ele("css:.content.three-level", timeout=0),
                "未能展开京东商品的其他属性",
            )

        for field in section.eles("css:.shop-form-item-tips[max]", timeout=0):
            limit_text = field.attr("max") or ""
            if not limit_text.isdecimal() or int(limit_text) < len(fallback_text):
                continue
            input_element = field.ele(
                'css:input[type="text"]:not([readonly]):not([disabled]), '
                'textarea:not([readonly]):not([disabled])',
                timeout=0,
            )
            if not input_element or not input_element.states.is_displayed:
                continue
            value = input_element.property("value") or ""
            if len(value) > int(limit_text):
                input_element.input(fallback_text, clear=True)
                input_element.run_js("this.blur()")
                field_name = (field.attr("requiredtips") or "").removeprefix("请输入")
                self.log("fill_basic_info", f"其他属性 {field_name} 超过长度{limit_text}，已替换为{fallback_text}")

    def fill_sku_detail(self, specs):
        self.log("fill_sku_detail", f"开始填写SKU详情, 共{len(specs)}条规格")
        self.click('//div[@id="skuTable"]//button[contains(.,"其他信息")]')
        merchant_sku_item_xpath = merchant_sku_column_item_xpath()
        merchant_sku_checked_xpath = merchant_sku_checked_marker_xpath()
        merchant_sku_checkbox_xpath = merchant_sku_checkbox_input_xpath()
        self.require(merchant_sku_item_xpath)
        self.wait_random_time()
        if not self.find(merchant_sku_checked_xpath):
            self.log("fill_sku_detail", "商家SKU列未勾选，准备勾选")
            self.click(merchant_sku_checkbox_xpath)
        self.wait_random_time()

        for index, spec in enumerate(specs):
            guige = spec["规格"]
            storage = spec["库存"]
            price = spec["价格"]
            skucode = spec["商家sku"]
            self.log(
                "fill_sku_detail",
                f"填写第{index + 1}条SKU: 规格={guige}, 库存={storage}, 价格={price}, 商家sku={skucode}",
            )
            self.wait_random_time()
            # 价格及库存
            price_fields = [
                (
                    f'//tbody[@class="render-content"]//tr[@data-index={index}]//div[@class="shop-jd-price"]//input',
                    str(price),
                ),
                (
                    f'//tbody[@class="render-content"]//tr[@data-index={index}]//div[@class="shop-inventory"]//input',
                    str(storage),
                ),
                (
                    f'//tbody[@class="render-content"]//tr[@data-index={index}]//div[@class="shop-sku"]//input',
                    str(skucode),
                ),
            ]

            for xpath, value in price_fields:
                self.fill(xpath, value)
                self.wait_random_time()
        self.log("fill_sku_detail", "SKU详情填写完成")
        return True

    def handle_medical_process(self, df, query_approval, original_spec):
        common_name = df["通用名"]
        brand = df["品牌"]
        product_id = df["商品ID"]
        common_name_option_xpath = medical_select_option_xpath(common_name)
        select_empty_xpath = medical_select_empty_xpath()
        self.log(
            "handle_medical_process",
            f"开始处理医药流程: 通用名={common_name}, 品牌={brand}, 商品ID={product_id}",
        )
        self.log("handle_medical_process", "Step 1/10: 点击通用名输入框")
        self.click(
            '//form[@title="健康通用名"]//div[@class="shop-form-item-tips" and contains(.,"通用名")]//input'
        )
        self.wait_random_time()
        self.log("handle_medical_process", f"Step 2/10: 输入通用名关键词: {common_name}")
        self.fill(
            '//form[@title="健康通用名"]//div[@class="shop-form-item-tips" and contains(.,"通用名")]//input',
            common_name,
        )
        self.wait_random_time()
        self.log("handle_medical_process", "Step 3/10: 等待通用名下拉结果或空结果")
        self.wait_for(
            lambda: self.visible(common_name_option_xpath) or self.visible(select_empty_xpath),
            "查询医药发品下拉选项超时",
        )
        if self.visible(select_empty_xpath):
            self.log("handle_medical_process", "Step 3/10: 通用名下拉为空，查询失败")
            self.error_message = "通用名查询失败"
            return False
        self.wait_random_time()
        self.log("handle_medical_process", f"Step 4/10: 选择通用名: {common_name}")
        self.click(common_name_option_xpath)
        self.wait_random_time()
        self.log("handle_medical_process", "Step 5/10: 点击品牌输入框")
        self.click(
            '//form[@title="健康通用名"]//div[@class="shop-form-item-tips" and contains(.,"品牌")]//input'
        )
        self.wait_random_time()
        self.log("handle_medical_process", f"Step 6/10: 输入品牌关键词: {brand}")
        self.fill(
            '//form[@title="健康通用名"]//div[@class="shop-form-item-tips" and contains(.,"品牌")]//input',
            brand,
        )
        brand_option_xpath = medical_select_option_xpath(brand, exact=False)
        brand_highlighted_option_xpath = medical_select_highlighted_option_xpath(brand)
        self.wait_random_time()
        self.log("handle_medical_process", "Step 7/10: 等待品牌下拉结果或空结果")
        self.wait_for(
            lambda: self.visible(brand_option_xpath) or self.visible(select_empty_xpath),
            "查询医药发品下拉选项超时",
        )
        if self.visible(select_empty_xpath):
            self.log("handle_medical_process", "Step 7/10: 品牌下拉为空，不存在当前品牌")
            self.error_message = "不存在当前品牌"
            return False
        if not self.find(brand_highlighted_option_xpath):
            self.log(
                "handle_medical_process",
                "Step 7/10: 品牌候选存在，但未匹配到高亮品牌项",
            )
            self.error_message = "不存在当前品牌"
            return False
        self.wait_random_time()
        self.log("handle_medical_process", f"Step 8/10: 选择品牌: {brand}")
        self.click(brand_highlighted_option_xpath)
        self.wait_random_time()
        self.log("handle_medical_process", "Step 9/10: 点击“我知道了”并填写货号")
        if notice := self.visible('//button[normalize-space(.)="我知道了"]'):
            notice.click()
        self.wait_random_time()
        self.require('//div[@componentcode="WareItemnum"]//input').input(product_id)
        self.wait_random_time()
        self.log("handle_medical_process", "Step 9.5/10: 填写关键描述(productTag)")
        self.fill_product_tag(product_id)
        self.wait_random_time()
        self.log("handle_medical_process", "Step 10/10: 开始填写基础信息")
        if not self.fill_basic_info(df):
            self.log(
                "handle_medical_process",
                f"Step 10/10: fill_basic_info 失败, error_message={self.error_message}",
            )
            return False
        self.log("handle_medical_process", "Step 10/10: 基础信息填写完成，开始处理规格")
        if not self.rx_goods_spec(df, query_approval, original_spec):
            self.log(
                "handle_medical_process",
                f"Step 10/10: rx_goods_spec 失败, error_message={self.error_message}",
            )
            return False
        self.log("handle_medical_process", "医药流程处理完成")
        return True

    def _query_standard_product(self, approval, product_spec, manufacturer):
        drawer_xpath = standard_product_drawer_xpath()
        self.log("rx_goods_spec", f"查询标品: 批准文号={approval}, 规格={product_spec}, 厂家={manufacturer or '-'}")
        for label, value in (("批准文号", approval), ("规格", product_spec), ("生产厂家", manufacturer)):
            xpath = drawer_xpath + f'//label[normalize-space(.)="{label}"]/following-sibling::div//input'
            if value:
                self.fill(xpath, value)
            elif (field := self.visible(xpath)) and field.property("value"):
                field.clear()
        self.click(drawer_xpath + '//button[normalize-space(.)="查询"]')
        self.wait_random_time(2.5, 4)
        loading = (drawer_xpath + '//*[contains(@class,"loading-mask") or @aria-busy="true"]')
        self.wait_for(lambda: not self.visible(loading), "等待标品查询结果超时")
        return self.require(drawer_xpath)

    def _match_standard_product(self, drawer, approval, product_spec, manufacturer):
        headers = drawer.eles("xpath:.//thead/tr[last()]/th", timeout=0)
        columns = [field_key(header.text) for header in headers]
        index = {
            label: next((columns.index(name) for name in labels if name in columns), None)
            for label, labels in (
                ("批准文号", ("批准文号", "国药准字")),
                ("规格", ("产品规格", "商品规格", "规格", "包装规格")),
                ("生产厂家", ("生产厂家", "生产企业", "厂家")),
            )
        }
        expected = {"批准文号": field_key(approval), "规格": spec_key(product_spec)}
        if manufacturer:
            expected["生产厂家"] = field_key(manufacturer)
        rows = [row for row in drawer.eles("xpath:.//tbody/tr[td]", timeout=0) if row.states.is_displayed]
        if not rows:
            return None
        if any(index[label] is None for label in expected):
            raise FlowError("STD_ROW_MISS", "标品结果表未找到批准文号、规格或生产厂家列")

        matches = []
        for row in rows:
            cells = row.eles("xpath:./td", timeout=0)
            if any(index[label] >= len(cells) for label in expected):
                continue
            actual = {label: (spec_key if label == "规格" else field_key)(cells[index[label]].text)
                      for label in expected}
            if actual == expected:
                matches.append(row)
        if len(matches) > 1:
            raise FlowError("STD_ROW_AMBIGUOUS", f"多条标品的批准文号和规格一致：{approval} / {product_spec}")
        return matches[0] if matches else None

    def _select_standard_product(self, approval, product_spec, manufacturer, original_spec):
        drawer = self._query_standard_product(approval, product_spec, manufacturer)
        match = self._match_standard_product(drawer, approval, product_spec, manufacturer)
        if match is None and (fallback_spec := alternate_spec(product_spec, original_spec)):
            drawer = self._query_standard_product(approval, fallback_spec, manufacturer)
            match = self._match_standard_product(drawer, approval, product_spec, manufacturer)
        if match is None:
            raise FlowError("STD_ROW_NONE", f"未找到批准文号和规格一致的标品：{approval} / {product_spec}")
        radio = match.ele('xpath:./td[1]//input')
        if not radio or radio.click() is False:
            raise FlowError("STD_ROW_MISS", "标品已匹配，但未能勾选结果")

    def rx_goods_spec(self, df, query_approval, original_spec):
        self.log("rx_goods_spec", "开始处理处方药销售规格")
        specs = get_specs(df, self.spec_count)
        manufacturer = clean(df.get("生产厂家"))
        product_spec = clean(df.get("商品规格"))
        self.log(
            "rx_goods_spec",
            f"批准文号={query_approval}, 商品规格={product_spec}, 规格数量={len(specs)}",
        )

        for index, spec in enumerate(specs):
            guige = spec["规格"]
            self.log("rx_goods_spec", f"处理第{index + 1}条规格: {guige}")
            self.click(medical_sales_attribute_input_xpath(index))
            self.require(standard_product_drawer_xpath())
            self.log("rx_goods_spec", "标品选择弹窗已打开")
            self._select_standard_product(query_approval, product_spec, manufacturer, original_spec)
            self.wait_random_time()
            self.log("rx_goods_spec", "点击保存标品选择")
            self.click(
                standard_product_drawer_xpath() + '//button[.="保存"]'
            )
            self.wait_random_time()
            self.log("rx_goods_spec", f"填写标品设置规格值: {guige}")
            self.fill(
                standard_product_setting_input_xpath(),
                str(guige),
            )
            self.wait_random_time()
            self.log("rx_goods_spec", "确认标品设置")
            self.click(
                standard_product_setting_dialog_xpath() + '//button[.="确定"]'
            )
            self.wait_random_time(2, 4)

        # sku详情
        self.log("rx_goods_spec", "开始填写处方药SKU详情")
        if not self.fill_sku_detail(specs):
            self.log(
                "rx_goods_spec",
                f"fill_sku_detail 失败, error_message={self.error_message}",
            )
            return False
        self.log("rx_goods_spec", "处方药销售规格处理完成")
        return True

    def _find_search_keyword_input(self, timeout=5):
        """定位「…搜索关键词」输入框，找不到返回 None。

        真实 DOM（截图确认）：label 内 <span title="…搜索关键词">，与输入框
        同在 div.jd-form-item；外层容器 class 为 "shop-form-item tips"（空格分隔）。
        多候选依次尝试：span 的 title 最稳，其次 shop-form-item 容器，最后占位符。
        input 可能比相邻字段晚渲染（content 初始是 Vue 注释占位），故轮询等待，
        避免瞬时检查漏判；字段本就不存在时最多等 timeout 秒再跳过。
        """
        candidate_xpaths = (
            # 最稳：label 的 span 带 title="…搜索关键词"，上溯 jd-form-item 取 input
            '//span[contains(@title,"搜索关键词")]/ancestor::div[contains(@class,"jd-form-item")][1]//input',
            # 兜底1：shop-form-item(tips) 容器内含「搜索关键词」
            '//div[contains(@class,"shop-form-item") and contains(.,"搜索关键词")]//input',
            # 兜底2：渲染后 input 的占位符
            '//input[contains(@placeholder,"完整标题")]',
        )
        deadline = time.monotonic() + timeout
        while True:
            for xpath in candidate_xpaths:
                if element := self.visible(xpath):
                    return element
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.5)

    def fill_product_tag(self, product_id):
        """把商品详情接口的 productTag 填进「…搜索关键词」输入框。

        先看页面有没有这个输入框：没有（非药/某些类目不渲染）就直接跳过，
        不请求接口；有才调接口取 productTag 回填。接口失败只告警不中断。
        """
        input_element = self._find_search_keyword_input()
        if input_element is None:
            self.log("fill_product_tag", "页面无「搜索关键词」字段，跳过")
            return False
        try:
            response = requests.get(PRODUCT_TAG_API_URL + str(product_id), auth=_banned_auth(), timeout=10)
            response.raise_for_status()
            tag = clean((response.json() or {}).get("productTag"))
        except Exception as exc:
            self.log("fill_product_tag", f"获取 productTag 失败，跳过: {exc}")
            return False
        if not tag:
            self.log("fill_product_tag", f"商品 {product_id} 无 productTag，跳过")
            return False
        input_element.input(tag, clear=True)
        self.wait_random_time()
        self.log("fill_product_tag", f"已填写搜索关键词: {tag}")
        return True

    def _publish_block_reason(self):
        for locator in ("css:.warn-message .warn-message-item", "css:.btn-box .btn-box-tips"):
            messages = []
            for notice in self.page.eles(locator, timeout=0):
                try:
                    text = clean(notice.text) if notice.states.is_displayed else ""
                except ElementLostError:
                    continue
                if text and text not in messages:
                    messages.append(text)
            if messages:
                return " / ".join(messages)
        return ""

    def publish(self):
        self.log("publish", "开始执行提交并上架")
        self.wait_random_time()
        try:
            button = self.require(PUBLISH_BUTTON)
            if not button.states.is_enabled or button.attr("aria-disabled") == "true" or button.click() is False:
                raise FlowError("PUBLISH_CLICK_FAILED", "无法点击京东「提交并上架」按钮")
        except FlowError as exc:
            if reason := self._publish_block_reason():
                raise FlowError("PUBLISH_BLOCKED", reason) from exc
            raise
        publishtime = 15
        while True:
            if "success" in self.page.url:
                self.log("publish", f"提交成功，当前URL={self.page.url}")
                self.wait_random_time()
                break
            else:
                self.log(
                    "publish",
                    f"等待发布结果，剩余轮询次数={publishtime}, 当前URL={self.page.url}",
                )
                self.wait_random_time()
                publishtime = publishtime - 1
                if publishtime < 0:
                    if reason := self._publish_block_reason():
                        raise FlowError("PUBLISH_BLOCKED", reason)
                    self.log("publish", "提交超时，未跳转到success页面")
                    return False
        self.log("publish", "提交并上架流程完成")
        return True

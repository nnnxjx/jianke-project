"""Simulate the observed empty SKU table and quantity/unit popover lifecycle."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.keys import Keys

from src.douyin_sale import main as module


class PollWait:
    def __init__(self, *_args, **_kwargs):
        pass

    def until(self, predicate):
        for _ in range(12):
            result = predicate(None)
            if result:
                return result
        raise TimeoutException()


class Element:
    def __init__(self, page, role, *, visible=True, enabled=True):
        self.page = page
        self.role = role
        self.visible = visible
        self.enabled = enabled

    def is_displayed(self):
        return self.visible

    def is_enabled(self):
        return self.enabled

    def get_attribute(self, name):
        if name == "readonly":
            return "true" if self.role in ("package", "new-package") else None
        if name == "value":
            if self.role == "package":
                return self.page.label
            if self.role == "new-package":
                return ""
            return self.page.values.get(self.role, "")
        return None

    def click(self):
        self.page.events.append(f"click:{self.role}")
        if self.role == "package":
            self.page.popup = True
        elif self.role == "heading" and self.page.popup:
            self.page.popup = False
            if self.page.commit and self.page.values.get("quantity") == "1":
                self.page.label = f"1{self.page.unit}"
                self.page.committed = True

    def clear(self):
        self.page.values[self.role] = ""

    def send_keys(self, *keys):
        assert self.visible and self.enabled, "must not type into a hidden or disabled control"
        self.page.events.append((self.role, keys))
        if keys == (Keys.DELETE,):
            self.page.values[self.role] = ""
        elif len(keys) == 1 and keys[0] not in (Keys.TAB, Keys.ENTER):
            self.page.values[self.role] = str(keys[0])


class Page:
    def __init__(self, *, ready=False, package=True, unit="盒装", delay=0):
        self.ready = ready
        self.package = package
        self.unit = unit
        self.delay = delay
        self.popup = False
        self.commit = True
        self.committed = False
        self.label = ""
        self.values = {}
        self.events = []
        self.stale_once = False
        self.price_count = 1
        self.hidden_price = False
        self.popup_input = True

    def find_elements(self, _by, xpath):
        if "attr-column-field_price" in xpath:
            if self.stale_once:
                self.stale_once = False
                raise StaleElementReferenceException()
            if self.committed and self.delay:
                self.delay -= 1
            elif self.committed:
                self.ready = True
            rows = [Element(self, "price") for _ in range(self.price_count)] if self.ready else []
            if self.hidden_price:
                rows.insert(0, Element(self, "price", visible=False))
            return rows
        if 'placeholder="填写并新增规格值"' in xpath:
            if not self.package:
                return []
            fields = [Element(self, "package")]
            if self.committed:
                fields.append(Element(self, "new-package"))
            return fields
        if 'placeholder="请输入"' in xpath:
            return [Element(self, "quantity")] if self.popup and self.popup_input else []
        if "normalize-space" in xpath and "价格与库存" in xpath:
            return [Element(self, "heading")]
        if "attr-column-field_code" in xpath:
            return [Element(self, "code")] if self.ready else []
        if "attr-column-field_stock_info" in xpath:
            return [Element(self, "stock")] if self.ready else []
        return []

    def find_element(self, by, xpath):
        if xpath == '//div[@id="goodsEditScrollContainer-价格库存"]':
            return Element(self, "section")
        matches = self.find_elements(by, xpath)
        return next((e for e in matches if e.is_displayed() and e.is_enabled()), None)

    def execute_script(self, *_args):
        pass


@pytest.fixture
def make_bot(monkeypatch):
    monkeypatch.setattr(module, "WebDriverWait", PollWait)

    def create(page):
        bot = module.DyShelvesSelenium.__new__(module.DyShelvesSelenium)
        bot.browser = page
        bot.driver = SimpleNamespace(
            find_element=lambda xpath: page.find_element(None, xpath),
            wait_for_element=lambda xpath, *_: page.find_element(None, xpath),
        )
        bot.error_message = ""
        bot.current_item_summary = "产品ID=903972"
        bot.wait_after_ui_action = MagicMock()
        return bot

    return create


def test_regular_product_uses_existing_price_without_touching_specs(make_bot):
    page = Page(ready=True)
    bot = make_bot(page)
    assert bot.price_item("903972", "64", 0)
    assert "click:package" not in page.events
    assert page.values == {"price": "64", "code": "903972", "stock": "0"}


@pytest.mark.parametrize("unit", ["盒装", "瓶装"])
@pytest.mark.parametrize("delay", [0, 3])
def test_missing_price_commits_one_existing_package_then_waits_for_sku(make_bot, unit, delay):
    page = Page(unit=unit, delay=delay)
    bot = make_bot(page)
    assert bot.price_item("903972", "64", 0)
    assert page.label == f"1{unit}"
    assert page.values["price"] == "64"
    assert page.values["code"] == "903972"
    assert page.values["stock"] == "0"
    assert page.events.index("click:heading") < page.events.index(("price", ("64",)))
    assert page.events.count("click:package") == 1


def test_uncommitted_package_does_not_fill_price_or_stock(make_bot):
    page = Page()
    page.commit = False
    bot = make_bot(page)
    assert not bot.price_item("903972", "64", 0)
    assert "包装数量未提交或未生成价格行" in bot.error_message
    assert "price" not in page.values
    assert "code" not in page.values
    assert "stock" not in page.values


def test_missing_quantity_popover_is_reported_without_filling_price(make_bot):
    page = Page()
    page.popup_input = False
    bot = make_bot(page)
    assert not bot.price_item("903972", "64", 0)
    assert "包装数量输入框不存在" in bot.error_message
    assert "price" not in page.values


def test_multiple_price_rows_are_not_arbitrarily_overwritten(make_bot):
    page = Page(ready=True)
    page.price_count = 2
    bot = make_bot(page)
    assert not bot.price_item("903972", "64", 0)
    assert "存在多个价格行" in bot.error_message
    assert not page.values


def test_react_rerender_is_retried_before_deciding_price_is_missing(make_bot):
    page = Page(ready=True)
    page.stale_once = True
    bot = make_bot(page)
    assert bot.price_item("903972", "64", 0)
    assert "click:package" not in page.events


def test_hidden_price_does_not_bypass_required_package(make_bot):
    page = Page()
    page.hidden_price = True
    bot = make_bot(page)
    assert bot.price_item("903972", "64", 0)
    assert page.label == "1盒装"


def test_existing_submitted_package_waits_for_sku_without_adding_another(make_bot):
    page = Page(delay=3)
    page.committed = True
    page.label = "1盒装"
    bot = make_bot(page)
    assert bot.price_item("903972", "64", 0)
    assert "click:package" not in page.events


def test_existing_different_package_quantity_is_not_silently_overwritten(make_bot):
    page = Page()
    page.label = "2盒装"
    bot = make_bot(page)
    assert not bot.price_item("903972", "64", 0)
    assert "已有包装数量不是唯一的1个包装" in bot.error_message
    assert "click:package" not in page.events
    assert not page.values


def test_multiple_generated_sku_rows_stop_before_typing_price(make_bot):
    page = Page()
    page.price_count = 2
    bot = make_bot(page)
    assert not bot.price_item("903972", "64", 0)
    assert "存在多个价格行" in bot.error_message
    assert "price" not in page.values


def test_no_price_and_no_package_editor_preserves_missing_price_error(make_bot):
    page = Page(package=False)
    bot = make_bot(page)
    assert not bot.price_item("903972", "64", 0)
    assert bot.error_message == "商品提交失败,价格输入框不存在"


def test_detail_stops_before_delivery_and_publish_if_package_does_not_commit(make_bot):
    page = Page()
    page.commit = False
    bot = make_bot(page)
    bot.close_modal = MagicMock()
    bot.read_required_text = MagicMock(return_value="神度")
    bot.read_required_value = MagicMock(side_effect=["枸橼酸西地那非片", "50mg*14片"])
    bot.upload_imgs = MagicMock(return_value=True)
    bot.delivery = MagicMock(return_value=True)
    bot.submit_product = MagicMock(return_value=True)
    type_sku = bot.clear_and_type
    bot.clear_and_type = MagicMock(
        side_effect=lambda xpath, *args, **kwargs: (
            True if "商品标题" in xpath else type_sku(xpath, *args, **kwargs)
        )
    )

    assert not bot.detail("903972", ["image.jpg"], "64")
    assert "包装数量未提交或未生成价格行" in bot.error_message
    bot.delivery.assert_not_called()
    bot.submit_product.assert_not_called()

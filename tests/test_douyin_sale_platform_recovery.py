from types import SimpleNamespace
from unittest.mock import Mock, patch

import pandas as pd
import pytest
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException

from src.douyin_sale import main as module


LIST_URL = "https://fxg.jinritemai.com/ffa/g/spu-record?type=create"


class PollWait:
    def __init__(self, *_args, **_kwargs):
        pass

    def until(self, predicate):
        for _ in range(8):
            result = predicate(None)
            if result:
                return result
        raise TimeoutException()


class Input:
    def __init__(self, *, visible=True, enabled=True):
        self.visible = visible
        self.enabled = enabled

    def is_displayed(self):
        return self.visible

    def is_enabled(self):
        return self.enabled

    def get_attribute(self, _name):
        return None


class Browser:
    def __init__(self):
        self.tabs = {"unrelated": "https://example.com/", "list": LIST_URL}
        self.current_window_handle = "unrelated"
        self.search = Input()
        self.query = Input()
        self.delay = 0
        self.stale_once = False
        self.closed = []
        self.switched = []
        self.navigated = []
        self.switch_to = SimpleNamespace(window=self.switch, new_window=self.new_window)
        self.quit = Mock()

    @property
    def window_handles(self):
        return list(self.tabs)

    @property
    def current_url(self):
        return self.tabs[self.current_window_handle]

    def switch(self, handle):
        assert handle in self.tabs
        self.switched.append(handle)
        self.current_window_handle = handle

    def new_window(self, kind):
        assert kind == "tab"
        handle = f"recovered-{len(self.tabs)}"
        self.tabs[handle] = "about:blank"
        self.switch(handle)

    def get(self, url):
        self.navigated.append((self.current_window_handle, url))
        self.tabs[self.current_window_handle] = url

    def close(self):
        self.closed.append(self.current_window_handle)
        del self.tabs[self.current_window_handle]
        self.current_window_handle = next(iter(self.tabs), None)

    def find_elements(self, _by, xpath):
        if "ecom-g-sp-input" in xpath:
            if self.stale_once:
                self.stale_once = False
                raise StaleElementReferenceException()
            if self.delay:
                self.delay -= 1
                return []
            return [self.search]
        if "查询" in xpath:
            return [self.query]
        return []


@pytest.fixture
def bot(monkeypatch):
    monkeypatch.setattr(module, "WebDriverWait", PollWait)
    value = module.DyShelvesSelenium.__new__(module.DyShelvesSelenium)
    value.browser = Browser()
    value.wait = PollWait()
    value.driver = SimpleNamespace(wait_for_element=lambda *_: object())
    value.platform_window_handle = "list"
    value.edit_window_handle = None
    value.platform_unavailable = False
    value.platform_failure_reason = ""
    value.error_message = ""
    value.current_item_summary = ""
    value.wait_for_xpath = Mock(return_value=object())
    value.try_click = Mock(return_value=True)
    value.clear_and_type = Mock(return_value=True)
    value.log_step = Mock()
    return value


def test_ready_list_uses_saved_window_not_first_window_and_does_not_refresh(bot):
    bot.prepare_platform_page = Mock()
    assert bot.ensure_platform_page_ready()
    assert bot.browser.current_window_handle == "list"
    bot.prepare_platform_page.assert_not_called()
    assert not bot.browser.closed


def test_delayed_and_rebuilt_search_is_waited_for_without_refresh(bot):
    bot.browser.delay = 2
    bot.browser.stale_once = True
    bot.prepare_platform_page = Mock()
    assert bot.ensure_platform_page_ready()
    bot.prepare_platform_page.assert_not_called()


@pytest.mark.parametrize("problem", ["hidden", "disabled", "wrong-url", "query-disabled"])
def test_unready_list_has_exactly_one_recovery_attempt(bot, problem):
    if problem == "hidden":
        bot.browser.search.visible = False
    elif problem == "disabled":
        bot.browser.search.enabled = False
    elif problem == "query-disabled":
        bot.browser.query.enabled = False
    else:
        bot.browser.tabs["list"] = "https://fxg.jinritemai.com/login/common"
    bot.prepare_platform_page = Mock(return_value=False)
    assert not bot.ensure_platform_page_ready()
    bot.prepare_platform_page.assert_called_once_with()
    assert bot.platform_unavailable


def test_recovery_requires_ready_search_before_reporting_success(bot):
    bot.browser.search.enabled = False

    def restore():
        bot.browser.search.enabled = True
        bot.browser.tabs[bot.browser.current_window_handle] = LIST_URL
        return True

    bot.prepare_platform_page = Mock(side_effect=restore)
    assert bot.ensure_platform_page_ready()
    bot.prepare_platform_page.assert_called_once_with()
    assert not bot.platform_unavailable


def test_recovery_does_not_trust_navigation_success_without_ready_search(bot):
    bot.browser.search.visible = False
    bot.prepare_platform_page = Mock(return_value=True)
    assert not bot.ensure_platform_page_ready()
    bot.prepare_platform_page.assert_called_once_with()
    assert bot.platform_unavailable


def test_missing_list_creates_new_dedicated_tab_without_navigating_other_tabs(bot):
    del bot.browser.tabs["list"]
    bot.prepare_platform_page = Mock(side_effect=lambda: (
        bot.browser.get(LIST_URL) or True
    ))
    assert bot.ensure_platform_page_ready()
    assert bot.platform_window_handle.startswith("recovered-")
    assert bot.browser.tabs["unrelated"] == "https://example.com/"
    assert bot.browser.navigated[0][0] != "unrelated"


def test_return_closes_only_owned_editor_and_preserves_product_error(bot):
    bot.browser.tabs["editor"] = "https://fxg.jinritemai.com/ffa/g/create"
    bot.browser.tabs["another"] = "https://example.org/"
    bot.browser.current_window_handle = "another"
    bot.edit_window_handle = "editor"
    bot.error_message = "商品提交失败,价格输入框不存在"
    assert bot.return_to_platform_page()
    assert bot.browser.closed == ["editor"]
    assert bot.browser.current_window_handle == "list"
    assert bot.error_message == "商品提交失败,价格输入框不存在"


def test_return_failure_does_not_replace_product_result(bot):
    bot.browser.tabs["editor"] = "https://fxg.jinritemai.com/ffa/g/create"
    bot.edit_window_handle = "editor"
    bot.error_message = "商品提交失败,主图上传未完成"

    def fail():
        bot.error_message = "列表恢复失败"
        bot.platform_unavailable = True
        return False

    bot.ensure_platform_page_ready = Mock(side_effect=fail)
    assert not bot.return_to_platform_page()
    assert bot.error_message == "商品提交失败,主图上传未完成"
    assert bot.platform_unavailable


def test_editor_close_failure_stops_batch_without_rewriting_success(bot):
    bot.browser.tabs["editor"] = "https://fxg.jinritemai.com/ffa/g/create"
    bot.edit_window_handle = "editor"
    bot.browser.close = Mock(side_effect=RuntimeError("close failed"))
    bot.ensure_platform_page_ready = Mock()
    assert not bot.return_to_platform_page()
    assert bot.error_message == ""
    assert bot.platform_unavailable
    bot.ensure_platform_page_ready.assert_not_called()


def test_initialization_records_actual_list_window(bot):
    bot.browser.switch("list")
    bot.platform_window_handle = None
    assert bot.prepare_platform_page()
    assert bot.platform_window_handle == "list"


def test_search_checks_list_before_reading_product_information(bot, monkeypatch):
    fetch = Mock(return_value=None)
    monkeypatch.setattr(module.service, "getProduct", fetch)
    # The old initial locator would fail on the unrelated current tab.
    bot.wait_for_xpath = Mock(return_value=None)
    assert not bot.process_single_product("6938711900033", "70921", "23.9", "10片")
    fetch.assert_called_once_with("70921")
    assert bot.browser.current_window_handle == "list"
    assert bot.error_message == "商品提交失败,未获取到商品资料"


def test_failed_search_recovery_stops_before_fetching_product(bot, monkeypatch):
    fetch = Mock()
    monkeypatch.setattr(module.service, "getProduct", fetch)
    bot.browser.search.enabled = False
    bot.prepare_platform_page = Mock(return_value=False)
    assert not bot.process_single_product("6938711900033", "70921", "23.9", "10片")
    assert bot.platform_unavailable
    assert bot.error_message == "商品提交失败,标品搜索框不存在"
    fetch.assert_not_called()
    bot.clear_and_type.assert_not_called()


@pytest.mark.parametrize("succeeded", [True, False])
def test_product_uses_new_editor_by_handle_difference_then_restores_list(bot, monkeypatch, succeeded):
    monkeypatch.setattr(module.service, "getProduct", Mock(return_value={
        "images": ["image.jpg"], "product": {"packing": "10片"},
    }))
    monkeypatch.setattr(module.base, "getItemImages", Mock(return_value=["image.jpg"]))

    def click(xpath):
        if "发布商品" in xpath:
            # New handles are not guaranteed to be last in Selenium's list.
            bot.browser.tabs = {"editor": "https://fxg.jinritemai.com/ffa/g/create", **bot.browser.tabs}
        return True

    def detail(*_args):
        assert bot.browser.current_window_handle == "editor"
        if not succeeded:
            bot.error_message = "商品提交失败,主图上传未完成"
        return succeeded

    bot.try_click = Mock(side_effect=click)
    bot.detail = Mock(side_effect=detail)
    assert bot.process_single_product("6938711900033", "70921", "23.9", "10片") is succeeded
    bot.detail.assert_called_once_with("70921", ["image.jpg"], "23.9")
    assert bot.browser.closed == ["editor"]
    assert bot.browser.current_window_handle == "list"
    assert bot.browser.tabs["unrelated"] == "https://example.com/"
    assert bot.edit_window_handle is None
    assert not bot.platform_unavailable
    assert bot.error_message == ("" if succeeded else "商品提交失败,主图上传未完成")


@pytest.mark.parametrize("last_succeeded", [True, False])
def test_unrecoverable_page_stops_batch_and_flushes_pending_rows(bot, last_succeeded):
    frame = pd.DataFrame([
        {"产品ID": str(i), "SPU": str(i), "价格": "23.9", "规格": "10片", "结果": ""}
        for i in (1, 2, 3)
    ])
    bot.excel_file = "dummy.xlsx"
    bot.prepare_platform_page = Mock(return_value=True)
    preflight = Mock(shop_name="测试店铺")
    preflight.check.return_value = SimpleNamespace(allowed=True)

    def process(spu, *_args):
        if spu == "2":
            bot.platform_unavailable = True
            bot.platform_failure_reason = "列表恢复失败"
            bot.error_message = "商品提交失败,标品搜索框不存在" if not last_succeeded else ""
            return last_succeeded
        return True

    bot.process_single_product = Mock(side_effect=process)
    with (
        patch.object(module.base, "readFiles", return_value=frame),
        patch.object(module.base, "writeFiles") as write,
        patch.object(module, "make_preflight", return_value=preflight),
        patch.object(module, "check_one_product", return_value=(True, "")),
    ):
        bot.start()
    assert bot.process_single_product.call_count == 2
    assert frame.at[0, "结果"] == "商品提交成功"
    assert frame.at[1, "结果"] == (
        "商品提交成功" if last_succeeded else "商品提交失败,标品搜索框不存在"
    )
    assert frame.at[2, "结果"] == ""
    write.assert_called_once_with("dummy.xlsx", frame)
    bot.browser.quit.assert_called_once_with()

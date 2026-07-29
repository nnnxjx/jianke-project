import math
from dataclasses import FrozenInstanceError

import pytest
from selenium.common.exceptions import NoSuchElementException, TimeoutException
from selenium.webdriver.common.keys import Keys

from src.tmall_sale import main as tmall_main
from src.tmall_sale import normalized_search as normalized_search_module
from src.tmall_sale.main import TmallShelve
from src.tmall_sale.normalized_search import (
    NORMALIZE_API_URL,
    NormalizationError,
    NormalizedProduct,
    build_fallback_query,
    extract_brand,
    is_strict_match,
    normalize_title,
    parse_normalized_product,
)


class ImmediateWait:
    def __init__(self, *_args, **_kwargs):
        pass

    def until(self, _condition):
        return object()


class FakeCategoryBrowser:
    def __init__(self):
        self.urls = []
        self.scripts = []

    def get(self, url):
        self.urls.append(url)

    def execute_script(self, script):
        self.scripts.append(script)


class FakeCategoryDriver:
    def isAlertPersent(self):
        return False

    def doesWebElementExist(self, _xpath):
        return False


class FakeSpu:
    def __init__(self, class_name):
        self.class_name = class_name

    def get_attribute(self, name):
        assert name == "class"
        return self.class_name


class FakeCardElement:
    def __init__(self, text=""):
        self.text = text
        self.click_calls = 0
        self.click_error = None

    def click(self):
        self.click_calls += 1
        if self.click_error:
            raise self.click_error


class FakeProductCard:
    TITLE_XPATH = './/div[contains(@class,"card-title")]'
    SELECT_XPATH = './/label[contains(@class,"next-checkbox-wrapper")]'
    RADIO_SELECT_XPATH = './/label[contains(@class,"next-radio-wrapper")]'

    def __init__(self, title=None, *, selectable=True, click_error=None):
        self.title = None if title is None else FakeCardElement(title)
        self.label = FakeCardElement() if selectable else None
        if self.label:
            self.label.click_error = click_error

    def find_elements(self, _by, xpath):
        if xpath == self.TITLE_XPATH:
            return [self.title] if self.title is not None else []
        if xpath == self.SELECT_XPATH:
            return [self.label] if self.label is not None else []
        if xpath == self.RADIO_SELECT_XPATH:
            return []
        raise AssertionError(f"unexpected card xpath: {xpath}")


class FakeRadioProductCard(FakeProductCard):
    def find_elements(self, _by, xpath):
        if xpath == self.TITLE_XPATH:
            return [self.title] if self.title is not None else []
        if xpath == self.SELECT_XPATH:
            return []
        if xpath == self.RADIO_SELECT_XPATH:
            return [self.label] if self.label is not None else []
        raise AssertionError(f"unexpected card xpath: {xpath}")


class FakeFallbackBrowser:
    def __init__(self, cards=()):
        self.cards = list(cards)
        self.scripts = []

    def find_elements(self, _by, xpath):
        assert xpath == tmall_main.PRODUCT_CARD_XPATH
        return self.cards

    def execute_script(self, script, element):
        self.scripts.append((script, element))
        if ".click()" in script:
            element.click()


def make_fallback_subject(monkeypatch, cards=(), *, next_button=object()):
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = FakeFallbackBrowser(cards)
    subject.error_message = ""
    traces = []
    submitted = []
    submit_random_waits = []
    confirmed = []
    waits = []
    page_waits = []
    subject.trace = traces.append
    def fake_submit(text, *, random_wait=False):
        submitted.append(text)
        submit_random_waits.append(random_wait)

    subject._submit_category_search = fake_submit
    subject._wait_next_enabled = lambda timeout=5: waits.append(timeout) or next_button
    subject._click_next = confirmed.append
    subject._random_page_wait = lambda: page_waits.append("wait")
    normalized = []

    def fake_normalize(text):
        normalized.append(text)
        return NormalizedProduct("益民", "谷维素片", "10mg*100片")

    monkeypatch.setattr(normalized_search_module, "normalize_title", fake_normalize)
    return subject, {
        "submitted": submitted,
        "submit_random_waits": submit_random_waits,
        "confirmed": confirmed,
        "waits": waits,
        "page_waits": page_waits,
        "normalized": normalized,
        "traces": traces,
    }


class FakeBoundaryElement:
    def __init__(
        self,
        *,
        element_id=None,
        text="",
        class_name="",
        loading=False,
        enabled=True,
        terminal=None,
    ):
        self.id = element_id
        self.text = text
        self.class_name = class_name
        self.loading = loading
        self.enabled = enabled
        self.terminal = terminal
        self.clear_calls = 0
        self.sent_keys = []
        self.click_calls = 0
        self.on_click = None

    def clear(self):
        self.clear_calls += 1

    def send_keys(self, value):
        self.sent_keys.append(value)

    def click(self):
        self.click_calls += 1
        if self.on_click:
            self.on_click()

    def get_attribute(self, name):
        return {
            "aria-busy": "true" if self.loading else "false",
            "class": self.class_name,
            "innerHTML": self.text,
        }.get(name)

    def is_displayed(self):
        return True

    def is_enabled(self):
        return self.enabled


class FakeControlledSearchInput:
    def __init__(self, value):
        self.value = value
        self.events = []
        self.clear_calls = 0
        self.selection_active = False

    def clear(self):
        self.events.append(("clear",))
        self.clear_calls += 1

    def click(self):
        self.events.append(("click",))

    def send_keys(self, value):
        self.events.append(("send_keys", value))
        if value == Keys.CONTROL + "a":
            self.selection_active = True
        elif self.selection_active:
            self.value = value
            self.selection_active = False
        else:
            self.value += value


class FakeBoundaryBrowser:
    SEARCH_INPUT = '//span[contains(@class,"header-search")]//input'
    SEARCH_BUTTON = '//span[contains(@class,"next-input-group-addon")]//button'
    RESULT_CONTAINER = '//div[contains(@class,"sell-component-general-category-search-result")]'
    SPU_RESULT = RESULT_CONTAINER + '//div[contains(@class,"sell-component-general-category-result-spu")]'
    PRODUCT_CARD = RESULT_CONTAINER + '//div[contains(@class,"sell-component-general-category-product-card")]'
    EMPTY_VIEW = RESULT_CONTAINER + '//*[normalize-space(.)="暂无内容"]'
    NEXT_BUTTON = '//div[contains(@class,"sell-component-general-category-footer")]//div[contains(@class,"right-bar")]//button'

    def __init__(
        self,
        *,
        initial_result=None,
        submitted_results=(),
        mutation_versions=(),
        next_button=None,
        max_polls=10,
        search_input=None,
    ):
        self.search_input = search_input if search_input is not None else FakeBoundaryElement()
        self.search_button = FakeBoundaryElement()
        self.search_button.on_click = self._mark_submitted
        self.initial_result = initial_result
        self.submitted_results = list(submitted_results)
        self.mutation_versions = list(mutation_versions)
        self.next_button = next_button
        self.max_polls = max_polls
        self.submitted = False
        self.result_reads_after_click = 0
        self.last_result = initial_result
        self.wait_timeouts = []
        self.next_button_lookups = 0
        self.observer_installs = 0
        self.mutation_version_reads = 0

    def _mark_submitted(self):
        self.submitted = True

    def _current_result(self):
        if not self.submitted:
            result = self.initial_result
        elif self.submitted_results:
            index = min(self.result_reads_after_click, len(self.submitted_results) - 1)
            result = self.submitted_results[index]
            self.result_reads_after_click += 1
        else:
            result = None
        self.last_result = result
        return result

    def find_element(self, _by, xpath):
        if xpath == self.SEARCH_INPUT:
            return self.search_input
        if xpath == self.SEARCH_BUTTON:
            return self.search_button
        if xpath == self.RESULT_CONTAINER:
            result = self._current_result()
            if result is not None:
                return result
        if xpath == self.NEXT_BUTTON:
            self.next_button_lookups += 1
            if self.next_button is not None:
                return self.next_button
        raise NoSuchElementException(xpath)

    def find_elements(self, _by, xpath):
        if xpath == self.RESULT_CONTAINER:
            result = self._current_result()
            return [result] if result is not None else []
        if xpath == self.SPU_RESULT:
            return [FakeBoundaryElement()] if self.last_result and self.last_result.terminal == "spu" else []
        if xpath == self.PRODUCT_CARD:
            return [FakeBoundaryElement()] if self.last_result and self.last_result.terminal == "card" else []
        if xpath == self.EMPTY_VIEW:
            return [FakeBoundaryElement()] if self.last_result and self.last_result.terminal == "empty" else []
        if "loading" in xpath:
            return [FakeBoundaryElement()] if self.last_result and self.last_result.loading else []
        return []

    def execute_script(self, script, *_args):
        if "new MutationObserver" in script:
            self.observer_installs += 1
            return True
        if "__tmallCategorySearchState.version" in script:
            index = min(self.mutation_version_reads, len(self.mutation_versions) - 1)
            self.mutation_version_reads += 1
            return self.mutation_versions[index] if self.mutation_versions else 0
        raise AssertionError("unexpected category boundary script")


class PollingWait:
    def __init__(self, driver, timeout):
        self.driver = driver
        driver.wait_timeouts.append(timeout)

    def until(self, condition):
        for _ in range(self.driver.max_polls):
            value = condition(self.driver)
            if value:
                return value
        raise TimeoutException("fake wait exhausted")


def make_search_subject(monkeypatch, *, spu, next_button):
    monkeypatch.setattr(tmall_main, "WebDriverWait", ImmediateWait)
    monkeypatch.setattr(tmall_main.time, "sleep", lambda _seconds: None)
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = FakeCategoryBrowser()
    subject.driver = FakeCategoryDriver()
    calls = {"submitted": [], "fallback": [], "waited": [], "clicked": [], "normalized": []}
    subject._submit_category_search = lambda text: calls["submitted"].append(text)
    subject._find_spu_result = lambda: spu
    subject._wait_next_enabled = lambda timeout=5: calls["waited"].append(timeout) or next_button
    subject._click_next = lambda button=None: calls["clicked"].append(button)
    subject._fallback_search = lambda row: calls["fallback"].append(row) or False
    monkeypatch.setattr(
        "src.tmall_sale.normalized_search.normalize_title",
        lambda text: calls["normalized"].append(text),
    )
    return subject, calls


def test_search_uses_usable_barcode_result_without_fallback_or_normalization(monkeypatch):
    next_button = object()
    subject, calls = make_search_subject(
        monkeypatch,
        spu=FakeSpu("sell-component-general-category-result-spu result-item"),
        next_button=next_button,
    )

    result = subject.search({"条码": "6901234567890", "商品名称": "维生素片", "规格": "10mg*100片"})

    assert result is True
    assert calls == {
        "submitted": ["6901234567890"],
        "fallback": [],
        "waited": [5],
        "clicked": [next_button],
        "normalized": [],
    }


def test_search_falls_back_once_when_barcode_has_no_spu(monkeypatch):
    subject, calls = make_search_subject(monkeypatch, spu=None, next_button=object())
    row = {"条码": "6901234567890", "商品名称": "维生素片", "规格": "10mg*100片"}

    result = subject.search(row)

    assert result is False
    assert calls["fallback"] == [row]
    assert calls["clicked"] == []


def test_search_falls_back_once_when_barcode_spu_is_readonly(monkeypatch):
    subject, calls = make_search_subject(
        monkeypatch,
        spu=FakeSpu("sell-component-general-category-result-spu result-item readonly"),
        next_button=object(),
    )

    result = subject.search({"条码": "6901234567890", "商品名称": "维生素片", "规格": "10mg*100片"})

    assert result is False
    assert len(calls["fallback"]) == 1
    assert calls["waited"] == []
    assert calls["clicked"] == []


def test_search_falls_back_once_when_next_button_stays_disabled(monkeypatch):
    subject, calls = make_search_subject(
        monkeypatch,
        spu=FakeSpu("sell-component-general-category-result-spu result-item"),
        next_button=None,
    )

    result = subject.search({"条码": "6901234567890", "商品名称": "维生素片", "规格": "10mg*100片"})

    assert result is False
    assert len(calls["fallback"]) == 1
    assert calls["waited"] == [5]
    assert calls["clicked"] == []


@pytest.mark.parametrize(
    "row",
    [
        {"商品名称": "", "规格": "   "},
        {"商品名称": math.nan, "规格": None},
    ],
)
def test_fallback_rejects_blank_query_before_search_or_normalization(monkeypatch, row):
    subject, calls = make_fallback_subject(monkeypatch)

    result = subject._fallback_search(row)

    assert result is False
    assert subject.error_message == "备用搜索条件为空：商品名称和规格均为空"
    assert calls["submitted"] == []
    assert calls["normalized"] == []
    assert calls["confirmed"] == []


def test_fallback_submits_clean_name_and_spec_once_and_normalizes_source_once(monkeypatch):
    card = FakeProductCard("展示标题")
    next_button = object()
    subject, calls = make_fallback_subject(monkeypatch, [card], next_button=next_button)

    result = subject._fallback_search({"商品名称": "  谷维素片（益民） ", "规格": " 10mg*100片 "})

    assert result is True
    assert calls["submitted"] == ["谷维素片（益民） 10mg*100片"]
    assert calls["submit_random_waits"] == [True]
    assert calls["normalized"] == ["谷维素片（益民） 10mg*100片", "展示标题"]
    assert calls["confirmed"] == [next_button]
    assert calls["page_waits"] == ["wait"] * 4


def test_fallback_ignores_untitled_cards_and_checks_titled_cards_in_display_order(monkeypatch):
    untitled = FakeProductCard(None)
    blank = FakeProductCard("   ")
    first = FakeProductCard("first candidate")
    match = FakeProductCard("exact candidate")
    later = FakeProductCard("later candidate")
    subject, calls = make_fallback_subject(monkeypatch, [untitled, blank, first, match, later])
    products = {
        "source product spec": NormalizedProduct("益民", "谷维素片", "10mg*100片"),
        "first candidate": NormalizedProduct("益民", "谷维素片", "20mg*100片"),
        "exact candidate": NormalizedProduct("益民", "谷维素片", "10mg*100片"),
        "later candidate": NormalizedProduct("益民", "谷维素片", "10mg*100片"),
    }

    def fake_normalize(text):
        calls["normalized"].append(text)
        return products[text]

    monkeypatch.setattr(normalized_search_module, "normalize_title", fake_normalize)

    result = subject._fallback_search({"商品名称": "source product", "规格": "spec"})

    assert result is True
    assert calls["normalized"] == ["source product spec", "first candidate", "exact candidate"]
    assert first.label.click_calls == 0
    assert match.label.click_calls == 1
    assert later.label.click_calls == 0
    assert calls["waits"] == [5]


def test_fallback_returns_no_match_without_clicking_any_card(monkeypatch):
    cards = [FakeProductCard("partial candidate"), FakeProductCard("wrong candidate")]
    subject, calls = make_fallback_subject(monkeypatch, cards)
    products = {
        "source spec": NormalizedProduct("益民", "谷维素片", "10mg*100片"),
        "partial candidate": NormalizedProduct("益民", "谷维素片", "10mg*100片大包装"),
        "wrong candidate": NormalizedProduct("其他", "谷维素片", "10mg*100片"),
    }
    monkeypatch.setattr(
        normalized_search_module,
        "normalize_title",
        lambda text: calls["normalized"].append(text) or products[text],
    )

    result = subject._fallback_search({"商品名称": "source", "规格": "spec"})

    assert result is False
    assert subject.error_message == "备用搜索未找到品牌、通用名和规格完全一致的标品"
    assert [card.label.click_calls for card in cards] == [0, 0]
    assert calls["confirmed"] == []


@pytest.mark.parametrize("cards", [[], [FakeProductCard(None), FakeProductCard("   ")]])
def test_fallback_rejects_results_without_titled_product_cards(monkeypatch, cards):
    subject, calls = make_fallback_subject(monkeypatch, cards)

    result = subject._fallback_search({"商品名称": "谷维素片", "规格": "10mg*100片"})

    assert result is False
    assert subject.error_message == "备用搜索未找到带标题的标品卡片"
    assert calls["normalized"] == []
    assert calls["confirmed"] == []


def test_fallback_search_timeout_fails_without_inspecting_stale_cards(monkeypatch):
    card = FakeProductCard("stale candidate")
    subject, calls = make_fallback_subject(monkeypatch, [card])

    def fail_search(_query, *, random_wait=False):
        assert random_wait is True
        raise TimeoutException("results did not settle")

    subject._submit_category_search = fail_search

    result = subject._fallback_search({"商品名称": "谷维素片", "规格": "10mg*100片"})

    assert result is False
    assert subject.error_message == "备用搜索失败：未获得新的稳定搜索结果"
    assert calls["normalized"] == []
    assert card.label.click_calls == 0
    assert calls["confirmed"] == []


def test_fallback_source_normalization_failure_selects_nothing(monkeypatch):
    card = FakeProductCard("candidate")
    subject, calls = make_fallback_subject(monkeypatch, [card])

    def fail_normalize(text):
        calls["normalized"].append(text)
        raise NormalizationError("service unavailable")

    monkeypatch.setattr(normalized_search_module, "normalize_title", fail_normalize)

    result = subject._fallback_search({"商品名称": "source", "规格": "spec"})

    assert result is False
    assert subject.error_message == "备用搜索源商品标准化失败"
    assert calls["normalized"] == ["source spec"]
    assert card.label.click_calls == 0
    assert calls["confirmed"] == []


def test_fallback_candidate_normalization_failure_stops_immediately(monkeypatch):
    failed = FakeProductCard("bad candidate")
    later = FakeProductCard("later candidate")
    subject, calls = make_fallback_subject(monkeypatch, [failed, later])

    def normalize(text):
        calls["normalized"].append(text)
        if text == "bad candidate":
            raise NormalizationError("invalid candidate payload")
        return NormalizedProduct("益民", "谷维素片", "10mg*100片")

    monkeypatch.setattr(normalized_search_module, "normalize_title", normalize)

    result = subject._fallback_search({"商品名称": "source", "规格": "spec"})

    assert result is False
    assert subject.error_message == "备用搜索候选商品标准化失败：bad candidate"
    assert calls["normalized"] == ["source spec", "bad candidate"]
    assert failed.label.click_calls == 0
    assert later.label.click_calls == 0
    assert calls["confirmed"] == []


@pytest.mark.parametrize(
    "card,error_message",
    [
        (FakeProductCard("exact candidate", selectable=False), "备用搜索标品不存在"),
        (
            FakeProductCard("exact candidate", click_error=RuntimeError("intercepted")),
            "备用搜索标品选择失败",
        ),
    ],
)
def test_fallback_matched_card_selection_failure_never_confirms(
    monkeypatch, card, error_message
):
    subject, calls = make_fallback_subject(monkeypatch, [card])

    result = subject._fallback_search({"商品名称": "source", "规格": "spec"})

    assert result is False
    assert subject.error_message == error_message
    assert calls["waits"] == []
    assert calls["confirmed"] == []


def test_fallback_selects_matching_radio_card(monkeypatch):
    card = FakeRadioProductCard("白云湖 20mg*42粒*1瓶/盒 奥美拉唑肠溶胶囊")
    next_button = object()
    subject, calls = make_fallback_subject(monkeypatch, [card], next_button=next_button)

    result = subject._fallback_search(
        {"商品名称": "白云湖 奥美拉唑肠溶胶囊 20mg*42粒", "规格": "20mg*42粒"}
    )

    assert result is True
    assert card.label.click_calls == 1
    assert calls["waits"] == [5]
    assert calls["confirmed"] == [next_button]


def test_fallback_selected_card_requires_enabled_footer_before_confirmation(monkeypatch):
    card = FakeProductCard("exact candidate")
    subject, calls = make_fallback_subject(monkeypatch, [card], next_button=None)

    result = subject._fallback_search({"商品名称": "source", "规格": "spec"})

    assert result is False
    assert card.label.click_calls == 1
    assert calls["waits"] == [5]
    assert calls["confirmed"] == []
    assert subject.error_message == "备用搜索确认失败：下一步按钮未启用"


def test_fallback_next_click_failure_returns_confirmation_error(monkeypatch):
    card = FakeProductCard("exact candidate")
    subject, calls = make_fallback_subject(monkeypatch, [card])

    def fail_confirm(_button):
        raise RuntimeError("button intercepted")

    subject._click_next = fail_confirm

    result = subject._fallback_search({"商品名称": "source", "规格": "spec"})

    assert result is False
    assert card.label.click_calls == 1
    assert subject.error_message == "备用搜索确认失败：无法点击下一步"
    assert calls["confirmed"] == []


def test_submit_category_search_rejects_unchanged_visible_result(monkeypatch):
    old_result = FakeBoundaryElement(element_id="old", text="old barcode result", terminal="spu")
    browser = FakeBoundaryBrowser(
        initial_result=old_result,
        submitted_results=[old_result, old_result, old_result],
        mutation_versions=[0, 0, 0],
        max_polls=3,
    )
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = browser
    monkeypatch.setattr(tmall_main, "WebDriverWait", PollingWait)
    monkeypatch.setattr(tmall_main.time, "sleep", lambda _seconds: None)

    with pytest.raises(TimeoutException, match="fake wait exhausted"):
        subject._submit_category_search("new product")

    assert browser.search_input.clear_calls == 0
    assert browser.search_input.sent_keys == [Keys.CONTROL + "a", "new product"]
    assert browser.search_input.click_calls == 1
    assert browser.search_button.click_calls == 1
    assert browser.result_reads_after_click == 3


def test_submit_category_search_replaces_existing_value_with_ctrl_a(monkeypatch):
    query = "vitamin tablets 10mg 100 count"
    search_input = FakeControlledSearchInput("6901234567890")
    old_result = FakeBoundaryElement(element_id="old", text="old barcode result", terminal="spu")
    terminal_result = FakeBoundaryElement(element_id="new", text="new fallback result", terminal="card")
    browser = FakeBoundaryBrowser(
        initial_result=old_result,
        submitted_results=[terminal_result, terminal_result],
        mutation_versions=[1, 1],
        max_polls=2,
        search_input=search_input,
    )
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = browser
    monkeypatch.setattr(tmall_main, "WebDriverWait", PollingWait)

    subject._submit_category_search(query)

    assert search_input.value == query
    assert search_input.clear_calls == 0
    assert search_input.events == [
        ("click",),
        ("send_keys", Keys.CONTROL + "a"),
        ("send_keys", query),
    ]
    assert ("send_keys", Keys.DELETE) not in search_input.events


def test_fallback_category_search_randomly_waits_between_page_operations(monkeypatch):
    query = "谷维素片（益民） 10mg*100片"
    old_result = FakeBoundaryElement(element_id="old", text="old barcode result", terminal="spu")
    terminal_result = FakeBoundaryElement(element_id="new", text="new fallback result", terminal="card")
    browser = FakeBoundaryBrowser(
        initial_result=old_result,
        submitted_results=[terminal_result, terminal_result],
        mutation_versions=[1, 1],
        max_polls=2,
    )
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = browser
    waits = []
    subject._random_page_wait = lambda: waits.append("wait")
    monkeypatch.setattr(tmall_main, "WebDriverWait", PollingWait)

    subject._submit_category_search(query, random_wait=True)

    assert waits == ["wait"] * 6


def test_submit_category_search_waits_for_stable_non_loading_terminal_result(monkeypatch):
    old_result = FakeBoundaryElement(element_id="old", text="old barcode result", terminal="spu")
    loading_result = FakeBoundaryElement(
        element_id="new",
        text="暂无内容",
        class_name="next-loading next-loading-show",
        loading=True,
    )
    terminal_result = FakeBoundaryElement(element_id="new", text="暂无内容", terminal="empty")
    browser = FakeBoundaryBrowser(
        initial_result=old_result,
        submitted_results=[
            old_result,
            loading_result,
            loading_result,
            terminal_result,
            terminal_result,
        ],
        mutation_versions=[0, 1, 1, 2, 2],
        max_polls=5,
    )
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = browser
    monkeypatch.setattr(tmall_main, "WebDriverWait", PollingWait)
    monkeypatch.setattr(tmall_main.time, "sleep", lambda _seconds: None)

    subject._submit_category_search("new product")

    assert browser.result_reads_after_click == 5
    assert browser.wait_timeouts == [60]


def test_settled_inline_loading_wrapper_is_not_active():
    settled_result = FakeBoundaryElement(
        element_id="settled",
        text="暂无内容",
        class_name="next-loading next-loading-inline",
        terminal="empty",
    )
    browser = FakeBoundaryBrowser(initial_result=settled_result)
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = browser

    assert subject._category_result_is_loading(settled_result) is False


def test_submit_category_search_accepts_identical_empty_result_after_mutation(monkeypatch):
    identical_empty = FakeBoundaryElement(
        element_id="same",
        text="暂无内容",
        class_name="next-loading next-loading-inline",
        terminal="empty",
    )
    browser = FakeBoundaryBrowser(
        initial_result=identical_empty,
        submitted_results=[identical_empty, identical_empty],
        mutation_versions=[1, 1],
        max_polls=2,
    )
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = browser
    monkeypatch.setattr(tmall_main, "WebDriverWait", PollingWait)

    subject._submit_category_search("another missing product")

    assert browser.observer_installs == 1
    assert browser.result_reads_after_click == 2


def test_submit_category_search_uses_transient_mutations_missed_between_polls(monkeypatch):
    identical_empty = FakeBoundaryElement(
        element_id="same",
        text="暂无内容",
        class_name="next-loading next-loading-inline",
        terminal="empty",
    )
    browser = FakeBoundaryBrowser(
        initial_result=identical_empty,
        submitted_results=[identical_empty, identical_empty],
        mutation_versions=[2, 2],
        max_polls=2,
    )
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = browser
    monkeypatch.setattr(tmall_main, "WebDriverWait", PollingWait)

    subject._submit_category_search("missing after transient loader")

    assert browser.mutation_version_reads == 2
    assert browser.result_reads_after_click == 2


def test_submit_category_search_rejects_intermediate_empty_container(monkeypatch):
    old_result = FakeBoundaryElement(element_id="old", text="old", terminal="spu")
    intermediate = FakeBoundaryElement(element_id="new", text="")
    terminal = FakeBoundaryElement(element_id="new", text="暂无内容", terminal="empty")
    browser = FakeBoundaryBrowser(
        initial_result=old_result,
        submitted_results=[intermediate, intermediate, terminal, terminal],
        mutation_versions=[1, 1, 2, 2],
        max_polls=4,
    )
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = browser
    monkeypatch.setattr(tmall_main, "WebDriverWait", PollingWait)

    subject._submit_category_search("terminal arrives later")

    assert browser.result_reads_after_click == 4
    assert browser.wait_timeouts == [60]


def test_wait_next_enabled_returns_clickable_button_and_converts_timeout(monkeypatch):
    monkeypatch.setattr(tmall_main, "WebDriverWait", PollingWait)
    clickable = FakeBoundaryElement(enabled=True)
    clickable_browser = FakeBoundaryBrowser(next_button=clickable, max_polls=1)
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = clickable_browser

    assert subject._wait_next_enabled(timeout=5) is clickable

    disabled = FakeBoundaryElement(enabled=False)
    disabled_browser = FakeBoundaryBrowser(next_button=disabled, max_polls=2)
    subject.browser = disabled_browser

    assert subject._wait_next_enabled(timeout=5) is None
    assert disabled_browser.wait_timeouts == [5]


def test_click_next_clicks_exactly_supplied_or_found_button():
    supplied = FakeBoundaryElement()
    found = FakeBoundaryElement()
    browser = FakeBoundaryBrowser(next_button=found)
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = browser

    subject._click_next(supplied)
    subject._click_next()

    assert supplied.click_calls == 1
    assert found.click_calls == 1
    assert browser.next_button_lookups == 1


def test_build_fallback_query_joins_clean_values():
    assert build_fallback_query("谷维素片（益民）", "10mg*100片") == "谷维素片（益民） 10mg*100片"


@pytest.mark.parametrize(
    "product_name,specification",
    [
        ("白云山 奥美拉唑肠溶胶囊 20mg*42粒", "20mg*42粒"),
        ("白云山 奥美拉唑肠溶胶囊 20MG * 42粒", "20mg*42粒"),
    ],
)
def test_build_fallback_query_does_not_repeat_spec_already_in_product_name(
    product_name, specification
):
    assert build_fallback_query(product_name, specification) == product_name


@pytest.mark.parametrize("missing", ["", "   ", None, math.nan, "nan", " NaN "])
def test_build_fallback_query_omits_missing_values(missing):
    assert build_fallback_query("谷维素片", missing) == "谷维素片"
    assert build_fallback_query(missing, "10mg*100片") == "10mg*100片"


def test_extract_brand_supports_ascii_and_full_width_parentheses():
    assert extract_brand("谷维素片(Yimin)") == "Yimin"
    assert extract_brand("谷维素片（益民）") == "益民"


def test_extract_brand_returns_last_non_empty_parenthesized_group():
    assert extract_brand("谷维素片（ ）(第一品牌)（最终品牌）") == "最终品牌"


@pytest.mark.parametrize("value", ["谷维素片", "谷维素片()（ ）", "", None, math.nan, "nan"])
def test_extract_brand_returns_empty_when_no_usable_group(value):
    assert extract_brand(value) == ""


def test_normalized_product_is_frozen():
    product = NormalizedProduct(brand="益民", common_name="谷维素片", spec="10mg*100片")

    with pytest.raises(FrozenInstanceError):
        product.brand = "其他"


def test_parse_normalized_product_returns_clean_product():
    payload = {
        "data": {
            "trade_name": "  谷维素片（益民）  ",
            "common_name": " 谷维素片 ",
            "spec": " 10mg*100片 ",
        }
    }

    assert parse_normalized_product(payload) == NormalizedProduct(
        brand="益民", common_name="谷维素片", spec="10mg*100片"
    )


@pytest.mark.parametrize("payload", [None, [], {}, {"data": None}, {"data": []}])
def test_parse_normalized_product_requires_dict_data(payload):
    with pytest.raises(NormalizationError):
        parse_normalized_product(payload)


@pytest.mark.parametrize(
    "field,value",
    [
        ("trade_name", "谷维素片"),
        ("trade_name", "谷维素片（）"),
        ("common_name", " "),
        ("common_name", None),
        ("spec", "nan"),
        ("spec", math.nan),
    ],
)
def test_parse_normalized_product_requires_complete_fields(field, value):
    data = {
        "trade_name": "谷维素片（益民）",
        "common_name": "谷维素片",
        "spec": "10mg*100片",
        "brand": "ignored response brand",
    }
    data[field] = value

    with pytest.raises(NormalizationError):
        parse_normalized_product({"data": data})


@pytest.mark.parametrize("field", ["trade_name", "common_name", "spec"])
@pytest.mark.parametrize("value", [123, True, [], {}])
def test_parse_normalized_product_requires_string_fields(field, value):
    data = {
        "trade_name": "谷维素片（益民）",
        "common_name": "谷维素片",
        "spec": "10mg*100片",
    }
    data[field] = value

    with pytest.raises(NormalizationError, match="must be strings"):
        parse_normalized_product({"data": data})


def test_is_strict_match_accepts_exact_complete_products():
    source = NormalizedProduct("益民", "谷维素片", "10mg*100片")
    candidate = NormalizedProduct("益民", "谷维素片", "10mg*100片")

    assert is_strict_match(source, candidate)


@pytest.mark.parametrize(
    "candidate",
    [
        NormalizedProduct("其他", "谷维素片", "10mg*100片"),
        NormalizedProduct("益民", "维生素片", "10mg*100片"),
        NormalizedProduct("益民", "谷维素片", "20mg*100片"),
        NormalizedProduct("", "谷维素片", "10mg*100片"),
    ],
)
def test_is_strict_match_rejects_different_or_incomplete_candidates(candidate):
    source = NormalizedProduct("益民", "谷维素片", "10mg*100片")

    assert not is_strict_match(source, candidate)


def test_is_strict_match_rejects_incomplete_source():
    source = NormalizedProduct("益民", "", "10mg*100片")
    candidate = NormalizedProduct("益民", "", "10mg*100片")

    assert not is_strict_match(source, candidate)


class FakeResponse:
    def __init__(self, payload=None, *, status_error=None, json_error=None):
        self.payload = payload
        self.status_error = status_error
        self.json_error = json_error
        self.raise_for_status_called = False
        self.json_called = False

    def raise_for_status(self):
        self.raise_for_status_called = True
        if self.status_error:
            raise self.status_error

    def json(self):
        self.json_called = True
        if self.json_error:
            raise self.json_error
        return self.payload


def test_normalize_title_posts_json_and_parses_response():
    response = FakeResponse(
        {
            "data": {
                "trade_name": "谷维素片（益民）",
                "common_name": "谷维素片",
                "spec": "10mg*100片",
            }
        }
    )
    calls = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return response

    result = normalize_title("谷维素片（益民） 10mg*100片", post=fake_post, timeout=3.5)

    assert NORMALIZE_API_URL == "http://drug-api.internal.jianke.com/api/normalize"
    assert calls == [
        (
            (NORMALIZE_API_URL,),
            {
                "headers": {"Content-Type": "application/json"},
                "json": {"text": "谷维素片（益民） 10mg*100片"},
                "timeout": 3.5,
            },
        )
    ]
    assert math.isfinite(calls[0][1]["timeout"])
    assert response.raise_for_status_called
    assert response.json_called
    assert result == NormalizedProduct("益民", "谷维素片", "10mg*100片")


def test_normalize_title_uses_positive_finite_default_timeout():
    response = FakeResponse(
        {
            "data": {
                "trade_name": "谷维素片（益民）",
                "common_name": "谷维素片",
                "spec": "10mg*100片",
            }
        }
    )
    posted = {}

    def fake_post(*args, **kwargs):
        posted.update(kwargs)
        return response

    normalize_title("谷维素片（益民） 10mg*100片", post=fake_post)

    assert posted["timeout"] > 0
    assert math.isfinite(posted["timeout"])


def test_normalize_title_converts_request_failure():
    def failing_post(*args, **kwargs):
        raise OSError("network unavailable")

    with pytest.raises(NormalizationError, match="network unavailable"):
        normalize_title("谷维素片", post=failing_post)


@pytest.mark.parametrize(
    "response,error_message",
    [
        (FakeResponse(status_error=RuntimeError("HTTP 500")), "HTTP 500"),
        (FakeResponse(json_error=ValueError("invalid JSON")), "invalid JSON"),
        (FakeResponse({"unexpected": {}}), "data object"),
    ],
)
def test_normalize_title_converts_response_failures(response, error_message):
    with pytest.raises(NormalizationError, match=error_message):
        normalize_title("谷维素片", post=lambda *args, **kwargs: response)

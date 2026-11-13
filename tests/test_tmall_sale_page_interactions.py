import pytest
from selenium.common.exceptions import ElementClickInterceptedException, NoSuchElementException, StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait

from src.tmall_sale import main as tmall_main
from src.tmall_sale.main import TmallShelve


class FakeElement:
    def __init__(self, *, value="", displayed=True, enabled=True):
        self.value = value
        self.text = value
        self.displayed = displayed
        self.enabled = enabled
        self.click_calls = 0
        self.sent_keys = []

    def click(self):
        self.click_calls += 1

    def send_keys(self, value):
        self.sent_keys.append(value)
        self.value = str(value)

    def get_attribute(self, name):
        return self.value if name in {"value", "title"} else ""

    def is_displayed(self):
        return self.displayed

    def is_enabled(self):
        return self.enabled

    def find_elements(self, *_args):
        return []


class FakeSwitchTo:
    def __init__(self):
        self.frames = []
        self.default_content_calls = 0

    def frame(self, name):
        self.frames.append(name)

    def default_content(self):
        self.default_content_calls += 1


class ImmediateWait:
    def __init__(self, driver, _timeout):
        self.driver = driver

    def until(self, _condition):
        return FakeElement()


class FakeActionChains:
    def __init__(self, _browser):
        pass

    def send_keys(self, _value):
        return self

    def perform(self):
        return None


class FakeUploadBrowser:
    def __init__(self):
        self.switch_to = FakeSwitchTo()
        self.fallback_input = FakeElement()

    def find_element(self, *_args):
        return self.fallback_input

    def execute_script(self, *_args):
        return None


class FakeUploadDriver:
    def safe_click(self, _xpath):
        return None

    def find_element(self, _xpath):
        return FakeElement()


def test_upload_images_waits_for_a_reusable_input_after_every_image(monkeypatch):
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = FakeUploadBrowser()
    subject.driver = FakeUploadDriver()
    subject.close_guide_overlay = lambda: None
    events = []
    subject.close_native_file_dialog = lambda: events.append("close_dialog")
    subject.trace = lambda _message: None

    upload_inputs = [FakeElement(), FakeElement(), FakeElement()]
    input_waits = []
    ready_waits = []

    def wait_for_input(timeout=30):
        events.append("wait_for_input")
        input_waits.append(timeout)
        return upload_inputs[len(input_waits) - 1]

    def wait_for_ready(previous_input, timeout=60):
        ready_waits.append((previous_input, timeout))
        return FakeElement()

    subject._wait_for_upload_input = wait_for_input
    subject._wait_for_reusable_upload_input = wait_for_ready

    monkeypatch.setattr(tmall_main, "WebDriverWait", ImmediateWait)
    monkeypatch.setattr(tmall_main, "ActionChains", FakeActionChains)
    monkeypatch.setattr(tmall_main.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(tmall_main.base, "getItemImages", lambda _images: ["a", "b", "c"])
    monkeypatch.setattr(
        tmall_main.base,
        "downloadImgByUrl",
        lambda _url, name: f"D:\\images\\{name}",
    )

    result = subject.upload_images(
        {"images": [], "product": {"productCode": "881991"}}
    )

    assert result is True
    assert input_waits == [30, 30, 30]
    assert ready_waits == [
        (upload_inputs[0], 60),
        (upload_inputs[1], 60),
        (upload_inputs[2], 60),
    ]
    assert [element.sent_keys for element in upload_inputs] == [
        [r"D:\images\881991-1.jpg"],
        [r"D:\images\881991-2.jpg"],
        [r"D:\images\881991-3.jpg"],
    ]
    assert events[:2] == ["close_dialog", "wait_for_input"]
    assert events.count("close_dialog") == 1


def test_close_native_file_dialog_presses_escape_once(monkeypatch):
    subject = TmallShelve.__new__(TmallShelve)
    subject.trace = lambda _message: None
    pressed = []
    monkeypatch.setattr(tmall_main.pyautogui, "press", pressed.append)
    monkeypatch.setattr(tmall_main.time, "sleep", lambda _seconds: None)

    subject.close_native_file_dialog()

    assert pressed == ["esc"]


class EvaluatingWait:
    def __init__(self, driver, _timeout):
        self.driver = driver

    def until(self, condition):
        for _ in range(3):
            try:
                value = condition(self.driver)
            except NoSuchElementException:
                continue
            if value:
                return value
        raise TimeoutException("fake wait exhausted")


class RecoveringUploadBrowser:
    def __init__(self, previous_input, replacement_input):
        self.previous_input = previous_input
        self.replacement_input = replacement_input
        self.polls = 0

    def find_elements(self, _by, _xpath):
        self.polls += 1
        if self.polls == 1:
            return [self.previous_input]
        if self.polls == 2:
            return []
        return [self.replacement_input]


def test_reusable_upload_input_waits_for_old_value_to_be_replaced(monkeypatch):
    previous_input = FakeElement(value=r"C:\fakepath\881991-2.jpg")
    replacement_input = FakeElement(value="")
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = RecoveringUploadBrowser(previous_input, replacement_input)
    monkeypatch.setattr(tmall_main, "WebDriverWait", EvaluatingWait)

    result = subject._wait_for_reusable_upload_input(previous_input, timeout=60)

    assert result is replacement_input
    assert subject.browser.polls == 3


class SaleClickBrowser:
    def __init__(self, elements):
        self.elements = list(elements)
        self.scrolls = []
        self.lookups = 0

    def find_elements(self, _by, _xpath):
        self.lookups += 1
        result = self.elements.pop(0) if len(self.elements) > 1 else self.elements[0]
        if isinstance(result, Exception):
            raise result
        return result if isinstance(result, list) else [result]

    def execute_script(self, script, element):
        self.scrolls.append((script, element))


@pytest.fixture
def sale_click_subject(monkeypatch):
    subject = TmallShelve.__new__(TmallShelve)
    monkeypatch.setattr(
        tmall_main, 'WebDriverWait',
        lambda browser, timeout, **kwargs: WebDriverWait(browser, 0.03, poll_frequency=0.001, **kwargs),
    )
    return subject


@pytest.mark.parametrize('error_type', [ElementClickInterceptedException, StaleElementReferenceException])
def test_sale_click_relocates_after_interception_or_replacement(sale_click_subject, error_type):
    old = FakeElement()
    replacement = FakeElement()

    def interrupted_click():
        old.click_calls += 1
        raise error_type('struct-buttons or replaced control')

    old.click = interrupted_click
    browser = SaleClickBrowser([old, replacement])
    sale_click_subject.browser = browser

    assert sale_click_subject.click_sale_control('//selector', '打开销售属性下拉框') is True
    assert browser.lookups == 2
    assert old.click_calls == 1
    assert replacement.click_calls == 1
    assert all("behavior: 'instant'" in script for script, _element in browser.scrolls)
    assert all('.click(' not in script for script, _element in browser.scrolls)


@pytest.mark.parametrize('state', ['missing', 'hidden', 'disabled', 'covered'])
def test_sale_click_reports_persistent_unavailable_control(sale_click_subject, state):
    element = FakeElement(displayed=state != 'hidden', enabled=state != 'disabled')
    if state == 'covered':
        def blocked_click():
            raise ElementClickInterceptedException('struct-buttons')
        element.click = blocked_click
    sale_click_subject.browser = SaleClickBrowser([
        NoSuchElementException('missing') if state == 'missing' else element
    ])

    with pytest.raises(RuntimeError, match='打开销售属性下拉框失败.*定位=//selector'):
        sale_click_subject.click_sale_control('//selector', '打开销售属性下拉框')
    assert element.click_calls == 0


def test_sale_option_ignores_hidden_copies_and_clicks_first_visible_without_scrolling(sale_click_subject):
    hidden = FakeElement(displayed=False)
    first = FakeElement()
    second = FakeElement()
    sale_click_subject.browser = SaleClickBrowser([[hidden, first, second]])

    assert sale_click_subject.click_sale_control('//options', '选择首个销售属性', scroll=False)
    assert hidden.click_calls == 0
    assert first.click_calls == 1
    assert second.click_calls == 0
    assert sale_click_subject.browser.scrolls == []


def test_sale_option_does_not_skip_disabled_first_visible_option(sale_click_subject):
    first = FakeElement(enabled=False)
    second = FakeElement()
    sale_click_subject.browser = SaleClickBrowser([[first, second]])

    with pytest.raises(RuntimeError, match='首个可见元素被禁用'):
        sale_click_subject.click_sale_control('//options', '选择首个销售属性', scroll=False)
    assert second.click_calls == 0


@pytest.mark.parametrize('elements, reason', [([], '未找到匹配元素'), ([FakeElement(displayed=False)], '匹配元素均隐藏')])
def test_sale_option_timeout_distinguishes_missing_and_hidden(sale_click_subject, elements, reason):
    sale_click_subject.browser = SaleClickBrowser([elements])
    with pytest.raises(RuntimeError, match=reason):
        sale_click_subject.click_sale_control('//options', '选择首个销售属性', scroll=False)


def test_sale_option_timeout_keeps_the_intercepting_element_in_error(sale_click_subject):
    element = FakeElement()
    def blocked():
        raise ElementClickInterceptedException('Other element: struct-buttons')
    element.click = blocked
    sale_click_subject.browser = SaleClickBrowser([element])
    with pytest.raises(RuntimeError, match='ElementClickInterceptedException: Other element: struct-buttons'):
        sale_click_subject.click_sale_control('//options', '选择首个销售属性', scroll=False)


@pytest.mark.parametrize('failed_step', [1, 2, None])
def test_sale_controls_keep_order_and_stop_before_box_on_failure(monkeypatch, failed_step):
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = FakeUploadBrowser()
    subject.trace = lambda _message: None
    subject.sale_property_layout = lambda: 'measurement'
    calls = []
    box_calls = []
    monkeypatch.setattr(tmall_main.time, 'sleep', lambda _seconds: None)

    def click_control(xpath, step, **kwargs):
        calls.append((xpath, step))
        assert kwargs == ({'scroll': False} if len(calls) == 2 else {})
        if len(calls) == failed_step:
            raise RuntimeError('控件被遮挡')
        return True

    def box_count(*args):
        box_calls.append(args)
        raise RuntimeError('已到盒数检查点')

    subject.click_sale_control = click_control
    subject.select_box_count = box_count
    with pytest.raises(RuntimeError, match='控件被遮挡' if failed_step else '已到盒数检查点'):
        subject.sale_info({'商品编码': '227839', '类型': '红 OTC', '条码': '6932721511128', '价格': 33.2})

    assert calls[0][1] == '打开销售属性下拉框'
    if failed_step != 1:
        assert calls[1][1] == '选择首个销售属性'
        assert ' options-item ' in calls[1][0]
    assert box_calls == ([] if failed_step else [('1', '盒')])


class FakeSelectBoxBrowser:
    def __init__(self, mode):
        self.mode = mode
        self.direct_option = FakeElement()
        self.popup = FakeElement()
        self.count_input = FakeElement()
        self.display_input = FakeElement(value="1盒")

    def find_elements(self, by, xpath):
        try:
            return [self.find_element(by, xpath)]
        except NoSuchElementException:
            return []

    def find_element(self, _by, xpath):
        if '@title="1盒"' in xpath and self.mode == "direct":
            return self.direct_option
        if 'input[not(@readonly)]' in xpath and self.mode == "legacy":
            return self.count_input
        if 'input[@placeholder="盒数(必选)"]' in xpath:
            return self.display_input
        if 'sell-info' in xpath and 'overlay-info' in xpath and self.mode == "legacy":
            return self.popup
        raise NoSuchElementException(xpath)

    def execute_script(self, script, *_args):
        if script == tmall_main.READ_BOX_COUNT_SCRIPT:
            return {'values': [self.display_input.get_attribute('value')], 'expanded': False}
        return None


class FakeSelectBoxDriver:
    def __init__(self):
        self.overlay = FakeElement()
        self.safe_clicks = []
        self.blank_clicks = 0

    def wait_for_element(self, _xpath, _timeout):
        return self.overlay

    def safe_click(self, xpath):
        self.safe_clicks.append(xpath)
        return True

    def clickBlankArea(self):
        self.blank_clicks += 1


def make_select_box_subject(monkeypatch, mode):
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = FakeSelectBoxBrowser(mode)
    subject.driver = FakeSelectBoxDriver()
    subject.close_guide_overlay = lambda: None
    subject.trace = lambda _message: None
    subject.box_editor_closes = []
    subject.click_sale_control = lambda xpath, step: subject.box_editor_closes.append((xpath, step)) or True
    monkeypatch.setattr(tmall_main, "WebDriverWait", EvaluatingWait)
    monkeypatch.setattr(tmall_main.time, "sleep", lambda _seconds: None)
    return subject


def test_select_box_count_supports_direct_combined_value_option(monkeypatch):
    subject = make_select_box_subject(monkeypatch, "direct")

    assert subject.select_box_count("1", "盒") is True

    assert subject.browser.direct_option.click_calls == 1
    assert subject.browser.count_input.sent_keys == []
    assert subject.driver.safe_clicks == []
    assert subject.driver.blank_clicks == 0
    assert subject.box_editor_closes[0][1] == '关闭盒数填写面板'


def test_select_box_count_keeps_legacy_count_and_unit_editor(monkeypatch):
    subject = make_select_box_subject(monkeypatch, "legacy")

    assert subject.select_box_count("1", "盒") is True

    assert subject.browser.count_input.sent_keys == [Keys.CONTROL + "a", "1", Keys.TAB]
    assert any("next-select-single" in xpath for xpath in subject.driver.safe_clicks)
    assert any('@title="盒"' in xpath for xpath in subject.driver.safe_clicks)
    assert subject.driver.blank_clicks == 0
    assert subject.box_editor_closes[0][1] == '关闭盒数填写面板'


class ValidatingCountInput(FakeElement):
    def __init__(self, browser):
        super().__init__()
        self.browser = browser

    def send_keys(self, value):
        self.sent_keys.append(value)
        if value == Keys.CONTROL + "a":
            self.value = ""
        elif value == Keys.TAB:
            if not self.browser.unit_selected:
                self.value = ""
            elif self.value.isdigit():
                self.browser.display_input.value = f"{self.value}盒"
        else:
            self.value = str(value)


class ValidatingBoxBrowser(FakeSelectBoxBrowser):
    def __init__(self):
        super().__init__("legacy")
        self.unit_selected = False
        self.display_input.value = ""
        self.count_input = ValidatingCountInput(self)
        self.original_count_input = self.count_input

    def select_unit(self):
        self.unit_selected = True
        # React replaces the input when the unit changes.
        self.count_input = ValidatingCountInput(self)


def test_box_count_survives_unit_selection_and_input_replacement(monkeypatch):
    subject = make_select_box_subject(monkeypatch, "legacy")
    subject.browser = ValidatingBoxBrowser()
    original_click = subject.driver.safe_click

    def select(xpath):
        result = original_click(xpath)
        if '@title="盒"' in xpath:
            subject.browser.select_unit()
        return result

    subject.driver.safe_click = select

    assert subject.select_box_count() is True
    assert subject.browser.display_input.value == "1盒"
    assert subject.browser.original_count_input.sent_keys == []
    assert subject.browser.count_input.sent_keys == [Keys.CONTROL + "a", "1", Keys.TAB]


@pytest.mark.parametrize("value", ["", "2盒"])
def test_box_count_rejects_uncommitted_or_wrong_combined_value(monkeypatch, value):
    subject = make_select_box_subject(monkeypatch, "direct")
    subject.browser.display_input.value = value

    with pytest.raises(RuntimeError, match="盒数.*1盒"):
        subject.select_box_count()


def test_box_count_waits_for_delayed_display_value(monkeypatch):
    subject = make_select_box_subject(monkeypatch, "direct")
    values = iter(["", "", "1盒"])
    subject.browser.display_input.get_attribute = lambda _name: next(values)

    assert subject.select_box_count() is True


def test_box_count_accepts_rendered_selection_after_closing_menu_without_pointer_click(monkeypatch):
    subject = make_select_box_subject(monkeypatch, 'direct')
    subject.browser.display_input.value = ''
    subject.browser.menu_open = True
    def read_state(script, *_args):
        if script == tmall_main.READ_BOX_COUNT_SCRIPT:
            return {'values': ['1盒'], 'expanded': subject.browser.menu_open}
        return None
    subject.browser.execute_script = read_state
    def close_editor(_xpath, _step):
        subject.browser.menu_open = False
        return True
    subject.click_sale_control = close_editor
    subject.driver.clickBlankArea = lambda: pytest.fail('不得在鼠标原位置再次点击')

    assert subject.select_box_count() is True
    assert subject.browser.direct_option.click_calls == 1
    assert subject.browser.menu_open is False


@pytest.mark.parametrize('state', [
    {'values': ['1盒'], 'expanded': True},
    {'values': ['2盒'], 'expanded': False},
    {'values': ['1盒', '2盒'], 'expanded': False},
    {'values': [''], 'expanded': False},
    {'values': [], 'expanded': False},
])
def test_box_count_rejects_open_menu_empty_or_conflicting_selection(monkeypatch, state):
    subject = make_select_box_subject(monkeypatch, 'direct')
    subject.browser.execute_script = lambda script, *_args: state if script == tmall_main.READ_BOX_COUNT_SCRIPT else None
    with pytest.raises(RuntimeError, match='盒数未成功保存为1盒.*读取状态='):
        subject.select_box_count()


@pytest.mark.parametrize("failed_control", ["next-select-single", '@title="盒"'])
def test_box_count_stops_when_unit_control_cannot_be_selected(monkeypatch, failed_control):
    subject = make_select_box_subject(monkeypatch, "legacy")
    subject.driver.safe_click = lambda xpath: failed_control not in xpath

    with pytest.raises(RuntimeError, match="盒数单位"):
        subject.select_box_count()

    assert subject.browser.count_input.sent_keys == []


class FakeSalePropertyItem:
    def __init__(self, value, *, deletable=True, displayed=True):
        self.value = value
        self.displayed = displayed
        self.delete_button = FakeElement()
        self.deletable = deletable

    @property
    def text(self):
        return self.value

    def is_displayed(self):
        return self.displayed

    def find_elements(self, _by, xpath):
        if '@title' in xpath:
            return [FakeElement(value=self.value)]
        if 'color-delete-icon' in xpath and self.deletable:
            return [self.delete_button]
        return []


class FakeSalePropertyBrowser:
    def __init__(self, values):
        self.items = [FakeSalePropertyItem(value) for value in values]
        for item in self.items:
            original_click = item.delete_button.click
            def click(item=item, original_click=original_click):
                original_click()
                self.items.remove(item)
            item.delete_button.click = click

    def find_elements(self, _by, xpath):
        if 'sell-component-common-sale-props-option-item' in xpath:
            return self.items
        return []

    def execute_script(self, script, element):
        element.click()


def test_prescription_sale_property_keeps_standard_pack_and_deletes_other_specs():
    subject = TmallShelve.__new__(TmallShelve)
    browser = FakeSalePropertyBrowser(["5盒装", "标准装", "1盒装"])
    deleted = {item.value: item.delete_button for item in browser.items}
    subject.browser = browser
    subject.trace = lambda _message: None

    assert subject.prepare_prescription_sale_property() is True

    assert deleted["5盒装"].click_calls == 1
    assert deleted["标准装"].click_calls == 0
    assert deleted["1盒装"].click_calls == 1


def test_prescription_sale_property_keeps_single_legacy_specification():
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = FakeSalePropertyBrowser(["1盒装"])
    subject.trace = lambda _message: None

    assert subject.prepare_prescription_sale_property() is True

    assert subject.browser.items[0].delete_button.click_calls == 0


def test_prescription_sale_property_falls_back_to_one_box_pack():
    subject = TmallShelve.__new__(TmallShelve)
    browser = FakeSalePropertyBrowser(["5盒装", "1盒装", "3盒装"])
    deleted = {item.value: item.delete_button for item in browser.items}
    subject.browser = browser
    subject.trace = lambda _message: None

    assert subject.prepare_prescription_sale_property() is True

    assert deleted["5盒装"].click_calls == 1
    assert deleted["1盒装"].click_calls == 0
    assert deleted["3盒装"].click_calls == 1


def test_prescription_sale_property_rejects_unknown_multi_specification():
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = FakeSalePropertyBrowser(["5盒装", "3盒装"])
    subject.trace = lambda _message: None

    with pytest.raises(RuntimeError, match="标准装或1盒装"):
        subject.prepare_prescription_sale_property()


def test_prescription_sale_property_rejects_non_removable_extra_specification():
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = FakeSalePropertyBrowser(["标准装", "5盒装"])
    subject.browser.items[1].deletable = False
    subject.trace = lambda _message: None

    with pytest.raises(RuntimeError, match="缺少可用删除按钮"):
        subject.prepare_prescription_sale_property()


class LayoutBrowser(FakeSalePropertyBrowser):
    def __init__(self, values=(), *, boxes=(), sections=()):
        super().__init__(values)
        self.boxes = list(boxes)
        self.sections = list(sections)

    def find_elements(self, by, xpath):
        if 'input[contains(@placeholder,"盒数")]' in xpath:
            return self.boxes
        if xpath == '//div[@id="struct-saleProp"]':
            return self.sections
        return super().find_elements(by, xpath)

    def find_element(self, *_args):
        return FakeElement()

    def execute_script(self, *_args):
        return None


class LegacyPackageSection:
    def __init__(self, values, label='套餐类型 (1)', displayed=True):
        self.text = label
        self.displayed = displayed
        self.controls = [FakeSalePropertyItem(value) for value in values]

    def is_displayed(self):
        return self.displayed

    def find_elements(self, *_args):
        return self.controls


@pytest.mark.parametrize('value', ['1盒装', '标准装'])
def test_layout_recognizes_preset_packages_without_box_controls(sale_click_subject, value):
    sale_click_subject.browser = LayoutBrowser([value])
    assert sale_click_subject.sale_property_layout() == 'package'


def test_visible_box_control_takes_priority_over_hidden_package_rows(sale_click_subject):
    browser = LayoutBrowser(['1盒装'], boxes=[FakeElement()])
    browser.items[0].displayed = False
    sale_click_subject.browser = browser
    assert sale_click_subject.sale_property_layout() == 'measurement'


def test_hidden_box_control_does_not_override_package_layout(sale_click_subject):
    sale_click_subject.browser = LayoutBrowser(['1盒装'], boxes=[FakeElement(displayed=False)])
    assert sale_click_subject.sale_property_layout() == 'package'


@pytest.mark.parametrize('value', ['5盒装', '', '未知套餐'])
def test_layout_rejects_unusable_package_without_filling_price(sale_click_subject, value):
    sale_click_subject.browser = LayoutBrowser([value])
    with pytest.raises(RuntimeError, match='套餐类型缺少标准装或1盒装' if value else '未识别到可用'):
        sale_click_subject.sale_property_layout()


def test_layout_waits_for_unknown_or_missing_controls_instead_of_guessing(sale_click_subject):
    sale_click_subject.browser = LayoutBrowser()
    with pytest.raises(RuntimeError, match='未识别到可用的盒数控件或套餐类型'):
        sale_click_subject.sale_property_layout()


def test_legacy_fixed_package_needs_both_label_and_selected_value(sale_click_subject):
    sale_click_subject.browser = LayoutBrowser(sections=[LegacyPackageSection(['1盒装'])])
    assert sale_click_subject.sale_property_layout() == 'package'


@pytest.mark.parametrize('section', [
    LegacyPackageSection(['1盒装'], label='产品名称'),
    LegacyPackageSection(['1盒装'], displayed=False),
    LegacyPackageSection([]),
])
def test_legacy_layout_does_not_accept_missing_or_hidden_package_evidence(sale_click_subject, section):
    sale_click_subject.browser = LayoutBrowser(sections=[section])
    with pytest.raises(RuntimeError, match='未识别到可用'):
        sale_click_subject.sale_property_layout()


@pytest.mark.parametrize('values', [['5盒装'], ['1盒装', '5盒装'], ['']])
def test_legacy_layout_rejects_non_single_standard_package(sale_click_subject, values):
    sale_click_subject.browser = LayoutBrowser(sections=[LegacyPackageSection(values)])
    with pytest.raises(RuntimeError, match='未确认是单个标准装或1盒装' if all(values) else '未识别到可用'):
        sale_click_subject.sale_property_layout()


@pytest.mark.parametrize('values', [['1盒装'], ['标准装'], ['5盒装', '1盒装']])
def test_otc_package_layout_skips_product_dropdown_and_box_then_reaches_price(monkeypatch, sale_click_subject, values):
    subject = sale_click_subject
    subject.browser = LayoutBrowser(values)
    subject.trace = lambda _message: None
    subject.click_sale_control = lambda *_args, **_kwargs: pytest.fail('固定套餐不应点击规格下拉')
    subject.select_box_count = lambda *_args: pytest.fail('固定套餐不应填写盒数')
    inputs = []
    def fill(xpath, value):
        inputs.append(xpath)
        if 'skuPrice' in xpath:
            raise RuntimeError('已到价格填写')
        return True
    subject.safe_input = fill
    monkeypatch.setattr(tmall_main.time, 'sleep', lambda _seconds: None)

    with pytest.raises(RuntimeError, match='已到价格填写'):
        subject.sale_info({'商品编码': '227839', '类型': '红 OTC', '条码': '6932721511128', '价格': 33.2})
    assert len(subject.browser.items) == 1
    assert subject.browser.items[0].value in ('标准装', '1盒装')
    assert len(inputs) == 2


def test_package_cleanup_ignores_hidden_duplicate_rows():
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = LayoutBrowser(['1盒装', '5盒装'])
    subject.browser.items[1].displayed = False
    subject.trace = lambda _message: None
    assert subject.prepare_prescription_sale_property()
    assert subject.browser.items[1].delete_button.click_calls == 0


class IncludeControlBrowser(LayoutBrowser):
    def __init__(self, *, cells=(), headers=()):
        super().__init__(['1盒装'])
        self.include_cells = list(cells)
        self.include_headers = list(headers)

    def find_elements(self, by, xpath):
        if 'skuCombineContent' in xpath:
            return self.include_cells
        if 'columnheader' in xpath:
            return self.include_headers
        return super().find_elements(by, xpath)


def test_package_without_include_product_column_skips_it(sale_click_subject):
    sale_click_subject.browser = IncludeControlBrowser()
    sale_click_subject.trace = lambda _message: None
    assert sale_click_subject.has_include_product_control('package') is False


@pytest.mark.parametrize('layout', ['package', 'measurement'])
def test_existing_include_product_cell_is_processed_even_when_empty(sale_click_subject, layout):
    sale_click_subject.browser = IncludeControlBrowser(cells=[FakeElement(value='')])
    sale_click_subject.trace = lambda _message: None
    assert sale_click_subject.has_include_product_control(layout) is True


@pytest.mark.parametrize('layout, headers', [
    ('package', [FakeElement()]),
    ('measurement', []),
])
def test_required_include_product_column_waits_and_fails_when_control_is_missing(sale_click_subject, layout, headers):
    sale_click_subject.browser = IncludeControlBrowser(headers=headers)
    sale_click_subject.trace = lambda _message: None
    with pytest.raises(RuntimeError, match='包含产品栏未就绪'):
        sale_click_subject.has_include_product_control(layout)


def test_hidden_include_product_template_is_not_a_required_package_column(sale_click_subject):
    sale_click_subject.browser = IncludeControlBrowser(
        cells=[FakeElement(displayed=False)], headers=[FakeElement(displayed=False)],
    )
    sale_click_subject.trace = lambda _message: None
    assert sale_click_subject.has_include_product_control('package') is False


@pytest.mark.parametrize('layout, has_column, has_value, checkpoint', [
    ('package', False, False, '一口价检查点'),
    ('package', True, True, '一口价检查点'),
    ('package', True, False, '包含产品抽屉检查点'),
    ('measurement', True, True, '一口价检查点'),
    ('measurement', True, False, '包含产品抽屉检查点'),
])
def test_sale_flow_handles_include_product_by_actual_column(monkeypatch, sale_click_subject, layout, has_column, has_value, checkpoint):
    subject = sale_click_subject
    subject.browser = IncludeControlBrowser(cells=[FakeElement()] if has_column else [])
    subject.trace = lambda _message: None
    subject.sale_property_layout = lambda: layout
    subject.click_sale_control = lambda *_args, **_kwargs: True
    subject.select_box_count = lambda *_args: True
    value_checks = []
    def check_value():
        value_checks.append(True)
        return has_value
    def fill(xpath, _value):
        if 'struct-price' in xpath:
            raise RuntimeError('一口价检查点')
        return True
    def open_drawer():
        raise RuntimeError('包含产品抽屉检查点')
    subject.has_include_product_value = check_value
    subject.safe_input = fill
    subject.open_include_product_drawer = open_drawer
    monkeypatch.setattr(tmall_main.time, 'sleep', lambda _seconds: None)

    with pytest.raises(RuntimeError, match=checkpoint):
        subject.sale_info({'商品编码': '227839', '类型': '红 OTC', '条码': '6932721511128', '价格': 33.2})
    assert value_checks == ([True] if has_column else [])

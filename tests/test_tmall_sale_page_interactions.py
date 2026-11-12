import pytest
from selenium.common.exceptions import NoSuchElementException, TimeoutException
from selenium.webdriver.common.keys import Keys

from src.tmall_sale import main as tmall_main
from src.tmall_sale.main import TmallShelve


class FakeElement:
    def __init__(self, *, value="", displayed=True, enabled=True):
        self.value = value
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

    def execute_script(self, *_args):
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
    monkeypatch.setattr(tmall_main, "WebDriverWait", EvaluatingWait)
    monkeypatch.setattr(tmall_main.time, "sleep", lambda _seconds: None)
    return subject


def test_select_box_count_supports_direct_combined_value_option(monkeypatch):
    subject = make_select_box_subject(monkeypatch, "direct")

    assert subject.select_box_count("1", "盒") is True

    assert subject.browser.direct_option.click_calls == 1
    assert subject.browser.count_input.sent_keys == []
    assert subject.driver.safe_clicks == []
    assert subject.driver.blank_clicks == 1


def test_select_box_count_keeps_legacy_count_and_unit_editor(monkeypatch):
    subject = make_select_box_subject(monkeypatch, "legacy")

    assert subject.select_box_count("1", "盒") is True

    assert subject.browser.count_input.sent_keys == [Keys.CONTROL + "a", "1", Keys.TAB]
    assert any("next-select-single" in xpath for xpath in subject.driver.safe_clicks)
    assert any('@title="盒"' in xpath for xpath in subject.driver.safe_clicks)
    assert subject.driver.blank_clicks == 1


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


@pytest.mark.parametrize("failed_control", ["next-select-single", '@title="盒"'])
def test_box_count_stops_when_unit_control_cannot_be_selected(monkeypatch, failed_control):
    subject = make_select_box_subject(monkeypatch, "legacy")
    subject.driver.safe_click = lambda xpath: failed_control not in xpath

    with pytest.raises(RuntimeError, match="盒数单位"):
        subject.select_box_count()

    assert subject.browser.count_input.sent_keys == []


class FakeSalePropertyItem:
    def __init__(self, value, *, deletable=True):
        self.value = value
        self.delete_button = FakeElement()
        self.deletable = deletable

    @property
    def text(self):
        return self.value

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

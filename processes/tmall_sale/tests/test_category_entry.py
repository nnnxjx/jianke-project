import importlib.util
from pathlib import Path
from unittest.mock import Mock

import pytest
from selenium.common.exceptions import NoSuchElementException, TimeoutException
from selenium.webdriver.common.by import By


@pytest.fixture
def entrypoint(monkeypatch):
    source = Path(__file__).resolve().parents[1] / "src"
    monkeypatch.syspath_prepend(str(source))
    spec = importlib.util.spec_from_file_location("tmall_category_entry", source / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_already_open_search_uses_existing_search_box(entrypoint):
    flow = entrypoint.TmallShelve.__new__(entrypoint.TmallShelve)
    flow.browser = Mock(current_url=entrypoint.CATEGORY_URL)
    flow.browser.find_element.return_value.is_displayed.return_value = True
    assert flow._wait_for_category_search(timeout=0) is flow.browser.find_element.return_value
    flow.browser.find_elements.assert_not_called()


def test_bootstrap_opens_search_once_and_waits_until_the_box_renders(entrypoint):
    flow = entrypoint.TmallShelve.__new__(entrypoint.TmallShelve)
    flow.browser = Mock(current_url=entrypoint.CATEGORY_URL + "?source=workbench")
    search_box, disabled_button, entry = Mock(), Mock(), Mock()
    search_box.is_displayed.return_value = True
    disabled_button.is_enabled.return_value = False
    flow.browser.find_element.side_effect = [NoSuchElementException(), NoSuchElementException(), search_box]
    flow.browser.find_elements.return_value = [disabled_button, entry]

    assert flow._wait_for_category_search(timeout=3) is search_box
    flow.browser.find_elements.assert_called_once_with(By.XPATH, entrypoint.SEARCH_ENTRY_XPATH)
    disabled_button.click.assert_not_called()
    entry.click.assert_called_once_with()


def test_foreign_page_never_opens_a_matching_entry(entrypoint):
    flow = entrypoint.TmallShelve.__new__(entrypoint.TmallShelve)
    flow.browser = Mock(current_url="https://example.test/tmall/ai/category.htm")
    flow.browser.find_element.side_effect = NoSuchElementException()

    with pytest.raises(TimeoutException, match="搜索框 .* 未出现"):
        flow._wait_for_category_search(timeout=0)
    flow.browser.find_elements.assert_not_called()

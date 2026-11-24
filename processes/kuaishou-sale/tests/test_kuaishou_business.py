from pathlib import Path

from kuaishou_sale.main_selenium import KuaishouSaleSelenium


def test_package_quantity_and_label_normalization():
    assert KuaishouSaleSelenium._extract_package_quantity("2袋装") == "2"
    assert KuaishouSaleSelenium._normalize_package_label("2装") == "2盒"


def test_result_values_are_skipped_only_when_nonempty():
    assert KuaishouSaleSelenium._has_result("上传成功")
    assert not KuaishouSaleSelenium._has_result("")
    assert not KuaishouSaleSelenium._has_result(None)
    assert not KuaishouSaleSelenium._has_result("nan")

def test_zoom_steps_mapping():
    from common.utils.driver import _ZOOM_STEPS

    assert _ZOOM_STEPS[100] == 0
    assert _ZOOM_STEPS[90] == 1
    assert _ZOOM_STEPS[80] == 2


def test_unsupported_zoom_rejected():
    import pytest

    from common.utils.driver import set_page_zoom

    with pytest.raises(ValueError):
        set_page_zoom(None, 85)

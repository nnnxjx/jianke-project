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


def test_package_spec_matching():
    K = KuaishouSaleSelenium

    assert K._package_spec_matches("0.5g*30片", "格华止 0.5g*30片/盒 国药准字H20227043")
    assert K._package_spec_matches(
        "(150mg，12.5mg)*28片(薄膜衣)", "安博诺 28片/盒 国药准字HJ20140194"
    )
    assert K._package_spec_matches(
        "100片", "利丰 维生素B12片 25μg*100片/瓶 国药准字H14023061"
    )
    assert K._package_spec_matches(
        "0.1g*6袋", "希舒美 阿奇霉素干混悬剂 0.1g*6袋/盒 国药准字H10960112"
    )
    assert K._package_spec_matches(
        "2.5mg*14片", "唯可同/VERQUVO 维立西呱片 2.5mg*14片/盒 国药准字HJ20220050"
    )

    assert not K._package_spec_matches(
        "0.15g*20粒", "国风 国药准字H20030033 0.15g*10粒/盒 多糖铁复合物胶囊"
    )
    assert not K._package_spec_matches(
        "0.15g*20粒", "国风 国药准字H20030033 0.15g*30粒/盒 多糖铁复合物胶囊"
    )
    assert K._package_spec_matches(
        "0.27g*10片*3板", "同仁堂 牛黄解毒片 0.27g*30片/盒 国药准字Z11020452"
    )
    assert not K._package_spec_matches(
        "0.27g*10片*3板", "同仁堂 牛黄解毒片 10片*12板/盒 国药准字Z11020452"
    )


def test_package_tokens_normalizes_full_width():
    K = KuaishouSaleSelenium

    assert K._package_tokens("0.25g×24片") == K._package_tokens("0.25g*24片")


def test_package_totals_equivalent_packaging():
    K = KuaishouSaleSelenium

    # 12片*2板 = 24片
    assert K._package_spec_matches("24片", "易亨 银杏叶片 12片*2板/盒 国药准字Z20063958")
    # 8片*2板 = 16片
    assert K._package_spec_matches(
        "30mg*8片*2板(薄膜衣)", "爱力劲 盐酸达泊西汀片 30mg*16片/盒 国药准字H20234541"
    )
    # 15片*2板 = 30片
    assert K._package_spec_matches(
        "0.20g*15片*2板", "九连山 国药准字Z36021111 0.2g*30片/盒 复方鱼腥草片"
    )
    # 10片*12板 = 120片，与 30片 不等价
    assert not K._package_spec_matches(
        "0.27g*10片*3板", "同仁堂 牛黄解毒片 10片*12板/盒 国药准字Z11020452"
    )


def test_approval_tokens_handles_old_number_and_spaces():
    K = KuaishouSaleSelenium

    tokens = K._approval_tokens("国药准字HJ20140344(原国药准字J20140121)")
    assert tokens[0] == "国药准字HJ20140344"
    assert "J20140121" in tokens
    assert K._approval_tokens(" 国药准字H20227043 ")[0] == "国药准字H20227043"
    assert K._approval_tokens("") == []


def test_invalid_approval_placeholder_rejected():
    K = KuaishouSaleSelenium

    assert K._approval_tokens("无") == []
    assert K._approval_tokens("/") == []
    assert K._approval_tokens("N/A") == []


def test_invalid_brand_is_ignored():
    K = KuaishouSaleSelenium

    assert K._valid_brand("#VALUE!") == ""
    assert K._valid_brand("N/A") == ""
    assert K._valid_brand("") == ""
    assert K._valid_brand("格华止") == "格华止"


def test_normalize_name_ignores_case_and_spaces():
    K = KuaishouSaleSelenium

    assert K._normalize_name(" 国药准字 hj20140194 ") == "国药准字HJ20140194"

def test_dose_tokens_normalizes_units():
    from kuaishou_sale.main_selenium import KuaishouSaleSelenium as K

    assert K._dose_tokens("50μg*60片") == K._dose_tokens("50ug*60片")
    assert K._dose_tokens("0.5g*30片") != K._dose_tokens("0.25g*30片")


def test_brand_matching_strips_pai_suffix():
    from kuaishou_sale.main_selenium import KuaishouSaleSelenium as K

    assert K._brand_matches("星辰牌", "星辰 国药准字Z20050027 0.4g*36粒/盒 蒲地蓝消炎胶囊")
    assert K._brand_matches("同仁堂", "北京同仁堂 牛黄解毒片 0.27g*30片/盒")
    assert not K._brand_matches("西维尔", "灵泰 国药准字H10940161 50μg*60片/盒 硒酵母片")


def test_pick_rejects_brand_mismatch_instead_of_first_row():
    from kuaishou_sale.main_selenium import KuaishouSaleSelenium as K

    bot = object.__new__(K)
    matched = [(object(), "灵泰 国药准字H10940161 50μg*60片/盒 硒酵母片")]
    picked, reason = bot.pick_standard_row(matched, "50μg*60片", "西维尔", "硒酵母片")
    assert picked is None
    assert "品牌" in reason


def test_pick_prefers_matching_dose():
    from kuaishou_sale.main_selenium import KuaishouSaleSelenium as K

    bot = object.__new__(K)
    row_low, row_high = object(), object()
    matched = [
        (row_low, "甲 国药准字H20230001 0.25g*30片/盒 某药"),
        (row_high, "乙 国药准字H20230001 0.5g*30片/盒 某药"),
    ]
    picked, reason = bot.pick_standard_row(matched, "0.5g*30片", "", "某药")
    assert picked is not None and picked[0] is row_high


def test_pick_rejects_ambiguous_candidates():
    from kuaishou_sale.main_selenium import KuaishouSaleSelenium as K

    bot = object.__new__(K)
    matched = [
        (object(), "甲 国药准字H20230002 10g*10袋/盒 某药"),
        (object(), "乙 国药准字H20230002 10g*10袋/盒 某药"),
    ]
    picked, reason = bot.pick_standard_row(matched, "10g*10袋", "", "")
    assert picked is None
    assert "多个候选" in reason


def test_pick_accepts_single_candidate_when_spec_unparseable():
    from kuaishou_sale.main_selenium import KuaishouSaleSelenium as K

    bot = object.__new__(K)
    matched = [(object(), "甲 国药准字H20230003 10g/盒 某药")]
    picked, reason = bot.pick_standard_row(matched, "10g", "", "")
    assert picked is not None


def test_pick_shop_name_skips_tokens_and_ids():
    from kuaishou_sale.main_selenium import _pick_shop_name

    candidates = [
        "https://s.kwaixiaodian.com/zone/home",
        "a1b2c3d4e5f6a7b8c9d0",
        "12345678901",
        "康泽大药房旗舰店",
    ]
    assert _pick_shop_name(candidates) == "康泽大药房旗舰店"
    assert _pick_shop_name([]) == ""
    assert _pick_shop_name(None) == ""


def test_pick_shop_name_skips_popover_menu_text():
    from kuaishou_sale.main_selenium import _pick_shop_name

    candidates = ["退出登录", "ID: 5492319312", "商家等级", "粉丝", "健客方舟大药房旗舰店"]
    assert _pick_shop_name(candidates) == "健客方舟大药房旗舰店"


def test_shop_name_dom_js_targets_header_popover():
    from kuaishou_sale.main_selenium import SHOP_NAME_DOM_JS

    assert "header-popover-info__username" in SHOP_NAME_DOM_JS

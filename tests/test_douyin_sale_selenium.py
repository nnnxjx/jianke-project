import unittest
import sys
import unicodedata
from pathlib import Path
from unittest.mock import MagicMock, PropertyMock, call, patch

import pandas as pd
from selenium.common.exceptions import TimeoutException

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from src.douyin_sale.main import DyShelvesSelenium

from common.service import price_precheck

from common.utils import base as base_util


class TestDouyinSaleSelenium(unittest.TestCase):
    @staticmethod
    def _precheck_bot():
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.driver = MagicMock()
        bot.driver.wait_for_element.return_value = object()
        bot.excel_file = "dummy.xlsx"
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.prepare_platform_page = MagicMock(return_value=True)
        bot.process_single_product = MagicMock(return_value=True)
        return bot

    def test_start_passes_real_douyin_rows_through_price_precheck(self):
        bot = self._precheck_bot()
        df = pd.DataFrame([
            {"产品ID": "70921", "SPU": "6938711900033", "规格": "25μg*10片*2板", "价格": "23.9", "结果": ""},
            {"产品ID": "855125", "SPU": "6924986300098", "规格": "10ml", "价格": "129.89", "结果": ""},
        ])
        preflight = MagicMock(shop_name="测试店铺")
        preflight.check.return_value = MagicMock(allowed=True)
        with (
            patch("src.douyin_sale.main.base.readFiles", return_value=df),
            patch("src.douyin_sale.main.base.writeFiles") as write_mock,
            patch("src.douyin_sale.main.make_preflight", return_value=preflight),
            patch.object(price_precheck, "fetch_price_rule", return_value=(None, None)) as fetch_mock,
        ):
            bot.start()

        self.assertEqual(fetch_mock.call_args_list, [call("70921"), call("855125")])
        self.assertEqual(bot.process_single_product.call_args_list, [
            call("6938711900033", "70921", "23.9", "25μg*10片*2板"),
            call("6924986300098", "855125", "129.89", "10ml"),
        ])
        self.assertEqual(df["结果"].tolist(), ["商品提交成功", "商品提交成功"])
        write_mock.assert_called_once_with("dummy.xlsx", df)

    def test_precheck_failures_log_the_current_product_and_stop_before_search(self):
        bot = self._precheck_bot()
        df = pd.DataFrame([
            {"产品ID": "70921", "SPU": "6938711900033", "规格": "25μg*10片*2板", "价格": "23.9", "结果": ""},
            {"产品ID": "855125", "SPU": "6924986300098", "规格": "10ml", "价格": "129.89", "结果": ""},
        ])
        preflight = MagicMock(shop_name="测试店铺")
        preflight.check.side_effect = [
            MagicMock(allowed=True),
            MagicMock(allowed=False, message="禁售药，禁止上架"),
        ]
        with (
            patch("src.douyin_sale.main.base.readFiles", return_value=df),
            patch("src.douyin_sale.main.base.writeFiles"),
            patch("src.douyin_sale.main.make_preflight", return_value=preflight),
            patch("src.douyin_sale.main.check_one_product", return_value=(False, "控价不通过")),
            patch("builtins.print") as print_mock,
        ):
            bot.start()

        lines = [args.args[0] for args in print_mock.call_args_list]
        self.assertTrue(any("70921" in line and "校验商品控价" in line for line in lines))
        self.assertTrue(any("70921" in line and "处理结果" in line and "控价不通过" in line for line in lines))
        self.assertTrue(any("855125" in line and "校验商品禁售" in line for line in lines))
        self.assertTrue(any("855125" in line and "商品禁售前置拦截" in line for line in lines))
        bot.process_single_product.assert_not_called()
        self.assertEqual(df["结果"].tolist(), ["控价不通过", "禁售药，禁止上架"])

    @patch("builtins.print")
    def test_log_step_prints_item_summary(self, print_mock):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.current_item_summary = "产品ID=1001 | SPU=690123 | 规格=10mg*12片"

        bot.log_step("填写商品标题", "开始")

        print_mock.assert_called_once_with(
            "[抖音] 填写商品标题: 产品ID=1001 | SPU=690123 | 规格=10mg*12片 | 开始"
        )

    @patch("src.douyin_sale.main.service.getProduct")
    def test_process_single_product_sets_explicit_error_when_search_input_missing(
        self, get_product_mock
    ):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.driver = MagicMock()
        bot.wait = MagicMock()
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.driver.wait_for_element.return_value = None
        bot.driver.find_element.return_value = None
        bot.browser.current_url = "https://fxg.jinritemai.com/ffa/g/create"
        bot.browser.window_handles = ["list", "edit"]
        bot.log_step = MagicMock()
        bot.ensure_platform_page_ready = MagicMock(return_value=False)

        result = bot.process_single_product("690123", "1001", "19.9", "10mg*12片")

        self.assertFalse(result)
        self.assertEqual(bot.error_message, "商品提交失败,标品搜索框不存在")
        bot.log_step.assert_called_once_with(
            "标品搜索框定位失败",
            "URL=https://fxg.jinritemai.com/ffa/g/create | 窗口数=2",
        )
        get_product_mock.assert_not_called()

    def test_missing_search_error_survives_unavailable_browser_diagnostics(self):
        bot = self._precheck_bot()
        # Exercise the real single-product method, not the start() test stub.
        del bot.process_single_product
        bot.driver.wait_for_element.return_value = None
        bot.log_step = MagicMock()
        bot.ensure_platform_page_ready = MagicMock(return_value=False)
        with patch.object(
            type(bot.browser), "current_url", new_callable=PropertyMock, create=True,
            side_effect=RuntimeError("window was closed"),
        ):
            result = bot.process_single_product("6938711900033", "70921", "23.9", "25μg*10片*2板")

        self.assertFalse(result)
        self.assertEqual(bot.error_message, "商品提交失败,标品搜索框不存在")
        bot.log_step.assert_called_once_with("标品搜索框定位失败", "无法读取浏览器页面状态")

    @patch(
        "src.douyin_sale.main.base.downloadImgByUrl", return_value="D:/tmp/local_1.jpg"
    )
    def test_upload_imgs_sets_explicit_error_when_upload_input_missing(
        self, _download_mock
    ):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.driver = MagicMock()
        bot.wait = MagicMock()
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.browser.find_elements.return_value = []
        bot.driver.wait_for_element.return_value = None

        result = bot.upload_imgs(
            "1001", ["D:/tmp/1.jpg", "D:/tmp/2.jpg", "D:/tmp/3.jpg"]
        )

        self.assertFalse(result)
        self.assertEqual(bot.error_message, "商品提交失败,主图上传输入框不存在")

    @patch("src.douyin_sale.main.base.downloadImgByUrl")
    def test_upload_imgs_deletes_existing_images_before_reuploading(
        self, download_mock
    ):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.driver = MagicMock()
        bot.wait = MagicMock()
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.wait_after_ui_action = MagicMock()

        events = []
        bot._delete_existing_main_images = MagicMock(
            side_effect=lambda: events.append("delete_main") or True
        )
        bot._delete_existing_detail_images = MagicMock(
            side_effect=lambda: events.append("delete_detail") or True
        )
        bot.try_click = MagicMock(
            side_effect=lambda *_: events.append("fill_detail") or True
        )
        bot._wait_for_detail_image_count = MagicMock(
            side_effect=lambda *_: events.append("wait_detail") or True
        )
        download_mock.side_effect = (
            lambda *_: events.append("download") or "D:/tmp/local.jpg"
        )
        upload_input = MagicMock()
        bot.wait_for_xpath = MagicMock(
            side_effect=lambda xpath, *_: upload_input
            if "material-upload-button" in xpath
            else None
        )

        image_urls = [f"https://img/{index}.jpg" for index in range(1, 7)]
        picture_counts = iter(
            [
                [],
                [],
                [],
                [object()],
                [object()],
                [object()],
                [object(), object()],
                [object(), object()],
                [object(), object()],
                [object(), object(), object()],
                [object(), object(), object()],
                [object(), object(), object()],
                [object(), object(), object(), object()],
                [object(), object(), object(), object()],
                [object(), object(), object(), object()],
                [object(), object(), object(), object(), object()],
                [object(), object(), object(), object(), object()],
            ]
        )
        bot.browser.find_elements.side_effect = lambda *_: next(picture_counts)

        result = bot.upload_imgs("1001", image_urls)

        self.assertTrue(result)
        bot._delete_existing_main_images.assert_called_once_with()
        bot._delete_existing_detail_images.assert_called_once_with()
        self.assertEqual(download_mock.call_count, 5)
        self.assertEqual(upload_input.send_keys.call_count, 5)
        bot._wait_for_detail_image_count.assert_called_once_with(5)
        self.assertLess(events.index("delete_main"), events.index("download"))
        self.assertLess(events.index("delete_detail"), events.index("fill_detail"))
        self.assertLess(events.index("fill_detail"), events.index("wait_detail"))

    @patch("src.douyin_sale.main.base.downloadImgByUrl")
    def test_upload_imgs_keeps_existing_main_images_when_uploading_less_than_three(
        self, download_mock
    ):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.driver = MagicMock()
        bot.wait = MagicMock()
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.wait_after_ui_action = MagicMock()
        bot._delete_existing_main_images = MagicMock(return_value=True)
        bot._delete_existing_detail_images = MagicMock(return_value=True)
        bot.try_click = MagicMock(return_value=True)
        bot._wait_for_detail_image_count = MagicMock(return_value=True)
        download_mock.return_value = "D:/tmp/local.jpg"
        upload_input = MagicMock()
        bot.wait_for_xpath = MagicMock(
            side_effect=lambda xpath, *_: upload_input
            if "material-upload-button" in xpath
            else None
        )

        existing = [object(), object()]
        after_first = [object(), object(), object()]
        after_second = [object(), object(), object(), object()]
        picture_counts = iter(
            [
                existing,
                existing,
                existing,
                after_first,
                after_first,
                after_first,
                after_second,
                after_second,
            ]
        )
        bot.browser.find_elements.side_effect = lambda *_: next(picture_counts)

        result = bot.upload_imgs("1001", ["https://img/1.jpg", "https://img/2.jpg"])

        self.assertTrue(result)
        bot._delete_existing_main_images.assert_not_called()
        bot._delete_existing_detail_images.assert_called_once_with()
        self.assertEqual(download_mock.call_count, 2)
        self.assertEqual(upload_input.send_keys.call_count, 2)
        bot._wait_for_detail_image_count.assert_called_once_with(4)

    @patch("src.douyin_sale.main.time.sleep", return_value=None)
    def test_delete_existing_images_clicks_delete_until_preview_count_is_zero(
        self, _sleep_mock
    ):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.driver = MagicMock()
        bot.wait = MagicMock()
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.wait_after_ui_action = MagicMock()
        delete_icon = MagicMock()

        preview_xpath = '//div[@attr-field-id="主图"]//picture'
        delete_xpath = '//div[@attr-field-id="主图"]//i[contains(@class,"delete")]'
        preview_counts = iter([[object()], []])

        def find_elements(_by, xpath):
            if xpath == preview_xpath:
                return next(preview_counts)
            if xpath == delete_xpath:
                return [delete_icon]
            return []

        bot.browser.find_elements.side_effect = find_elements

        result = bot._delete_existing_images("主图", preview_xpath, delete_xpath)

        self.assertTrue(result)
        self.assertTrue(bot.browser.execute_script.called or delete_icon.click.called)

    @patch("src.douyin_sale.main.time.sleep", return_value=None)
    @patch("src.douyin_sale.main.ActionChains")
    def test_reveal_main_image_action_hovers_without_clicking_card(
        self, action_chains_mock, _sleep_mock
    ):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot._click_with_script = MagicMock()
        card = MagicMock()
        actions = action_chains_mock.return_value
        actions.move_to_element.return_value = actions
        actions.pause.return_value = actions

        result = bot._reveal_image_delete_action(card)

        self.assertTrue(result)
        bot._click_with_script.assert_not_called()
        bot.browser.execute_script.assert_called_once()
        actions.move_to_element.assert_called_once_with(card)
        actions.perform.assert_called_once_with()

    def test_main_image_delete_reveals_card_and_supports_legacy_delete_action(self):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot._delete_existing_images = MagicMock(return_value=True)

        result = bot._delete_existing_main_images()

        self.assertTrue(result)
        args = bot._delete_existing_images.call_args
        self.assertEqual(args.args[0], "主图")
        self.assertEqual(
            args.kwargs["reveal_xpath"],
            '//div[@attr-field-id="主图"]//div[@role="button"][.//picture]',
        )
        delete_xpath = args.args[2]
        self.assertIn('data-b-relation-ship,"主图"', delete_xpath)
        self.assertIn("upload_actionAfter", delete_xpath)
        self.assertIn('normalize-space(.)="删除"', delete_xpath)

    @patch("src.douyin_sale.main.WebDriverWait")
    def test_price_item_sets_explicit_error_when_price_input_missing(self, wait_mock):
        wait_mock.return_value.until.side_effect = TimeoutException()
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.driver = MagicMock()
        bot.wait = MagicMock()
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.browser.find_element.return_value = MagicMock()
        bot.driver.find_element.return_value = None
        bot.driver.wait_for_element.return_value = None

        result = bot.price_item("1001", "19.9", 0)

        self.assertFalse(result)
        self.assertEqual(bot.error_message, "商品提交失败,价格输入框不存在")

    @patch("src.douyin_sale.main.time.sleep", return_value=None)
    def test_ai_material_tool_applies_and_uploads_ratio_adjustment(
        self, _sleep_mock
    ):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.error_message = ""
        bot.current_item_summary = ""
        apply_button = MagicMock()
        upload_button = MagicMock()
        bot._wait_for_ai_material_button = MagicMock(
            side_effect=[apply_button, upload_button]
        )
        bot._click_with_script = MagicMock(return_value=True)
        bot._ai_material_tool_visible = MagicMock(return_value=False)
        bot.wait_after_ui_action = MagicMock()

        result = bot._handle_ai_material_tool()

        self.assertTrue(result)
        self.assertEqual(
            bot._click_with_script.call_args_list,
            [call(apply_button), call(upload_button)],
        )
        self.assertEqual(
            bot._wait_for_ai_material_button.call_args_list,
            [call("应用", 5), call("上传", 10)],
        )
        bot.wait_after_ui_action.assert_called()

    def test_ai_material_button_lookup_is_scoped_to_visible_tool(self):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        tool_root = MagicMock()
        tool_root.is_displayed.return_value = True
        hidden_button = MagicMock()
        hidden_button.is_displayed.return_value = False
        visible_button = MagicMock()
        visible_button.is_displayed.return_value = True
        visible_button.is_enabled.return_value = True
        bot.browser.find_elements.return_value = [tool_root]
        tool_root.find_elements.return_value = [hidden_button, visible_button]

        result = bot._wait_for_ai_material_button("上传", 1)

        self.assertIs(result, visible_button)
        root_call = bot.browser.find_elements.call_args
        self.assertIn("AI素材工具", root_call.args[1])
        button_call = tool_root.find_elements.call_args
        self.assertTrue(button_call.args[1].startswith(".//button"))

    @patch("src.douyin_sale.main.time.sleep", return_value=None)
    def test_submit_retries_after_ai_material_tool_adjustment(self, _sleep_mock):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.try_click = MagicMock(return_value=True)
        bot._ai_material_tool_visible = MagicMock(return_value=True)
        bot._handle_ai_material_tool = MagicMock(return_value=True)
        bot.log_step = MagicMock()
        success_results = iter([None, None, object()])

        def wait_for_xpath(xpath, _timeout):
            if "商品提交成功" in xpath:
                return next(success_results)
            return None

        bot.wait_for_xpath = MagicMock(side_effect=wait_for_xpath)

        result = bot.submit_product()

        self.assertTrue(result)
        self.assertEqual(bot.try_click.call_count, 2)
        bot._handle_ai_material_tool.assert_called_once_with()
        bot.log_step.assert_called_once_with("重新提交商品", "第2次")

    @patch("src.douyin_sale.main.make_preflight")
    @patch("src.douyin_sale.main.base.writeFiles")
    @patch("src.douyin_sale.main.base.readFiles")
    def test_start_quits_browser_when_exception_raised(
        self, read_files_mock, _write_files_mock, make_preflight_mock
    ):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.driver = MagicMock()
        bot.wait = MagicMock()
        bot.excel_file = "dummy.xlsx"
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.prepare_platform_page = MagicMock(return_value=True)
        bot.process_single_product = MagicMock(side_effect=RuntimeError("boom"))
        bot.browser.quit = MagicMock()
        read_files_mock.return_value = __import__("pandas").DataFrame(
            [{"结果": "", "SPU": "690123", "产品ID": "1001", "价格": "19.9"}]
        )
        bot.driver.wait_for_element.return_value = object()
        preflight = MagicMock(shop_name="测试店铺")
        preflight.check.return_value = MagicMock(allowed=True)
        make_preflight_mock.return_value = preflight

        bot.start()

        bot.browser.quit.assert_called_once_with()

    @patch("src.douyin_sale.main.check_one_product", return_value=(True, ""))
    @patch("src.douyin_sale.main.make_preflight")
    @patch("src.douyin_sale.main.base.writeFiles")
    @patch("src.douyin_sale.main.base.readFiles")
    def test_start_records_row_exception_and_flushes_results_in_single_batch(
        self, read_files_mock, write_files_mock, make_preflight_mock, check_one_product_mock
    ):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.driver = MagicMock()
        bot.wait = MagicMock()
        bot.excel_file = "dummy.xlsx"
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.prepare_platform_page = MagicMock(return_value=True)
        bot.browser.quit = MagicMock()
        df = pd.DataFrame(
            [
                {"结果": "", "SPU": "690123", "产品ID": "1001", "价格": "19.9"},
                {"结果": "", "SPU": "690456", "产品ID": "1002", "价格": "29.9"},
            ]
        )
        read_files_mock.return_value = df
        bot.driver.wait_for_element.return_value = object()
        preflight = MagicMock(shop_name="测试店铺")
        preflight.check.return_value = MagicMock(allowed=True)
        make_preflight_mock.return_value = preflight

        def side_effect(spu, *_args):
            if spu == "690123":
                raise RuntimeError("detail exploded")
            return True

        bot.process_single_product = MagicMock(side_effect=side_effect)

        bot.start()

        self.assertEqual(df.at[0, "结果"], "商品提交失败,系统错误: detail exploded")
        self.assertEqual(df.at[1, "结果"], "商品提交成功")
        write_files_mock.assert_called_once_with("dummy.xlsx", df)
        bot.browser.quit.assert_called_once_with()


    @patch("src.douyin_sale.main.service.get_product_tag")
    def test_fill_short_title_keyword_skips_rx_products(self, get_tag_mock):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.log_step = MagicMock()
        bot.wait_for_xpath = MagicMock(return_value=MagicMock())

        result = bot.fill_short_title_keyword("1001", is_rx=True)

        self.assertTrue(result)
        get_tag_mock.assert_not_called()
        bot.wait_for_xpath.assert_not_called()
        bot.log_step.assert_called_once_with("同步官网关键词", "处方药不同步")

    @patch(
        "src.douyin_sale.main.service.get_product_tag",
        return_value="洁康雅 复方苦参洗剂",
    )
    def test_fill_short_title_keyword_writes_product_tag_for_otc(self, _get_tag_mock):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.log_step = MagicMock()
        bot.wait_after_ui_action = MagicMock()
        keyword_input = MagicMock()
        bot.wait_for_xpath = MagicMock(return_value=keyword_input)

        result = bot.fill_short_title_keyword("1001", is_rx=False)

        self.assertTrue(result)
        keyword_input.clear.assert_called_once_with()
        keyword_input.send_keys.assert_called_once_with("洁康雅 复方苦参洗剂")
        bot.wait_after_ui_action.assert_called_once_with()

    @patch("src.douyin_sale.main.service.get_product_tag")
    def test_fill_short_title_keyword_skips_when_field_missing(self, get_tag_mock):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.log_step = MagicMock()
        bot.wait_for_xpath = MagicMock(return_value=None)

        result = bot.fill_short_title_keyword("1001", is_rx=False)

        self.assertTrue(result)
        get_tag_mock.assert_not_called()
        bot.log_step.assert_called_once_with(
            "同步官网关键词", "页面无导购短标题字段，跳过"
        )

    @patch("src.douyin_sale.main.service.get_product_tag", return_value="")
    def test_fill_short_title_keyword_skips_when_tag_empty(self, _get_tag_mock):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.log_step = MagicMock()
        keyword_input = MagicMock()
        bot.wait_for_xpath = MagicMock(return_value=keyword_input)

        result = bot.fill_short_title_keyword("1001", is_rx=False)

        self.assertTrue(result)
        keyword_input.send_keys.assert_not_called()

    @patch("src.douyin_sale.main.service.get_product_tag", return_value="A" * 40)
    def test_fill_short_title_keyword_truncates_to_24(self, _get_tag_mock):
        bot = DyShelvesSelenium.__new__(DyShelvesSelenium)
        bot.browser = MagicMock()
        bot.error_message = ""
        bot.current_item_summary = ""
        bot.log_step = MagicMock()
        bot.wait_after_ui_action = MagicMock()
        keyword_input = MagicMock()
        bot.wait_for_xpath = MagicMock(return_value=keyword_input)

        bot.fill_short_title_keyword("1001", is_rx=False)

        keyword_input.send_keys.assert_called_once_with("A" * 24)


class TestTruncateToWidth(unittest.TestCase):
    def test_chinese_limit_12(self):
        out = base_util.truncate_to_width("一" * 13)
        self.assertEqual(len(out), 12)
        self.assertEqual(
            sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in out),
            24,
        )

    def test_strip_paren_and_keep_whole_words(self):
        tag = "六味地黄丸 (同仁堂) 滋阴补肾 阴虚 肾虚 浓缩丸"
        out = base_util.truncate_to_width(tag, 24)
        self.assertLessEqual(
            sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in out),
            24,
        )
        self.assertNotIn("(", out)
        # 六味地黄丸(10)+空格+同仁堂(6)=17 宽，再加滋阴补肾(8)会超 24，故只保留前两个
        self.assertEqual(out, "六味地黄丸 同仁堂")

    def test_ascii_keeps_24(self):
        self.assertEqual(len(base_util.truncate_to_width("A" * 30)), 24)


if __name__ == "__main__":
    unittest.main()

import unittest
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from src.douyin_sale.main import DyShelvesSelenium


class TestDouyinSaleSelenium(unittest.TestCase):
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

        result = bot.process_single_product("690123", "1001", "19.9", "10mg*12片")

        self.assertFalse(result)
        self.assertEqual(bot.error_message, "商品提交失败,标品搜索框不存在")
        get_product_mock.assert_not_called()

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

    def test_price_item_sets_explicit_error_when_price_input_missing(self):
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

    @patch("src.douyin_sale.main.base.writeFiles")
    @patch("src.douyin_sale.main.base.readFiles")
    def test_start_quits_browser_when_exception_raised(
        self, read_files_mock, _write_files_mock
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

        bot.start()

        bot.browser.quit.assert_called_once_with()

    @patch("src.douyin_sale.main.base.writeFiles")
    @patch("src.douyin_sale.main.base.readFiles")
    def test_start_records_row_exception_and_flushes_results_in_single_batch(
        self, read_files_mock, write_files_mock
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


if __name__ == "__main__":
    unittest.main()

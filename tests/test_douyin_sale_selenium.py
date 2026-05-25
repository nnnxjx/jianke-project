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

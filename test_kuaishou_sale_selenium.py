import unittest
from unittest.mock import MagicMock, PropertyMock, call, patch

import pandas as pd

from src.kuaishou_sale.main_selenium import KuaishouSaleSelenium


class TestKuaishouSaleSelenium(unittest.TestCase):
    @patch("src.kuaishou_sale.main_selenium.Driver")
    @patch("src.kuaishou_sale.main_selenium.undriver_detection")
    def test_init_uses_undriver_driver_stack(self, detection_mock, driver_cls_mock):
        browser = MagicMock()
        driver = MagicMock()
        detection_mock.return_value = browser
        driver_cls_mock.return_value = driver

        ks = KuaishouSaleSelenium()

        self.assertIs(ks.browser, browser)
        self.assertIs(ks.driver, driver)
        detection_mock.assert_called_once_with()
        driver_cls_mock.assert_called_once_with(browser)

    @patch("src.kuaishou_sale.main_selenium.base.readFiles")
    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_start_opens_seller_page_before_processing(
        self, _sleep_mock, read_files_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.excel = "dummy.xlsx"
        read_files_mock.return_value = MagicMock(
            columns=["结果"], iterrows=MagicMock(return_value=iter(()))
        )
        ks.driver.wait_for_element.return_value = object()

        ks.start()

        ks.browser.get.assert_called_once_with(
            "https://s.kwaixiaodian.com/zone/standard/manage-spu-list"
        )
        read_files_mock.assert_called_once_with("dummy.xlsx")

    @patch("src.kuaishou_sale.main_selenium.base.readFiles")
    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_start_stops_when_login_not_ready(self, _sleep_mock, read_files_mock):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.excel = "dummy.xlsx"
        ks.shelve = MagicMock()
        read_files_mock.return_value = MagicMock(
            columns=[], iterrows=MagicMock(return_value=iter(()))
        )
        ks.driver.wait_for_element.return_value = None

        ks.start()

        read_files_mock.assert_called_once_with("dummy.xlsx")
        ks.shelve.assert_not_called()

    @patch("src.kuaishou_sale.main_selenium.base.writeFiles")
    @patch("src.kuaishou_sale.main_selenium.base.readFiles")
    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_start_writes_error_message_to_result_column(
        self, _sleep_mock, read_files_mock, write_files_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.excel = "dummy.xlsx"
        ks.error_message = ""
        df = pd.DataFrame(
            [
                {
                    "结果": "",
                    "商品ID": "1",
                    "品牌": "品牌A",
                    "商品规格": "1盒装",
                    "批准文号": "A",
                    "价格": "10",
                    "库存": "3",
                }
            ]
        )
        read_files_mock.return_value = df
        ks.driver.wait_for_element.return_value = object()
        ks.shelve = MagicMock(
            side_effect=lambda *args, **kwargs: setattr(
                ks, "error_message", "上传失败,默认图片不存在"
            )
            or False
        )

        ks.start()

        self.assertEqual(df.at[0, "结果"], "上传失败,默认图片不存在")
        write_files_mock.assert_called_once()

    @patch("src.kuaishou_sale.main_selenium.base.writeFiles")
    @patch("src.kuaishou_sale.main_selenium.base.readFiles")
    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_start_writes_success_when_flow_passes(
        self, _sleep_mock, read_files_mock, write_files_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.excel = "dummy.xlsx"
        ks.error_message = ""
        df = pd.DataFrame(
            [
                {
                    "结果": "",
                    "商品ID": "1",
                    "品牌": "品牌A",
                    "商品规格": "1盒装",
                    "批准文号": "A",
                    "价格": "10",
                    "库存": "3",
                }
            ]
        )
        read_files_mock.return_value = df
        ks.driver.wait_for_element.return_value = object()
        ks.shelve = MagicMock(return_value=True)

        ks.start()

        self.assertEqual(df.at[0, "结果"], "上传成功")
        write_files_mock.assert_called_once()
        ks.browser.quit.assert_called_once_with()

    @patch("src.kuaishou_sale.main_selenium.base.writeFiles")
    @patch("src.kuaishou_sale.main_selenium.base.readFiles")
    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_start_records_row_exception_and_continues_next_item(
        self, _sleep_mock, read_files_mock, write_files_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.excel = "dummy.xlsx"
        ks.error_message = ""
        df = pd.DataFrame(
            [
                {
                    "结果": "",
                    "商品ID": "1",
                    "品牌": "品牌A",
                    "商品规格": "1盒装",
                    "批准文号": "A",
                    "价格": "10",
                },
                {
                    "结果": "",
                    "商品ID": "2",
                    "品牌": "品牌B",
                    "商品规格": "2盒装",
                    "批准文号": "B",
                    "价格": "20",
                },
            ]
        )
        read_files_mock.return_value = df
        ks.driver.wait_for_element.return_value = object()

        def shelve_side_effect(*args, **kwargs):
            if args[1] == "1":
                raise RuntimeError("后续确认弹窗超时")
            return True

        ks.shelve = MagicMock(side_effect=shelve_side_effect)

        ks.start()

        self.assertEqual(df.at[0, "结果"], "上传失败,系统错误: 后续确认弹窗超时")
        self.assertEqual(df.at[1, "结果"], "上传成功")
        self.assertEqual(write_files_mock.call_count, 2)

    @patch("builtins.print")
    @patch("src.kuaishou_sale.main_selenium.base.writeFiles")
    @patch("src.kuaishou_sale.main_selenium.base.readFiles")
    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_start_prints_current_product_and_result(
        self,
        _sleep_mock,
        read_files_mock,
        write_files_mock,
        print_mock,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.excel = "dummy.xlsx"
        ks.error_message = ""
        df = pd.DataFrame(
            [
                {
                    "结果": "",
                    "商品ID": "1001",
                    "品牌": "品牌A",
                    "商品规格": "1盒装",
                    "批准文号": "国药准字A",
                    "价格": "10",
                }
            ]
        )
        read_files_mock.return_value = df
        ks.driver.wait_for_element.return_value = object()
        ks.shelve = MagicMock(return_value=True)

        ks.start()

        printed_messages = [call.args[0] for call in print_mock.call_args_list]
        self.assertTrue(
            any(
                "开始处理商品: 商品ID=1001 | 品牌=品牌A | 规格=1盒装 | 批准文号=国药准字A"
                in message
                for message in printed_messages
            )
        )
        self.assertTrue(
            any(
                "处理结果" in message and "上传成功" in message
                for message in printed_messages
            )
        )
        write_files_mock.assert_called_once()

    @patch("src.kuaishou_sale.main_selenium.base.readFiles")
    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_start_closes_browser_when_login_not_ready(
        self, _sleep_mock, read_files_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.excel = "dummy.xlsx"
        ks.shelve = MagicMock()
        read_files_mock.return_value = MagicMock(
            columns=[], iterrows=MagicMock(return_value=iter(()))
        )
        ks.driver.wait_for_element.return_value = None

        ks.start()

        ks.browser.quit.assert_called_once_with()

    def test_upload_imgs_returns_error_when_no_default_images(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.driver.doesWebElementExist.return_value = False
        ks.browser.find_elements.return_value = []

        result = ks.upload_imgs()

        self.assertFalse(result)
        self.assertEqual(ks.error_message, "上传失败,默认图片不存在")

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_upload_imgs_waits_for_default_images_to_load(self, _sleep_mock):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.get_default_image_count = MagicMock(side_effect=[0, 0, 1])

        result = ks.upload_imgs()

        self.assertTrue(result)
        self.assertEqual(ks.get_default_image_count.call_count, 3)

    def test_upload_imgs_allows_multiple_default_images(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.driver.doesWebElementExist.return_value = False
        ks.browser.find_elements.side_effect = [
            [MagicMock(), MagicMock()],
            [MagicMock()],
        ]

        result = ks.upload_imgs()

        self.assertTrue(result)

    def test_upload_single_image_field_reports_field_specific_failure_when_not_ready(
        self,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.try_click = MagicMock(return_value=False)
        field_container = MagicMock()
        ks.browser.find_elements.return_value = []
        ks.wait_for_element = MagicMock(side_effect=[field_container, None, None])

        result = ks.upload_single_image_field("产品说明书", r"C:\\images\\manual.jpg")

        self.assertFalse(result)
        self.assertIn("产品说明书", ks.error_message)
        self.assertIn("上传", ks.error_message)
        trigger_xpath = ks.try_click.call_args.args[0]
        self.assertIn('normalize-space()="产品说明书"', trigger_xpath)

    def test_upload_single_image_field_succeeds_when_preview_appears_in_same_field(
        self,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        upload_input = MagicMock()
        field_container = MagicMock()
        preview_image = MagicMock()
        preview_image.get_attribute.return_value = "https://cdn.example.com/license.jpg"
        count_element = MagicMock()
        count_element.text = ""
        ks.browser.find_elements.side_effect = [
            [],
            [count_element],
            [preview_image],
            [preview_image],
        ]
        ks.wait_for_element = MagicMock(
            side_effect=[field_container, upload_input, preview_image]
        )

        result = ks.upload_single_image_field(
            "药品注册证书", r"C:\\images\\license.jpg"
        )

        self.assertTrue(result)
        upload_input.send_keys.assert_called_once_with(r"C:\\images\\license.jpg")
        preview_xpath = ks.browser.find_elements.call_args_list[-1].args[1]
        self.assertIn('normalize-space()="药品注册证书"', preview_xpath)
        self.assertIn("//img", preview_xpath)

    def test_upload_single_image_field_uses_form_item_label_anchor(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        upload_input = MagicMock()
        preview_image = MagicMock()
        preview_image.get_attribute.return_value = "https://cdn.example.com/license.jpg"
        ks.browser.find_elements.side_effect = [[], [preview_image]]
        ks.wait_for_element = MagicMock(
            side_effect=[object(), upload_input, object(), preview_image]
        )

        result = ks.upload_single_image_field("药品注册证书", r"C:\images\license.jpg")

        self.assertTrue(result)
        control_xpath = ks.wait_for_element.call_args_list[0].args[0]
        self.assertIn('contains(@class,"formItem-label")', control_xpath)

    def test_upload_single_image_field_also_supports_plain_label_anchor(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        upload_input = MagicMock()
        preview_image = MagicMock()
        preview_image.get_attribute.return_value = "https://cdn.example.com/manual.jpg"
        ks.browser.find_elements.side_effect = [[], [preview_image]]
        ks.wait_for_element = MagicMock(
            side_effect=[None, object(), upload_input, object()]
        )

        result = ks.upload_single_image_field("产品说明书", r"C:\images\manual.jpg")

        self.assertTrue(result)
        control_xpath = ks.wait_for_element.call_args_list[0].args[0]
        self.assertIn(
            'label[normalize-space()="产品说明书"]',
            ks.wait_for_element.call_args_list[1].args[0],
        )

    def test_upload_single_image_field_logs_location_and_path(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.log_step = MagicMock()
        upload_input = MagicMock()
        preview_image = MagicMock()
        preview_image.get_attribute.return_value = "https://cdn.example.com/license.jpg"
        ks.browser.find_elements.side_effect = [[], [preview_image]]
        ks.wait_for_element = MagicMock(
            side_effect=[object(), upload_input, preview_image]
        )

        result = ks.upload_single_image_field("药品注册证书", r"C:\images\license.jpg")

        self.assertTrue(result)
        ks.log_step.assert_any_call("上传图片", "药品注册证书 | 定位成功")
        ks.log_step.assert_any_call(
            "上传图片", "药品注册证书 | 开始发送图片路径: C:\\images\\license.jpg"
        )

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_upload_single_image_field_succeeds_when_uploaded_count_increases(
        self, _sleep_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.log_step = MagicMock()
        upload_input = MagicMock()
        ks.browser.find_elements.side_effect = [[], []]
        ks.wait_for_element = MagicMock(side_effect=[object(), upload_input])
        ks.get_single_image_upload_count = MagicMock(side_effect=[0, 1])

        result = ks.upload_single_image_field("产品说明书", r"C:\images\manual.jpg")

        self.assertTrue(result)
        ks.get_single_image_upload_count.assert_called()

    def test_get_single_image_upload_count_parses_upload_text(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        count_element = MagicMock()
        count_element.text = "上传图片(1/5)"
        ks.browser.find_elements.return_value = [count_element]

        result = ks.get_single_image_upload_count(
            '//label[normalize-space()="产品说明书"]'
        )

        self.assertEqual(result, 1)

    def test_upload_single_image_field_uses_local_upload_popover_when_needed(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        scoped_input = MagicMock()
        preview_image = MagicMock()
        preview_image.get_attribute.return_value = "https://cdn.example.com/manual.jpg"
        ks.try_click = MagicMock(return_value=True)
        ks.browser.find_elements.side_effect = [[], [preview_image]]
        ks.wait_for_element = MagicMock(
            side_effect=[
                object(),
                None,
                object(),
                scoped_input,
                preview_image,
            ]
        )

        result = ks.upload_single_image_field("产品说明书", r"C:\\images\\manual.jpg")

        self.assertTrue(result)
        click_xpaths = [call.args[0] for call in ks.try_click.call_args_list]
        self.assertIn('normalize-space()="产品说明书"', click_xpaths[0])
        self.assertIn('normalize-space()="本地上传"', click_xpaths[1])
        scoped_input.send_keys.assert_called_once_with(r"C:\\images\\manual.jpg")

    def test_upload_single_image_field_does_not_use_global_popover_xpath(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.try_click = MagicMock(return_value=True)
        ks.browser.find_elements.return_value = []
        ks.wait_for_element = MagicMock(side_effect=[object(), None, object(), None])

        result = ks.upload_single_image_field("产品说明书", r"C:\images\manual.jpg")

        self.assertFalse(result)
        local_upload_xpath = ks.wait_for_element.call_args_list[2].args[0]
        self.assertIn('normalize-space()="产品说明书"', local_upload_xpath)
        self.assertNotIn('//div[contains(@class,"goods-popover")', local_upload_xpath)

    def test_upload_single_image_field_fails_when_preview_state_does_not_change(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        upload_input = MagicMock()
        existing_preview = MagicMock()
        existing_preview.get_attribute.return_value = (
            "https://cdn.example.com/existing.jpg"
        )
        ks.browser.find_elements.side_effect = [[existing_preview], [existing_preview]]
        ks.wait_for_element = MagicMock(side_effect=[object(), upload_input, object()])

        result = ks.upload_single_image_field("产品说明书", r"C:\images\manual.jpg")

        self.assertFalse(result)
        self.assertIn("产品说明书", ks.error_message)

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_upload_otc_detail_image_succeeds_when_preview_state_appears(
        self, _sleep_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        upload_input = MagicMock()
        preview_image = MagicMock()
        preview_image.get_attribute.return_value = "https://cdn.example.com/detail.jpg"
        ks.browser.find_elements.side_effect = [[], [preview_image]]
        ks.wait_for_element = MagicMock(side_effect=[object(), upload_input, object()])

        result = ks.upload_otc_detail_image(r"C:\images\detail.jpg")

        self.assertTrue(result)
        upload_input.send_keys.assert_called_once_with(r"C:\images\detail.jpg")
        preview_xpath = ks.browser.find_elements.call_args_list[-1].args[1]
        self.assertIn('normalize-space()="商品详情图"', preview_xpath)
        self.assertIn("//img", preview_xpath)

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_upload_otc_detail_image_fails_when_preview_state_does_not_change(
        self, _sleep_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        upload_input = MagicMock()
        existing_preview = MagicMock()
        existing_preview.get_attribute.return_value = (
            "https://cdn.example.com/existing.jpg"
        )
        ks.browser.find_elements.side_effect = [[existing_preview]] + [
            [existing_preview]
        ] * 15
        ks.wait_for_element = MagicMock(side_effect=[object(), upload_input, object()])

        result = ks.upload_otc_detail_image(r"C:\images\detail.jpg")

        self.assertFalse(result)
        self.assertIn("商品详情图", ks.error_message)

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_upload_otc_detail_image_succeeds_when_preview_changes_after_polling(
        self, _sleep_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        upload_input = MagicMock()
        old_preview = MagicMock()
        old_preview.get_attribute.return_value = "https://cdn.example.com/old.jpg"
        new_preview = MagicMock()
        new_preview.get_attribute.return_value = "https://cdn.example.com/new.jpg"
        ks.browser.find_elements.side_effect = [
            [old_preview],
            [old_preview],
            [new_preview],
        ]
        ks.wait_for_element = MagicMock(side_effect=[object(), upload_input])

        result = ks.upload_otc_detail_image(r"C:\images\detail.jpg")

        self.assertTrue(result)
        upload_input.send_keys.assert_called_once_with(r"C:\images\detail.jpg")

    def test_upload_otc_detail_image_clicks_trigger_when_input_not_ready(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        upload_input = MagicMock()
        preview_image = MagicMock()
        preview_image.get_attribute.return_value = "https://cdn.example.com/detail.jpg"
        ks.try_click = MagicMock(return_value=True)
        ks.browser.find_elements.side_effect = [[], [preview_image]]
        ks.wait_for_element = MagicMock(
            side_effect=[object(), None, upload_input, object()]
        )

        result = ks.upload_otc_detail_image(r"C:\images\detail.jpg")

        self.assertTrue(result)
        trigger_xpath = ks.try_click.call_args.args[0]
        self.assertIn('normalize-space()="商品详情图"', trigger_xpath)
        upload_input.send_keys.assert_called_once_with(r"C:\images\detail.jpg")

    def test_upload_otc_detail_image_uses_detail_image_container_preview_scope(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.log_step = MagicMock()
        upload_input = MagicMock()
        preview_image = MagicMock()
        preview_image.get_attribute.return_value = "https://cdn.example.com/detail.jpg"
        ks.browser.find_elements.side_effect = [[], [preview_image]]
        ks.wait_for_element = MagicMock(side_effect=[object(), upload_input, object()])

        result = ks.upload_otc_detail_image(r"C:\images\detail.jpg")

        self.assertTrue(result)
        preview_xpath = ks.wait_for_element.call_args_list[-1].args[0]
        self.assertIn('normalize-space()="商品详情图"', preview_xpath)
        self.assertIn("img-sortList--body", preview_xpath)

    def test_upload_otc_detail_image_logs_location_and_path(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.log_step = MagicMock()
        upload_input = MagicMock()
        preview_image = MagicMock()
        preview_image.get_attribute.return_value = "https://cdn.example.com/detail.jpg"
        ks.browser.find_elements.side_effect = [[], [preview_image]]
        ks.wait_for_element = MagicMock(side_effect=[object(), upload_input, object()])

        result = ks.upload_otc_detail_image(r"C:\images\detail.jpg")

        self.assertTrue(result)
        ks.log_step.assert_any_call("上传图片", "商品详情图 | 定位成功")
        ks.log_step.assert_any_call(
            "上传图片", "商品详情图 | 开始发送图片路径: C:\\images\\detail.jpg"
        )

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_upload_otc_detail_image_succeeds_when_uploaded_count_increases(
        self, _sleep_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.log_step = MagicMock()
        upload_input = MagicMock()
        count_before = MagicMock()
        count_before.text = "0"
        count_after = MagicMock()
        count_after.text = "1"
        ks.browser.find_elements.side_effect = [[], []]
        ks.wait_for_element = MagicMock(side_effect=[object(), upload_input])
        ks.get_detail_image_upload_count = MagicMock(side_effect=[0, 1])

        result = ks.upload_otc_detail_image(r"C:\images\detail.jpg")

        self.assertTrue(result)
        ks.get_detail_image_upload_count.assert_called()

    def test_get_detail_image_upload_count_parses_uploaded_text(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        count_element = MagicMock()
        count_element.text = "已上传 3/50 张"
        ks.browser.find_elements.return_value = [count_element]

        result = ks.get_detail_image_upload_count()

        self.assertEqual(result, 3)

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_shelve_closes_detail_window_and_returns_to_main_when_detail_fails(
        self, _sleep_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = "上传失败,商品详情图未上传成功"
        ks.try_click = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.wait_after_ui_action = MagicMock()
        ks.log_step = MagicMock()
        target_row = MagicMock()
        new_product_button = MagicMock()
        target_row.find_element.return_value = new_product_button
        ks.find_target_result_row = MagicMock(return_value=target_row)
        ks.detect_flow_type_from_result_row = MagicMock(return_value="otc")
        ks.switch_to_latest_window = MagicMock()
        ks.detail = MagicMock(return_value=False)
        ks.driver.doesWebElementExist.return_value = False
        type(ks.browser).window_handles = PropertyMock(
            side_effect=[["main"], ["main", "detail"], ["main"]]
        )

        result = ks.shelve(
            pd.Series({"商品ID": "1"}), "1", "10", "品牌", "1盒装", "国药准字A"
        )

        self.assertFalse(result)
        ks.browser.close.assert_called_once_with()
        ks.browser.switch_to.window.assert_called_once_with("main")

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_shelve_closes_detail_window_and_returns_to_main_when_detail_raises(
        self, _sleep_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.try_click = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.wait_after_ui_action = MagicMock()
        ks.log_step = MagicMock()
        target_row = MagicMock()
        new_product_button = MagicMock()
        target_row.find_element.return_value = new_product_button
        ks.find_target_result_row = MagicMock(return_value=target_row)
        ks.detect_flow_type_from_result_row = MagicMock(return_value="otc")
        ks.switch_to_latest_window = MagicMock()
        ks.detail = MagicMock(side_effect=RuntimeError("detail failed"))
        ks.driver.doesWebElementExist.return_value = False
        type(ks.browser).window_handles = PropertyMock(
            side_effect=[["main"], ["main", "detail"], ["main"]]
        )

        with self.assertRaises(RuntimeError):
            ks.shelve(
                pd.Series({"商品ID": "1"}),
                "1",
                "10",
                "品牌",
                "1盒装",
                "国药准字A",
            )

        ks.browser.close.assert_called_once_with()
        ks.browser.switch_to.window.assert_called_once_with("main")

    @patch("src.kuaishou_sale.main_selenium.base.downloadImgByUrl")
    @patch("src.kuaishou_sale.main_selenium.base.getItemImages")
    @patch("src.kuaishou_sale.main_selenium.service.getProduct")
    def test_get_product_image_paths_collects_at_most_nine_successful_images(
        self,
        get_product_mock,
        get_item_images_mock,
        download_img_mock,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        get_product_mock.return_value = {"images": [{"imageUrl": "/img-a.png"}]}
        get_item_images_mock.return_value = [
            f"https://cdn.example.com/image-{index}.jpg" for index in range(12)
        ]
        download_img_mock.side_effect = [""] + [
            rf"images\1001_otc_{index}.jpg" for index in range(1, 10)
        ]

        result = ks.get_product_image_paths("1001")

        self.assertEqual(len(result), 9)
        self.assertEqual(download_img_mock.call_count, 10)
        self.assertNotIn(
            call("https://cdn.example.com/image-10.jpg", "1001_otc_10.jpg"),
            download_img_mock.call_args_list,
        )

    @patch("src.kuaishou_sale.main_selenium.base.downloadImgByUrl")
    @patch("src.kuaishou_sale.main_selenium.base.getItemImages")
    @patch("src.kuaishou_sale.main_selenium.service.getProduct")
    def test_get_product_image_paths_downloads_all_usable_product_images(
        self,
        get_product_mock,
        get_item_images_mock,
        download_img_mock,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        get_product_mock.return_value = {"images": [{"imageUrl": "/img-a.png"}]}
        get_item_images_mock.return_value = [
            "https://cdn.example.com/first.jpg",
            "",
            " https://cdn.example.com/second.jpg ",
            None,
        ]
        download_img_mock.side_effect = [
            r"images\1001_otc_0.jpg",
            r"images\1001_otc_1.jpg",
        ]

        result = ks.get_product_image_paths("1001")

        self.assertEqual(
            result,
            [r"images\1001_otc_0.jpg", r"images\1001_otc_1.jpg"],
        )
        download_img_mock.assert_has_calls(
            [
                call("https://cdn.example.com/first.jpg", "1001_otc_0.jpg"),
                call("https://cdn.example.com/second.jpg", "1001_otc_1.jpg"),
            ]
        )

    @patch("src.kuaishou_sale.main_selenium.base.downloadImgByUrl")
    @patch("src.kuaishou_sale.main_selenium.base.getItemImages")
    @patch("src.kuaishou_sale.main_selenium.service.getProduct")
    def test_get_product_image_paths_fails_when_all_downloads_are_empty(
        self,
        get_product_mock,
        get_item_images_mock,
        download_img_mock,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        get_product_mock.return_value = {"images": [{"imageUrl": "/img-a.png"}]}
        get_item_images_mock.return_value = ["https://cdn.example.com/first.jpg"]
        download_img_mock.return_value = ""

        result = ks.get_product_image_paths("1001")

        self.assertFalse(result)
        self.assertEqual(ks.error_message, "上传失败,下载商品主图失败")

    @patch("src.kuaishou_sale.main_selenium.base.downloadImgByUrl")
    @patch("src.kuaishou_sale.main_selenium.base.getItemImages")
    @patch("src.kuaishou_sale.main_selenium.service.getProduct")
    def test_get_product_first_image_downloads_product_scoped_first_image(
        self,
        get_product_mock,
        get_item_images_mock,
        download_img_mock,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        get_product_mock.return_value = {"images": [{"imageUrl": "/img-a.png"}]}
        get_item_images_mock.return_value = [
            "https://cdn.example.com/first.jpg",
            "https://cdn.example.com/second.jpg",
        ]
        download_img_mock.return_value = r"images\1001_otc.jpg"

        result = ks.get_product_first_image("1001")

        self.assertEqual(result, r"images\1001_otc.jpg")
        get_product_mock.assert_called_once_with("1001")
        get_item_images_mock.assert_called_once_with([{"imageUrl": "/img-a.png"}])
        download_img_mock.assert_called_once_with(
            "https://cdn.example.com/first.jpg", "1001_otc.jpg"
        )

    @patch("src.kuaishou_sale.main_selenium.base.downloadImgByUrl")
    @patch("src.kuaishou_sale.main_selenium.base.getItemImages")
    @patch("src.kuaishou_sale.main_selenium.service.getProduct")
    def test_get_product_first_image_skips_empty_derived_entries(
        self,
        get_product_mock,
        get_item_images_mock,
        download_img_mock,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        get_product_mock.return_value = {"images": [{"imageUrl": "/img-a.png"}]}
        get_item_images_mock.return_value = [
            "",
            None,
            "https://cdn.example.com/usable.jpg",
        ]
        download_img_mock.return_value = r"images\1001_otc.jpg"

        result = ks.get_product_first_image("1001")

        self.assertEqual(result, r"images\1001_otc.jpg")
        download_img_mock.assert_called_once_with(
            "https://cdn.example.com/usable.jpg", "1001_otc.jpg"
        )

    @patch("src.kuaishou_sale.main_selenium.base.downloadImgByUrl")
    @patch("src.kuaishou_sale.main_selenium.base.getItemImages")
    @patch("src.kuaishou_sale.main_selenium.service.getProduct")
    def test_get_product_first_image_trims_whitespace_from_selected_url(
        self,
        get_product_mock,
        get_item_images_mock,
        download_img_mock,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        get_product_mock.return_value = {"images": [{"imageUrl": "/img-a.png"}]}
        get_item_images_mock.return_value = ["  https://cdn.example.com/usable.jpg  "]
        download_img_mock.return_value = r"images\1001_otc.jpg"

        result = ks.get_product_first_image("1001")

        self.assertEqual(result, r"images\1001_otc.jpg")
        download_img_mock.assert_called_once_with(
            "https://cdn.example.com/usable.jpg", "1001_otc.jpg"
        )

    @patch("src.kuaishou_sale.main_selenium.base.getItemImages")
    @patch("src.kuaishou_sale.main_selenium.service.getProduct")
    def test_get_product_first_image_fails_clearly_when_no_usable_image_found(
        self, get_product_mock, get_item_images_mock
    ):
        cases = [
            ({}, [], "缺少商品图片数据"),
            ({"images": []}, [], "缺少商品图片数据"),
            ({"images": [{"imageUrl": "/img-a.png"}]}, [], "缺少商品首图链接"),
            (
                {"images": [{"imageUrl": "/img-a.png"}]},
                ["", None],
                "缺少商品首图链接",
            ),
        ]

        for product_data, image_urls, expected_error in cases:
            with self.subTest(product_data=product_data, image_urls=image_urls):
                ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
                ks.error_message = ""
                get_product_mock.return_value = product_data
                get_item_images_mock.return_value = image_urls

                result = ks.get_product_first_image("1001")

                self.assertFalse(result)
                self.assertEqual(ks.error_message, f"上传失败,{expected_error}")

    @patch("src.kuaishou_sale.main_selenium.base.downloadImgByUrl")
    @patch("src.kuaishou_sale.main_selenium.base.getItemImages")
    @patch("src.kuaishou_sale.main_selenium.service.getProduct")
    def test_get_product_first_image_fails_clearly_when_download_returns_empty(
        self,
        get_product_mock,
        get_item_images_mock,
        download_img_mock,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        get_product_mock.return_value = {"images": [{"imageUrl": "/img-a.png"}]}
        get_item_images_mock.return_value = ["https://cdn.example.com/first.jpg"]
        download_img_mock.return_value = ""

        result = ks.get_product_first_image("1001")

        self.assertFalse(result)
        self.assertEqual(ks.error_message, "上传失败,下载商品首图失败")

    def test_detail_logs_key_steps(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.driver.doesWebElementExist.return_value = False
        ks.wait_after_ui_action = MagicMock()
        ks.close_modal = MagicMock()
        ks.upload_imgs = MagicMock(return_value=True)
        ks.continue_to_product_info = MagicMock(return_value=True)
        ks.fill_required_attributes = MagicMock(return_value=True)
        ks.price_item = MagicMock(return_value=True)
        ks.submit_for_review = MagicMock(return_value=True)
        ks.log_step = MagicMock()

        with patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None):
            result = ks.detail(pd.Series({}), "1001", "10", "rx")

        self.assertTrue(result)
        self.assertEqual(
            [call.args[0] for call in ks.log_step.call_args_list],
            [
                "检查默认图片",
                "进入商品信息页",
                "填写必填属性",
                "填写SKU和价格",
                "提交审核",
            ],
        )

    def test_detail_otc_uses_otc_first_page_before_shared_downstream_flow(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        row = pd.Series({"商品规格": "1盒装", "有效期": "36个月"})
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.driver.doesWebElementExist.return_value = False
        ks.wait_after_ui_action = MagicMock()
        ks.close_modal = MagicMock()
        ks.handle_otc_first_page = MagicMock(return_value=True)
        ks.upload_imgs = MagicMock(return_value=True)
        ks.continue_to_product_info = MagicMock(return_value=True)
        ks.fill_otc_required_attributes = MagicMock(return_value=True)
        ks.fill_required_attributes = MagicMock(return_value=True)
        ks.price_item = MagicMock(return_value=True)
        ks.submit_for_review = MagicMock(return_value=True)
        ks.log_step = MagicMock()

        with patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None):
            result = ks.detail(row, "1001", "10", "otc")

        self.assertTrue(result)
        ks.handle_otc_first_page.assert_called_once_with(row, "1001")
        ks.upload_imgs.assert_not_called()
        ks.continue_to_product_info.assert_called_once_with()
        ks.fill_otc_required_attributes.assert_called_once_with(row, "1001")
        ks.fill_required_attributes.assert_not_called()
        ks.price_item.assert_called_once_with(row, "1001", "10", "otc")
        ks.submit_for_review.assert_called_once_with()

    def test_detail_fills_deferred_otc_title_before_required_attributes(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        row = pd.Series({"商品规格": "1盒装", "有效期": "36个月"})
        call_order = []
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.driver.doesWebElementExist.return_value = False
        ks.wait_after_ui_action = MagicMock()
        ks.close_modal = MagicMock()
        ks.handle_otc_first_page = MagicMock(return_value=True)
        ks.upload_imgs = MagicMock(return_value=True)
        ks.continue_to_product_info = MagicMock(return_value=True)
        ks.has_otc_title_control = MagicMock(return_value=True)
        ks.fill_otc_title = MagicMock(
            side_effect=lambda _row: call_order.append("title") or True
        )
        ks.fill_otc_required_attributes = MagicMock(
            side_effect=lambda _row, _product_id: call_order.append("attributes")
            or True
        )
        ks.fill_required_attributes = MagicMock(return_value=True)
        ks.price_item = MagicMock(return_value=True)
        ks.ensure_refund_rule_selected = MagicMock(return_value=True)
        ks.submit_for_review = MagicMock(return_value=True)
        ks.log_step = MagicMock()

        with patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None):
            result = ks.detail(row, "1001", "10", "otc")

        self.assertTrue(result)
        self.assertEqual(call_order, ["title", "attributes"])
        ks.fill_otc_title.assert_called_once_with(row)

    def test_detail_rx_keeps_upload_imgs_flow_before_shared_downstream_flow(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        row = pd.Series({"商品规格": "1盒装", "有效期": "36个月"})
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.driver.doesWebElementExist.return_value = False
        ks.wait_after_ui_action = MagicMock()
        ks.close_modal = MagicMock()
        ks.handle_otc_first_page = MagicMock(return_value=True)
        ks.upload_imgs = MagicMock(return_value=True)
        ks.continue_to_product_info = MagicMock(return_value=True)
        ks.fill_otc_required_attributes = MagicMock(return_value=True)
        ks.fill_required_attributes = MagicMock(return_value=True)
        ks.price_item = MagicMock(return_value=True)
        ks.submit_for_review = MagicMock(return_value=True)
        ks.log_step = MagicMock()

        with patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None):
            result = ks.detail(row, "1001", "10", "rx")

        self.assertTrue(result)
        ks.handle_otc_first_page.assert_not_called()
        ks.upload_imgs.assert_called_once_with()
        ks.continue_to_product_info.assert_called_once_with()
        ks.fill_required_attributes.assert_called_once_with()
        ks.fill_otc_required_attributes.assert_not_called()
        ks.price_item.assert_called_once_with(row, "1001", "10", "rx")
        ks.submit_for_review.assert_called_once_with()

    def test_detail_selects_refund_rule_before_submit_when_missing(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        row = pd.Series({})
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.driver.doesWebElementExist.return_value = False
        ks.wait_after_ui_action = MagicMock()
        ks.close_modal = MagicMock()
        ks.upload_imgs = MagicMock(return_value=True)
        ks.continue_to_product_info = MagicMock(return_value=True)
        ks.fill_required_attributes = MagicMock(return_value=True)
        ks.ensure_refund_rule_selected = MagicMock(return_value=True)
        ks.price_item = MagicMock(return_value=True)
        ks.submit_for_review = MagicMock(return_value=True)
        ks.log_step = MagicMock()

        with patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None):
            result = ks.detail(row, "1001", "10", "rx")

        self.assertTrue(result)
        self.assertEqual(ks.price_item.call_count, 1)
        self.assertIs(ks.price_item.call_args.args[0], row)
        self.assertEqual(ks.price_item.call_args.args[1:], ("1001", "10", "rx"))
        ks.ensure_refund_rule_selected.assert_called_once_with()
        ks.submit_for_review.assert_called_once_with()

    def test_detail_still_submits_when_refund_rule_already_selected(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.driver.doesWebElementExist.return_value = False
        ks.wait_after_ui_action = MagicMock()
        ks.close_modal = MagicMock()
        ks.upload_imgs = MagicMock(return_value=True)
        ks.continue_to_product_info = MagicMock(return_value=True)
        ks.fill_required_attributes = MagicMock(return_value=True)
        ks.ensure_refund_rule_selected = MagicMock(return_value=True)
        ks.price_item = MagicMock(return_value=True)
        ks.submit_for_review = MagicMock(return_value=True)
        ks.log_step = MagicMock()

        with patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None):
            result = ks.detail(pd.Series({}), "1001", "10", "rx")

        self.assertTrue(result)
        ks.ensure_refund_rule_selected.assert_called_once_with()
        ks.submit_for_review.assert_called_once_with()

    def test_upload_otc_main_image_succeeds_when_preview_changes(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.error_message = ""
        upload_input = MagicMock()
        preview_before = MagicMock()
        preview_after = MagicMock()
        preview_before.get_attribute.return_value = "https://cdn.example.com/before.jpg"
        preview_after.get_attribute.return_value = "https://cdn.example.com/after.jpg"
        ks.wait_for_element = MagicMock(side_effect=[object(), upload_input])
        ks.browser.find_elements.side_effect = [[preview_before], [preview_after]]
        ks.wait_after_ui_action = MagicMock()

        result = ks.upload_otc_main_image(
            [r"C:\images\otc-1.jpg", r"C:\images\otc-2.jpg"]
        )

        self.assertTrue(result)
        ks.wait_for_element.assert_any_call(
            '//div[contains(@class,"formItem-pc-item")]//div[contains(@class,"goods-image-uploader")]',
            10,
        )
        upload_input.send_keys.assert_called_once_with(
            r"C:\images\otc-1.jpg\nC:\images\otc-2.jpg".replace("\\n", "\n")
        )

    def test_upload_otc_main_image_fails_when_preview_state_does_not_change(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.error_message = ""
        upload_input = MagicMock()
        preview = MagicMock()
        preview.get_attribute.return_value = "https://cdn.example.com/same.jpg"
        ks.wait_for_element = MagicMock(side_effect=[object(), upload_input])
        ks.browser.find_elements.side_effect = [[preview]] * 20

        result = ks.upload_otc_main_image([r"C:\images\otc.jpg"])

        self.assertFalse(result)
        self.assertIn("OTC主图", ks.error_message)

    def test_upload_otc_main_image_uploads_at_most_nine_images(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.error_message = ""
        upload_input = MagicMock()
        ks.wait_for_element = MagicMock(side_effect=[object(), upload_input])
        ks.get_otc_main_image_state = MagicMock(side_effect=[(), ("after",)])
        image_paths = [rf"C:\images\otc-{index}.jpg" for index in range(12)]

        result = ks.upload_otc_main_image(image_paths)

        self.assertTrue(result)
        upload_input.send_keys.assert_called_once_with("\n".join(image_paths[:9]))

    def test_upload_otc_main_image_uses_main_image_tag_state(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.error_message = ""
        upload_input = MagicMock()
        ks.wait_for_element = MagicMock(side_effect=[object(), upload_input])
        ks.get_otc_main_image_state = MagicMock(side_effect=[(), ("after",)])

        result = ks.upload_otc_main_image([r"C:\images\otc.jpg"])

        self.assertTrue(result)
        ks.get_otc_main_image_state.assert_called()

    def test_handle_otc_first_page_uploads_product_first_image_before_title(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        row = pd.Series({"商品规格": "1盒装"})
        image_paths = [r"C:\images\otc-1.jpg", r"C:\images\otc-2.jpg"]
        ks.get_product_image_paths = MagicMock(return_value=image_paths)
        ks.upload_otc_main_image = MagicMock(return_value=True)
        ks.has_otc_title_control = MagicMock(return_value=True)
        ks.fill_otc_title = MagicMock(return_value=True)

        result = ks.handle_otc_first_page(row, "1001")

        self.assertTrue(result)
        ks.get_product_image_paths.assert_called_once_with("1001")
        ks.upload_otc_main_image.assert_called_once_with(image_paths)
        ks.fill_otc_title.assert_called_once_with(row)

    def test_handle_otc_first_page_stops_when_product_first_image_fails(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        row = pd.Series({"商品规格": "1盒装"})
        ks.get_product_image_paths = MagicMock(return_value=False)
        ks.upload_otc_main_image = MagicMock(return_value=True)
        ks.fill_otc_title = MagicMock(return_value=True)

        result = ks.handle_otc_first_page(row, "1001")

        self.assertFalse(result)
        ks.upload_otc_main_image.assert_not_called()
        ks.fill_otc_title.assert_not_called()

    def test_handle_otc_first_page_skips_title_when_title_control_is_absent(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        row = pd.Series({"商品规格": "1盒装"})
        image_paths = [r"C:\images\otc.jpg"]
        ks.get_product_image_paths = MagicMock(return_value=image_paths)
        ks.upload_otc_main_image = MagicMock(return_value=True)
        ks.has_otc_title_control = MagicMock(return_value=False)
        ks.fill_otc_title = MagicMock(return_value=True)
        ks.log_step = MagicMock()

        result = ks.handle_otc_first_page(row, "1001")

        self.assertTrue(result)
        ks.upload_otc_main_image.assert_called_once_with(image_paths)
        ks.fill_otc_title.assert_not_called()

    def test_fill_otc_title_uses_only_product_specification_when_prefix_exists(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        ks.wait_for_element = MagicMock(return_value=object())
        ks.clear_input = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        row = pd.Series(
            {
                "品牌": "品牌A",
                "通用名": "通用名A",
                "商品规格": "  1盒装  ",
                "批准文号": "国药准字A",
            }
        )

        result = ks.fill_otc_title(row)

        self.assertTrue(result)
        expected_xpath = '//label[normalize-space()="商品标题"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//input[@type="text"]'
        ks.clear_input.assert_called_once_with(expected_xpath)
        ks.safe_type.assert_called_once_with(expected_xpath, "1盒装")

    def test_fill_otc_title_uses_brand_common_name_and_specification_without_prefix(
        self,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        ks.wait_for_element = MagicMock(return_value=None)
        ks.clear_input = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        row = pd.Series(
            {"品牌": " 品牌A ", "通用名": " 通用名A ", "商品规格": " 1盒装 "}
        )

        result = ks.fill_otc_title(row)

        self.assertTrue(result)
        expected_xpath = '//label[normalize-space()="商品标题"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//input[@type="text"]'
        ks.clear_input.assert_called_once_with(expected_xpath)
        ks.safe_type.assert_called_once_with(expected_xpath, "品牌A 通用名A 1盒装")

    def test_fill_otc_title_fails_when_common_name_missing_without_prefix(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        ks.wait_for_element = MagicMock(return_value=None)
        ks.clear_input = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)

        result = ks.fill_otc_title(pd.Series({"品牌": "品牌A", "商品规格": "1盒装"}))

        self.assertFalse(result)
        self.assertIn("通用名", ks.error_message)
        ks.clear_input.assert_not_called()
        ks.safe_type.assert_not_called()

    def test_fill_otc_title_fails_when_brand_missing_without_prefix(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        ks.wait_for_element = MagicMock(return_value=None)
        ks.clear_input = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)

        result = ks.fill_otc_title(
            pd.Series({"通用名": "通用名A", "商品规格": "1盒装"})
        )

        self.assertFalse(result)
        self.assertIn("品牌", ks.error_message)
        ks.clear_input.assert_not_called()
        ks.safe_type.assert_not_called()

    def test_fill_otc_title_logs_prefix_branch(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        ks.wait_for_element = MagicMock(side_effect=[object(), None])
        ks.clear_input = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.log_step = MagicMock()

        result = ks.fill_otc_title(
            pd.Series({"商品规格": "1盒装", "品牌": "品牌A", "通用名": "通用名A"})
        )

        self.assertTrue(result)
        ks.log_step.assert_any_call("商品标题", "检测到固定前缀，按规格填写")

    def test_fill_otc_title_logs_no_prefix_branch(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        ks.wait_for_element = MagicMock(return_value=None)
        ks.clear_input = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.log_step = MagicMock()

        result = ks.fill_otc_title(
            pd.Series({"商品规格": "1盒装", "品牌": "品牌A", "通用名": "通用名A"})
        )

        self.assertTrue(result)
        ks.log_step.assert_any_call(
            "商品标题", "未检测到固定前缀，按品牌+通用名+规格填写"
        )

    def test_fill_otc_title_fails_when_product_specification_empty_or_nan(self):
        for specification in ("   ", float("nan")):
            with self.subTest(specification=specification):
                ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
                ks.error_message = ""
                ks.clear_input = MagicMock(return_value=True)
                ks.safe_type = MagicMock(return_value=True)

                result = ks.fill_otc_title(pd.Series({"商品规格": specification}))

                self.assertFalse(result)
                self.assertIn("商品规格", ks.error_message)
                ks.clear_input.assert_not_called()
                ks.safe_type.assert_not_called()

    def test_detect_flow_type_from_result_row_returns_otc_for_otc_category(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        target_row = MagicMock()
        target_row.find_element.return_value = MagicMock(text="OTC(非处方药)")

        result = ks.detect_flow_type_from_result_row(target_row)

        self.assertEqual(result, "otc")
        self.assertEqual(ks.error_message, "")
        target_row.find_element.assert_called_once_with("xpath", "./td[2]")

    def test_detect_flow_type_from_result_row_returns_rx_for_non_otc_category(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        target_row = MagicMock()
        target_row.find_element.return_value = MagicMock(text="处方药")

        result = ks.detect_flow_type_from_result_row(target_row)

        self.assertEqual(result, "rx")
        self.assertEqual(ks.error_message, "")

    def test_detect_flow_type_from_result_row_returns_none_when_category_missing(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        target_row = MagicMock()
        target_row.find_element.side_effect = Exception("missing category")

        result = ks.detect_flow_type_from_result_row(target_row)

        self.assertIsNone(result)
        self.assertIn("类目名称", ks.error_message)

    def test_detect_flow_type_from_result_row_returns_none_when_category_empty(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        target_row = MagicMock()
        target_row.find_element.return_value = MagicMock(text="   ")

        result = ks.detect_flow_type_from_result_row(target_row)

        self.assertIsNone(result)
        self.assertIn("类目名称", ks.error_message)

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_shelve_uses_new_standard_name_clear_xpath(self, _sleep_mock):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.try_click = MagicMock(return_value=False)
        ks.driver.doesWebElementExist.return_value = False

        ks.shelve(pd.Series({}), "1", "10", "品牌", "1盒装", "国药准字A")

        ks.driver.doesWebElementExist.assert_called_once_with(
            '//input[@id="standardName"]/following-sibling::span[contains(@class,"kwaishop-tianhe-standard-pc-input-suffix")]//span[@role="button" and contains(@class,"kwaishop-tianhe-standard-pc-input-clear-icon")]'
        )

    def test_find_target_result_row_prefers_first_matching_approval_number(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        first_match = MagicMock()
        second_match = MagicMock()
        first_cell = MagicMock(text="国药准字A 品牌A")
        second_cell = MagicMock(text="国药准字A 品牌B")
        non_match_cell = MagicMock(text="国药准字B 品牌C")
        non_match_row = MagicMock()
        non_match_row.find_element.return_value = non_match_cell
        first_match.find_element.return_value = first_cell
        second_match.find_element.return_value = second_cell
        ks.browser = MagicMock()
        ks.browser.find_elements.return_value = [
            non_match_row,
            first_match,
            second_match,
        ]

        result = ks.find_target_result_row("国药准字A")

        self.assertIs(result, first_match)
        ks.browser.find_elements.assert_called_once_with(
            "xpath",
            '//tbody[@class="kwaishop-tianhe-standard-pc-table-tbody"]/tr',
        )
        first_match.find_element.assert_called_once_with("xpath", "./td[1]")
        second_match.find_element.assert_not_called()

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_shelve_returns_false_when_no_result_row_matches(self, _sleep_mock):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.try_click = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.wait_after_ui_action = MagicMock()
        ks.log_step = MagicMock()
        ks.find_target_result_row = MagicMock(return_value=None)
        ks.driver.doesWebElementExist.return_value = False

        result = ks.shelve(pd.Series({}), "1", "10", "品牌", "1盒装", "国药准字A")

        self.assertFalse(result)
        self.assertEqual(
            ks.error_message,
            "商品信息匹配不上，抖音标品信息：， 健客信息：品牌/1盒装/国药准字A",
        )
        ks.find_target_result_row.assert_called_once_with("国药准字A")

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_shelve_returns_false_when_new_product_button_unavailable(
        self, _sleep_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.try_click = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.wait_after_ui_action = MagicMock()
        ks.log_step = MagicMock()
        target_row = MagicMock()
        category_cell = MagicMock(text="处方药")

        def find_element_side_effect(_by, xpath):
            if xpath == "./td[2]":
                return category_cell
            raise Exception("missing button")

        target_row.find_element.side_effect = find_element_side_effect
        ks.find_target_result_row = MagicMock(return_value=target_row)
        ks.driver.doesWebElementExist.return_value = False

        result = ks.shelve(pd.Series({}), "1", "10", "品牌", "1盒装", "国药准字A")

        self.assertFalse(result)
        self.assertEqual(ks.error_message, "上传失败,无法打开新建商品页面")
        ks.browser.execute_script.assert_not_called()

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_shelve_returns_false_when_flow_type_cannot_be_identified(
        self, _sleep_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.try_click = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.wait_after_ui_action = MagicMock()
        ks.log_step = MagicMock()
        target_row = MagicMock()
        ks.find_target_result_row = MagicMock(return_value=target_row)
        ks.detect_flow_type_from_result_row = MagicMock(return_value=None)
        ks.driver.doesWebElementExist.return_value = False

        result = ks.shelve(pd.Series({}), "1", "10", "品牌", "1盒装", "国药准字A")

        self.assertFalse(result)
        ks.detect_flow_type_from_result_row.assert_called_once_with(target_row)
        ks.browser.execute_script.assert_not_called()

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_shelve_passes_detected_flow_type_to_detail(self, _sleep_mock):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.try_click = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.wait_after_ui_action = MagicMock()
        ks.log_step = MagicMock()
        target_row = MagicMock()
        new_product_button = MagicMock()
        target_row.find_element.return_value = new_product_button
        ks.find_target_result_row = MagicMock(return_value=target_row)
        ks.detect_flow_type_from_result_row = MagicMock(return_value="rx")
        ks.switch_to_latest_window = MagicMock()
        ks.detail = MagicMock(return_value=False)
        ks.driver.doesWebElementExist.return_value = False
        type(ks.browser).window_handles = PropertyMock(
            side_effect=[["main"], ["main", "detail"], ["main"]]
        )

        row = pd.Series({"商品ID": "1"})
        result = ks.shelve(row, "1", "10", "品牌", "1盒装", "国药准字A")

        self.assertFalse(result)
        ks.detect_flow_type_from_result_row.assert_called_once_with(target_row)
        ks.detail.assert_called_once_with(row, "1", "10", "rx")
        new_product_button.click.assert_called_once_with()
        ks.browser.execute_script.assert_not_called()

    def test_continue_to_product_info_confirms_matched_standard_modal(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.driver.wait_for_clickable = MagicMock(return_value=object())
        ks.try_click = MagicMock(return_value=True)
        ks.confirm_existing_draft = MagicMock(return_value=True)
        ks.wait_for_either_modal = MagicMock(return_value="standard")
        ks.wait_for_element = MagicMock(return_value=object())

        result = ks.continue_to_product_info()

        self.assertTrue(result)
        ks.driver.wait_for_clickable.assert_called_once_with(
            '//button[.//span[text()="下一步，完善商品信息"]]', 30
        )
        ks.try_click.assert_any_call('//button[.//span[text()="下一步，完善商品信息"]]')
        ks.wait_for_either_modal.assert_called_once_with(30)
        ks.confirm_existing_draft.assert_not_called()
        ks.try_click.assert_any_call(
            '//div[contains(@class,"kwaishop-goods-nexus-pc-modal-confirm-btns")]//button[.//span[text()="知道了"]]'
        )

    def test_continue_to_product_info_handles_existing_draft_before_standard_modal(
        self,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.driver.wait_for_clickable = MagicMock(return_value=object())
        ks.try_click = MagicMock(return_value=True)
        ks.confirm_existing_draft = MagicMock(return_value=True)
        ks.wait_for_either_modal = MagicMock(side_effect=["draft", "standard"])
        ks.wait_for_element = MagicMock(return_value=object())

        result = ks.continue_to_product_info()

        self.assertTrue(result)
        ks.confirm_existing_draft.assert_called_once_with()
        self.assertEqual(ks.wait_for_either_modal.call_count, 2)
        self.assertEqual(
            [call.args[0] for call in ks.try_click.call_args_list].count(
                '//button[.//span[text()="下一步，完善商品信息"]]'
            ),
            1,
        )

    def test_continue_to_product_info_handles_creation_mode_before_standard_modal(
        self,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.driver.wait_for_clickable = MagicMock(return_value=object())
        ks.try_click = MagicMock(return_value=True)
        ks.confirm_existing_draft = MagicMock(return_value=True)
        ks.confirm_creation_mode = MagicMock(return_value=True)
        ks.wait_for_either_modal = MagicMock(side_effect=["creation", "standard"])
        ks.wait_for_element = MagicMock(return_value=object())

        result = ks.continue_to_product_info()

        self.assertTrue(result)
        ks.confirm_creation_mode.assert_called_once_with()
        ks.confirm_existing_draft.assert_not_called()

    def test_confirm_existing_draft_clicks_primary_confirm(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.wait_for_element = MagicMock(return_value=object())
        ks.try_click = MagicMock(return_value=True)

        with patch(
            "src.kuaishou_sale.main_selenium.time.sleep", return_value=None
        ) as sleep_mock:
            result = ks.confirm_existing_draft()

        self.assertTrue(result)
        ks.wait_for_element.assert_called_once_with(
            '//div[@role="document" and .//span[text()="已有草稿"]]', 5
        )
        sleep_mock.assert_called_once_with(1)
        self.assertEqual(
            [call.args[0] for call in ks.try_click.call_args_list],
            [
                '//div[@role="document" and .//span[text()="已有草稿"]]//label[.//span[text()="发布全新商品"]]',
                '//div[@role="document" and .//span[text()="已有草稿"]]//div[contains(@class,"kwaishop-goods-nexus-pc-modal-footer")]//button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="确 定"]]',
            ],
        )

    def test_confirm_existing_draft_skips_when_modal_missing(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.wait_for_element = MagicMock(return_value=None)
        ks.try_click = MagicMock()

        result = ks.confirm_existing_draft()

        self.assertTrue(result)
        ks.try_click.assert_not_called()

    def test_confirm_creation_mode_selects_publish_new_and_confirms(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.wait_for_element = MagicMock(return_value=object())
        ks.try_click = MagicMock(return_value=True)

        with patch(
            "src.kuaishou_sale.main_selenium.time.sleep", return_value=None
        ) as sleep_mock:
            result = ks.confirm_creation_mode()

        self.assertTrue(result)
        ks.wait_for_element.assert_called_once_with(
            '//div[@role="document" and .//span[text()="请确认商品创建方式"]]', 5
        )
        sleep_mock.assert_called_once_with(1)
        self.assertEqual(
            [call.args[0] for call in ks.try_click.call_args_list],
            [
                '//div[@role="document" and .//span[text()="请确认商品创建方式"]]//label[.//span[text()="发布全新商品"]]',
                '//div[@role="document" and .//span[text()="请确认商品创建方式"]]//div[contains(@class,"kwaishop-goods-nexus-pc-modal-footer")]//button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="确 定"]]',
            ],
        )

    def test_continue_to_product_info_fails_when_next_button_missing(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.driver.wait_for_clickable = MagicMock(return_value=None)
        ks.try_click = MagicMock(return_value=False)
        ks.wait_for_element = MagicMock()

        result = ks.continue_to_product_info()

        self.assertFalse(result)
        ks.wait_for_element.assert_not_called()

    def test_continue_to_product_info_fails_when_no_followup_modal_appears(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.driver.wait_for_clickable = MagicMock(return_value=object())
        ks.try_click = MagicMock(return_value=True)
        ks.confirm_existing_draft = MagicMock(return_value=True)
        ks.wait_for_either_modal = MagicMock(return_value=None)
        ks.wait_for_element = MagicMock()
        ks.error_message = ""

        result = ks.continue_to_product_info()

        self.assertFalse(result)
        self.assertEqual(ks.error_message, "上传失败,未出现后续确认弹窗")

    def test_fill_required_attributes_selects_storage_and_shelf_life(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.get_select_value_by_label = MagicMock(return_value="")
        ks.try_click = MagicMock(return_value=True)
        ks.wait_for_element = MagicMock(return_value=object())

        result = ks.fill_required_attributes()

        self.assertTrue(result)
        ks.try_click.assert_any_call(
            '//label[text()="贮藏"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//div[contains(@class,"kwaishop-goods-nexus-pc-select-selector")]'
        )
        ks.try_click.assert_any_call(
            '//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="常温"]'
        )
        ks.try_click.assert_any_call(
            '//label[text()="剩余有效期"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//div[contains(@class,"kwaishop-goods-nexus-pc-pro-checkableTag") and @title="超过6个月"]'
        )

    def test_fill_required_attributes_fails_when_storage_dropdown_missing(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.get_select_value_by_label = MagicMock(return_value="")
        ks.try_click = MagicMock(return_value=False)
        ks.wait_for_element = MagicMock()

        result = ks.fill_required_attributes()

        self.assertFalse(result)
        ks.wait_for_element.assert_not_called()

    def test_fill_otc_required_attributes_sets_otc_storage_and_fills_expiry(
        self,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        row = pd.Series({"有效期": "48个月"})
        ks.get_select_value_by_label = MagicMock(return_value="")
        ks.try_click = MagicMock(return_value=True)
        expiry_input = MagicMock()
        ks.wait_for_element = MagicMock(side_effect=[object(), expiry_input, object()])
        ks.clear_input = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.get_product_first_image = MagicMock(return_value=r"C:\images\otc.jpg")
        ks.upload_single_image_field = MagicMock(return_value=True)
        ks.upload_otc_detail_image = MagicMock(return_value=True)

        result = ks.fill_otc_required_attributes(row, "1001")

        self.assertTrue(result)
        ks.try_click.assert_any_call(
            '//label[text()="贮藏"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//div[contains(@class,"kwaishop-goods-nexus-pc-select-selector")]'
        )
        ks.try_click.assert_any_call(
            '//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="常温(室温)保存（指0℃～30℃）"]'
        )
        ks.clear_input.assert_called_once_with(
            '//label[text()="有效期"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//input',
        )
        ks.safe_type.assert_called_once_with(
            '//label[text()="有效期"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//input',
            "48",
        )
        ks.try_click.assert_any_call(
            '//label[text()="有效期"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//div[contains(@class,"dynamic-form-unit-selector")]'
        )
        ks.try_click.assert_any_call(
            '//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="个月"]'
        )

    def test_fill_otc_required_attributes_replaces_non_otc_storage_and_sets_expiry(
        self,
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        row = pd.Series({"有效期": "2年"})
        ks.get_select_value_by_label = MagicMock(return_value="常温")
        ks.try_click = MagicMock(return_value=True)
        expiry_input = MagicMock()
        ks.wait_for_element = MagicMock(side_effect=[object(), expiry_input, object()])
        ks.clear_input = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.get_product_first_image = MagicMock(return_value=r"C:\images\otc.jpg")
        ks.upload_single_image_field = MagicMock(return_value=True)
        ks.upload_otc_detail_image = MagicMock(return_value=True)

        result = ks.fill_otc_required_attributes(row, "1001")

        self.assertTrue(result)
        click_calls = [call.args[0] for call in ks.try_click.call_args_list]
        self.assertIn(
            '//label[text()="贮藏"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//div[contains(@class,"kwaishop-goods-nexus-pc-select-selector")]',
            click_calls,
        )
        self.assertIn(
            '//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="常温(室温)保存（指0℃～30℃）"]',
            click_calls,
        )
        ks.clear_input.assert_called_once()
        ks.safe_type.assert_called_once_with(
            '//label[text()="有效期"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//input',
            "2",
        )
        self.assertIn(
            '//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="年"]',
            click_calls,
        )

    def test_fill_otc_required_attributes_skips_prefilled_expiry(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        row = pd.Series({"有效期": "36个月"})
        expiry_input = MagicMock()
        expiry_input.get_attribute.side_effect = lambda name: {
            "value": "24",
            "disabled": "true",
        }.get(name)
        ks.get_select_value_by_label = MagicMock(
            return_value="常温(室温)保存（指0℃～30℃）"
        )
        ks.try_click = MagicMock(return_value=True)
        ks.wait_for_element = MagicMock(return_value=expiry_input)
        ks.clear_input = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.get_product_first_image = MagicMock(return_value=r"C:\images\otc.jpg")
        ks.upload_single_image_field = MagicMock(return_value=True)
        ks.upload_otc_detail_image = MagicMock(return_value=True)

        result = ks.fill_otc_required_attributes(row, "1001")

        self.assertTrue(result)
        ks.clear_input.assert_not_called()
        ks.safe_type.assert_not_called()
        click_calls = [call.args[0] for call in ks.try_click.call_args_list]
        self.assertNotIn(
            '//label[text()="有效期"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//div[contains(@class,"dynamic-form-unit-selector")]',
            click_calls,
        )

    def test_fill_otc_required_attributes_uploads_shared_product_image_in_order(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        expiry_input = MagicMock()
        expiry_input.get_attribute.return_value = "36"
        image_path = r"C:\images\otc.jpg"
        ks.get_select_value_by_label = MagicMock(
            return_value="常温(室温)保存（指0℃～30℃）"
        )
        ks.try_click = MagicMock(return_value=True)
        ks.wait_for_element = MagicMock(side_effect=[expiry_input, object()])
        ks.clear_input = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.get_product_first_image = MagicMock(return_value=image_path)
        ks.upload_single_image_field = MagicMock(return_value=True)
        ks.upload_otc_detail_image = MagicMock(return_value=True)

        result = ks.fill_otc_required_attributes(
            pd.Series({"有效期": "36个月"}), "1001"
        )

        self.assertTrue(result)
        ks.get_product_first_image.assert_called_once_with("1001")
        self.assertEqual(
            ks.upload_single_image_field.call_args_list,
            [
                call("产品说明书", image_path),
                call("药品注册证书", image_path),
            ],
        )
        ks.upload_otc_detail_image.assert_called_once_with(image_path)

    def test_fill_otc_required_attributes_stops_when_product_manual_upload_fails(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        expiry_input = MagicMock()
        expiry_input.get_attribute.return_value = "36"
        image_path = r"C:\images\otc.jpg"
        ks.error_message = ""
        ks.get_select_value_by_label = MagicMock(
            return_value="常温(室温)保存（指0℃～30℃）"
        )
        ks.try_click = MagicMock(return_value=True)
        ks.wait_for_element = MagicMock(side_effect=[expiry_input, object()])
        ks.clear_input = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.get_product_first_image = MagicMock(return_value=image_path)
        ks.upload_otc_detail_image = MagicMock(return_value=True)

        def set_manual_error(*_args, **_kwargs):
            ks.error_message = "上传失败,产品说明书未上传成功"
            return False

        ks.upload_single_image_field = MagicMock(side_effect=set_manual_error)

        result = ks.fill_otc_required_attributes(
            pd.Series({"有效期": "36个月"}), "1001"
        )

        self.assertFalse(result)
        self.assertEqual(ks.error_message, "上传失败,产品说明书未上传成功")
        self.assertEqual(
            ks.upload_single_image_field.call_args_list,
            [call("产品说明书", image_path)],
        )
        ks.upload_otc_detail_image.assert_not_called()

    def test_fill_otc_required_attributes_stops_when_product_image_download_fails(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        expiry_input = MagicMock()
        expiry_input.get_attribute.return_value = "36"
        ks.error_message = "上传失败,下载商品首图失败"
        ks.get_select_value_by_label = MagicMock(
            return_value="常温(室温)保存（指0℃～30℃）"
        )
        ks.try_click = MagicMock(return_value=True)
        ks.wait_for_element = MagicMock(side_effect=[expiry_input, object()])
        ks.clear_input = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.get_product_first_image = MagicMock(return_value=False)
        ks.upload_single_image_field = MagicMock(return_value=True)
        ks.upload_otc_detail_image = MagicMock(return_value=True)

        result = ks.fill_otc_required_attributes(
            pd.Series({"有效期": "36个月"}), "1001"
        )

        self.assertFalse(result)
        self.assertEqual(ks.error_message, "上传失败,下载商品首图失败")
        ks.upload_single_image_field.assert_not_called()
        ks.upload_otc_detail_image.assert_not_called()

    def test_fill_otc_required_attributes_stops_when_registration_upload_fails(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        expiry_input = MagicMock()
        expiry_input.get_attribute.return_value = "36"
        image_path = r"C:\images\otc.jpg"
        ks.error_message = ""
        ks.get_select_value_by_label = MagicMock(
            return_value="常温(室温)保存（指0℃～30℃）"
        )
        ks.try_click = MagicMock(return_value=True)
        ks.wait_for_element = MagicMock(side_effect=[expiry_input, object()])
        ks.clear_input = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.get_product_first_image = MagicMock(return_value=image_path)
        ks.upload_otc_detail_image = MagicMock(return_value=True)

        def upload_registration(*args, **_kwargs):
            if args[0] == "药品注册证书":
                ks.error_message = "上传失败,药品注册证书未上传成功"
                return False
            return True

        ks.upload_single_image_field = MagicMock(side_effect=upload_registration)

        result = ks.fill_otc_required_attributes(
            pd.Series({"有效期": "36个月"}), "1001"
        )

        self.assertFalse(result)
        self.assertEqual(ks.error_message, "上传失败,药品注册证书未上传成功")
        self.assertEqual(
            ks.upload_single_image_field.call_args_list,
            [
                call("产品说明书", image_path),
                call("药品注册证书", image_path),
            ],
        )
        ks.upload_otc_detail_image.assert_not_called()

    def test_fill_otc_required_attributes_stops_when_detail_image_upload_fails(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        expiry_input = MagicMock()
        expiry_input.get_attribute.return_value = "36"
        image_path = r"C:\images\otc.jpg"
        ks.error_message = ""
        ks.get_select_value_by_label = MagicMock(
            return_value="常温(室温)保存（指0℃～30℃）"
        )
        ks.try_click = MagicMock(return_value=True)
        ks.wait_for_element = MagicMock(side_effect=[expiry_input, object()])
        ks.clear_input = MagicMock(return_value=True)
        ks.safe_type = MagicMock(return_value=True)
        ks.get_product_first_image = MagicMock(return_value=image_path)
        ks.upload_single_image_field = MagicMock(return_value=True)

        def fail_detail(*_args, **_kwargs):
            ks.error_message = "上传失败,商品详情图未上传成功"
            return False

        ks.upload_otc_detail_image = MagicMock(side_effect=fail_detail)

        result = ks.fill_otc_required_attributes(
            pd.Series({"有效期": "36个月"}), "1001"
        )

        self.assertFalse(result)
        self.assertEqual(ks.error_message, "上传失败,商品详情图未上传成功")
        self.assertEqual(
            ks.upload_single_image_field.call_args_list,
            [
                call("产品说明书", image_path),
                call("药品注册证书", image_path),
            ],
        )
        ks.upload_otc_detail_image.assert_called_once_with(image_path)

    def test_get_select_value_by_label_reads_selected_item_title_when_input_empty(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        input_element = MagicMock()
        input_element.get_attribute.return_value = ""
        selected_item = MagicMock()
        selected_item.get_attribute.return_value = "常温"
        selected_item.text = "常温"
        ks.wait_for_element = MagicMock(side_effect=[input_element, selected_item])

        value = ks.get_select_value_by_label("贮藏")

        self.assertEqual(value, "常温")

    def test_collect_indexed_values_reads_all_spec_columns(self):
        row = pd.Series(
            {
                "规格": "1盒装",
                "规格.1": "2盒装",
                "规格.2": "",
                "价格": "59",
            }
        )

        values = KuaishouSaleSelenium._collect_indexed_values(row, "规格")

        self.assertEqual(values, ["1盒装", "2盒装"])

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_fill_package_types_types_each_spec_value(self, sleep_mock):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.driver.wait_for_clickable = MagicMock(return_value=object())
        ks.try_click = MagicMock(return_value=True)
        custom_rule = MagicMock()
        custom_rule.text = "自定义输入"
        ks.wait_for_element = MagicMock(
            side_effect=[
                object(),
                custom_rule,
                object(),
                object(),
                custom_rule,
                object(),
            ]
        )
        row = pd.Series({"规格": "1盒装", "规格.1": "2盒装"})

        result = ks.fill_package_types(row)

        self.assertTrue(result)
        ks.browser.execute_script.assert_called_once_with(
            "document.getElementById('SkuAndPrice').scrollIntoView({block: 'center', behavior: 'smooth'});"
        )
        click_calls = [call.args[0] for call in ks.try_click.call_args_list]
        self.assertIn(
            '(//div[@id="kpro-goods-spec-pc"]//div[contains(@id,"new-value-item")]//input[@placeholder="填写并新增规格值"])',
            click_calls,
        )
        self.assertIn(
            '(//div[@id="kpro-goods-spec-pc"]//div[contains(@id,"new-value-item")]//input[@placeholder="填写并新增规格值"])',
            click_calls,
        )
        wait_calls = [call.args[0] for call in ks.wait_for_element.call_args_list]
        self.assertIn(
            '(//div[@id="kpro-goods-spec-pc"]//div[contains(@id,"new-value-item")]//input[@placeholder="填写并新增规格值"])',
            wait_calls,
        )
        expected_calls = [
            (
                '//div[contains(@class,"kwaishop-goods-nexus-pc-popover-inner-content")]//div[@id="measureDynamicForm"]//input[contains(@class,"kwaishop-goods-nexus-pc-input")][1]',
                "1盒装",
            ),
            (
                '//div[contains(@class,"kwaishop-goods-nexus-pc-popover-inner-content")]//div[@id="measureDynamicForm"]//input[contains(@class,"kwaishop-goods-nexus-pc-input")][1]',
                "2盒装",
            ),
        ]
        actual_calls = [call.args for call in ks.driver.safe_type.call_args_list]
        self.assertEqual(actual_calls, expected_calls)
        self.assertEqual(
            ks.driver.wait_for_clickable.call_count,
            2,
        )
        self.assertEqual(
            click_calls.count(
                '//div[contains(@class,"kwaishop-goods-nexus-pc-popover-inner-content")]//button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="确 定"]]'
            ),
            2,
        )
        self.assertGreaterEqual(sleep_mock.call_count, 2)

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_fill_package_types_unchecks_prefilled_spec_before_typing(self, sleep_mock):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.driver.wait_for_clickable = MagicMock(return_value=object())
        ks.try_click = MagicMock(return_value=True)
        prefilled_input = MagicMock()
        empty_input = MagicMock()
        prefilled_checkbox = MagicMock()
        prefilled_input.get_attribute.side_effect = (
            lambda name: "斧标驱风油28毫升" if name == "value" else ""
        )
        empty_input.get_attribute.side_effect = lambda name: "" if name == "value" else ""
        prefilled_input.find_element.return_value = prefilled_checkbox
        ks.browser.find_elements.return_value = [prefilled_input, empty_input]
        custom_rule = MagicMock()
        custom_rule.text = "自定义输入"
        ks.wait_for_element = MagicMock(
            side_effect=[object(), custom_rule, object()]
        )
        row = pd.Series({"规格": "1盒装"})

        result = ks.fill_package_types(row)

        self.assertTrue(result)
        ks.browser.find_elements.assert_called_once_with(
            "xpath",
            '//div[@id="kpro-goods-spec-pc"]//input[@placeholder="填写并新增规格值"]',
        )
        prefilled_input.find_element.assert_called_once_with(
            "xpath",
            './ancestor::*[contains(@class,"kwaishop-goods-nexus-pc-formily-array-items-item-inner") or starts-with(@id,"new-value-item")][1]//label[contains(@class,"kwaishop-goods-nexus-pc-checkbox-wrapper") and contains(@class,"checked") and not(contains(@class,"disabled"))]',
        )
        prefilled_checkbox.click.assert_called_once_with()
        empty_input.find_element.assert_not_called()
        self.assertGreaterEqual(sleep_mock.call_count, 1)

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_fill_package_types_switches_rule_to_custom_input_for_otc_when_needed(
        self, sleep_mock
    ):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.driver.wait_for_clickable = MagicMock(return_value=object())
        ks.try_click = MagicMock(return_value=True)
        rule_value = MagicMock()
        rule_value.text = "三类组合"
        ks.wait_for_element = MagicMock(
            side_effect=[object(), rule_value, object(), object()]
        )
        row = pd.Series({"规格": "3盒"})

        result = ks.fill_package_types(row, "otc")

        self.assertTrue(result)
        click_calls = [call.args[0] for call in ks.try_click.call_args_list]
        self.assertIn(
            '//div[contains(@class,"kwaishop-goods-nexus-pc-popover-inner-content")]//label[text()="选择规则"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-form-item")]//div[contains(@class,"kwaishop-goods-nexus-pc-select-selector")]',
            click_calls,
        )
        self.assertIn(
            '//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="自定义输入"]',
            click_calls,
        )
        ks.driver.safe_type.assert_called_once_with(
            '//div[contains(@class,"kwaishop-goods-nexus-pc-popover-inner-content")]//div[@id="measureDynamicForm"]//input[contains(@class,"kwaishop-goods-nexus-pc-input")][1]',
            "3盒",
            timeout=10,
        )
        self.assertGreaterEqual(sleep_mock.call_count, 1)

    @patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None)
    def test_fill_package_types_does_not_switch_rule_for_rx(self, sleep_mock):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.browser = MagicMock()
        ks.driver = MagicMock()
        ks.driver.wait_for_clickable = MagicMock(return_value=object())
        ks.try_click = MagicMock(return_value=True)
        rule_value = MagicMock()
        rule_value.text = "三类组合"
        ks.wait_for_element = MagicMock(side_effect=[object(), rule_value])
        row = pd.Series({"规格": "3盒"})

        result = ks.fill_package_types(row, "rx")

        self.assertTrue(result)
        click_calls = [call.args[0] for call in ks.try_click.call_args_list]
        self.assertNotIn(
            '//div[contains(@class,"kwaishop-goods-nexus-pc-popover-inner-content")]//label[text()="选择规则"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-form-item")]//div[contains(@class,"kwaishop-goods-nexus-pc-select-selector")]',
            click_calls,
        )
        self.assertNotIn(
            '//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="自定义输入"]',
            click_calls,
        )
        ks.driver.safe_type.assert_called_once_with(
            '//div[contains(@class,"kwaishop-goods-nexus-pc-popover-inner-content")]//div[@id="measureDynamicForm"]//input[contains(@class,"kwaishop-goods-nexus-pc-input")][1]',
            "3盒",
            timeout=10,
        )
        self.assertGreaterEqual(sleep_mock.call_count, 1)

    def test_price_item_fills_each_sku_row_by_package_type(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.fill_package_types = MagicMock(return_value=True)
        row = pd.Series(
            {
                "规格": "1盒装",
                "库存": "8",
                "价格": "59",
                "商家sku": "sku-1",
                "规格.1": "2盒装",
                "库存.1": "8",
                "价格.1": "118",
                "商家sku.1": "sku-2",
            }
        )

        result = ks.price_item(row, "151509", "59")

        self.assertTrue(result)
        expected_calls = [
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="1盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][2]//input',
                "8",
            ),
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="1盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][3]//input',
                "59",
            ),
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="1盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][4]//input',
                "sku-1",
            ),
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="2盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][2]//input',
                "8",
            ),
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="2盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][3]//input',
                "118",
            ),
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="2盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][4]//input',
                "sku-2",
            ),
        ]
        actual_calls = [call.args for call in ks.driver.safe_type.call_args_list]
        self.assertEqual(actual_calls, expected_calls)

    def test_price_item_uses_indexed_stock_columns(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.fill_package_types = MagicMock(return_value=True)
        row = pd.Series(
            {
                "规格": "1盒装",
                "库存": "8",
                "价格": "59",
                "商家sku": "sku-1",
                "规格.1": "2盒装",
                "库存.1": "16",
                "价格.1": "118",
                "商家sku.1": "sku-2",
            }
        )

        result = ks.price_item(row, "151509", "59")

        self.assertTrue(result)
        expected_calls = [
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="1盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][2]//input',
                "8",
            ),
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="1盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][3]//input',
                "59",
            ),
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="1盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][4]//input',
                "sku-1",
            ),
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="2盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][2]//input',
                "16",
            ),
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="2盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][3]//input',
                "118",
            ),
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="2盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][4]//input',
                "sku-2",
            ),
        ]
        actual_calls = [call.args for call in ks.driver.safe_type.call_args_list]
        self.assertEqual(actual_calls, expected_calls)

    def test_price_item_skips_stock_when_columns_are_missing(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.error_message = ""
        ks.fill_package_types = MagicMock(return_value=True)
        row = pd.Series(
            {
                "规格": "1盒装",
                "价格": "59",
                "商家sku": "sku-1",
                "规格.1": "2盒装",
                "价格.1": "118",
                "商家sku.1": "sku-2",
            }
        )

        result = ks.price_item(row, "151509", "59")

        self.assertTrue(result)
        expected_calls = [
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="1盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][3]//input',
                "59",
            ),
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="1盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][4]//input',
                "sku-1",
            ),
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="2盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][3]//input',
                "118",
            ),
            (
                '//div[@id="skuTable"]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-row ")][./div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][1][normalize-space()="2盒"]]//div[contains(concat(" ",normalize-space(@class)," ")," ant-table-cell ")][4]//input',
                "sku-2",
            ),
        ]
        actual_calls = [call.args for call in ks.driver.safe_type.call_args_list]
        self.assertEqual(actual_calls, expected_calls)

    def test_fill_sku_row_falls_back_to_legacy_table_structure(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.driver.doesWebElementExist.side_effect = (
            lambda xpath: "//tbody/tr" in xpath
        )
        ks.driver.safe_type.return_value = True
        ks.wait_after_ui_action = MagicMock()

        ks._fill_sku_row("1盒", "8", "59", "sku-1")

        expected_calls = [
            (
                '//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="1盒"]]//td[2]//input',
                "8",
            ),
            (
                '//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="1盒"]]//td[3]//input',
                "59",
            ),
            (
                '//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="1盒"]]//td[4]//input',
                "sku-1",
            ),
        ]
        actual_calls = [call.args for call in ks.driver.safe_type.call_args_list]
        self.assertEqual(actual_calls, expected_calls)

    def test_submit_for_review_clicks_bottom_primary_button(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.driver.wait_for_clickable = MagicMock(return_value=object())
        ks.try_click = MagicMock(return_value=True)
        ks.wait_for_element = MagicMock(return_value=None)

        result = ks.submit_for_review()

        self.assertTrue(result)
        ks.driver.wait_for_clickable.assert_called_once_with(
            '//div[contains(@class,"buttonGroup")]/button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="提交审核"]]',
            30,
        )
        self.assertEqual(
            ks.try_click.call_args_list[0].args[0],
            '//div[contains(@class,"buttonGroup")]/button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="提交审核"]]',
        )

    def test_submit_for_review_continues_when_diagnosis_modal_appears(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.driver.wait_for_clickable = MagicMock(return_value=object())
        ks.try_click = MagicMock(return_value=True)
        ks.wait_for_element = MagicMock(side_effect=[object(), object()])

        with patch("src.kuaishou_sale.main_selenium.time.sleep", return_value=None):
            result = ks.submit_for_review()

        self.assertTrue(result)
        self.assertEqual(
            [call.args[0] for call in ks.try_click.call_args_list],
            [
                '//div[contains(@class,"buttonGroup")]/button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="提交审核"]]',
                '//div[@role="document" and .//span[text()="诊断"]]//button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="继续提交"]]',
            ],
        )

    def test_ensure_refund_rule_selected_chooses_default_when_missing(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        ks.wait_for_element = MagicMock(side_effect=[None, object()])
        ks.try_click = MagicMock(return_value=True)
        ks.log_step = MagicMock()

        result = ks.ensure_refund_rule_selected()

        self.assertTrue(result)
        ks.log_step.assert_any_call(
            "退货规则", "未检测到值，自动选择不支持7天无理由退货"
        )
        ks.try_click.assert_any_call(
            '//span[contains(@class,"formItem-label") and normalize-space()="退货规则"]/ancestor::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-label")]/following-sibling::div[contains(@class,"kwaishop-goods-nexus-pc-formily-item-control")]//div[contains(@class,"kwaishop-goods-nexus-pc-select-selector")]'
        )
        ks.try_click.assert_any_call(
            '//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="不支持7天无理由退货"]'
        )

    def test_ensure_refund_rule_selected_skips_when_value_already_exists(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.error_message = ""
        ks.wait_for_element = MagicMock(return_value=object())
        ks.try_click = MagicMock(return_value=True)
        ks.log_step = MagicMock()

        result = ks.ensure_refund_rule_selected()

        self.assertTrue(result)
        ks.log_step.assert_any_call("退货规则", "已有值，跳过")
        ks.try_click.assert_not_called()


if __name__ == "__main__":
    unittest.main()

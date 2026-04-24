import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

from src.kuaishou_sale.main_selenium import KuaishouSaleSelenium


class TestKuaishouSaleSelenium(unittest.TestCase):
    @patch("src.kuaishou_sale.main_selenium.Driver")
    @patch("src.kuaishou_sale.main_selenium.sincerely_detection")
    def test_init_uses_sincerely_driver_stack(self, detection_mock, driver_cls_mock):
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
        ks.upload_one_image = MagicMock()
        ks.upload_by_dialog = MagicMock()
        ks.try_click = MagicMock()
        ks.driver.doesWebElementExist.return_value = False
        ks.browser.find_elements.return_value = []

        result = ks.upload_imgs()

        self.assertFalse(result)
        self.assertEqual(ks.error_message, "上传失败,默认图片不存在")
        ks.upload_one_image.assert_not_called()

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
        ks.upload_one_image = MagicMock(return_value=True)
        ks.upload_by_dialog = MagicMock()
        ks.try_click = MagicMock()
        ks.driver.doesWebElementExist.return_value = False
        ks.browser.find_elements.side_effect = [
            [MagicMock(), MagicMock()],
            [MagicMock()],
        ]

        result = ks.upload_imgs()

        self.assertTrue(result)
        ks.upload_one_image.assert_not_called()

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
            result = ks.detail(pd.Series({}), "1001", "10")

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
        ks.wait_for_element = MagicMock(return_value=object())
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
                "1",
            ),
            (
                '//div[contains(@class,"kwaishop-goods-nexus-pc-popover-inner-content")]//div[@id="measureDynamicForm"]//input[contains(@class,"kwaishop-goods-nexus-pc-input")][1]',
                "2",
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
            (
                '//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="2盒"]]//td[2]//input',
                "8",
            ),
            (
                '//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="2盒"]]//td[3]//input',
                "118",
            ),
            (
                '//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="2盒"]]//td[4]//input',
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
            (
                '//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="2盒"]]//td[2]//input',
                "16",
            ),
            (
                '//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="2盒"]]//td[3]//input',
                "118",
            ),
            (
                '//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="2盒"]]//td[4]//input',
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
                '//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="1盒"]]//td[3]//input',
                "59",
            ),
            (
                '//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="1盒"]]//td[4]//input',
                "sku-1",
            ),
            (
                '//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="2盒"]]//td[3]//input',
                "118",
            ),
            (
                '//div[@id="skuTable"]//tbody/tr[td[1][normalize-space()="2盒"]]//td[4]//input',
                "sku-2",
            ),
        ]
        actual_calls = [call.args for call in ks.driver.safe_type.call_args_list]
        self.assertEqual(actual_calls, expected_calls)

    def test_submit_for_review_clicks_bottom_primary_button(self):
        ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
        ks.driver = MagicMock()
        ks.driver.wait_for_clickable = MagicMock(return_value=object())
        ks.try_click = MagicMock(return_value=True)

        result = ks.submit_for_review()

        self.assertTrue(result)
        ks.driver.wait_for_clickable.assert_called_once_with(
            '//div[contains(@class,"buttonGroup")]/button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="提交审核"]]',
            30,
        )
        ks.try_click.assert_called_once_with(
            '//div[contains(@class,"buttonGroup")]/button[contains(@class,"kwaishop-goods-nexus-pc-btn-primary") and .//span[text()="提交审核"]]'
        )


if __name__ == "__main__":
    unittest.main()

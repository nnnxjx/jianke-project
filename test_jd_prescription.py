import unittest
import os
from unittest.mock import MagicMock, patch

from src.jd_prescription.main import JdPrescription


class TestJdPrescription(unittest.TestCase):
    def test_select_latest_downloaded_file_prioritizes_current_batch(self):
        folder = "C:/tmp/jd"
        new_files = {"a.csv", "b.csv"}
        mtime_map = {
            os.path.join(folder, "a.csv"): 10,
            os.path.join(folder, "b.csv"): 20,
            os.path.join(folder, "old.csv"): 999,
        }

        selected = JdPrescription._select_latest_downloaded_file(
            folder=folder,
            filenames=new_files,
            mtime_provider=mtime_map.get,
        )

        self.assertEqual(selected, os.path.join(folder, "b.csv"))

    def test_account_workspace_uses_isolated_account_folders(self):
        base_download = "C:/Users/test/Downloads"
        base_csv = "C:/Users/test/Reports"

        d1, c1 = JdPrescription._account_workspace(
            base_download=base_download,
            base_csv=base_csv,
            account_identifier="shop:a/b",
        )
        d2, c2 = JdPrescription._account_workspace(
            base_download=base_download,
            base_csv=base_csv,
            account_identifier="shop:b/c",
        )

        self.assertNotEqual(d1, d2)
        self.assertNotEqual(c1, c2)
        self.assertIn("shop_a_b", d1)
        self.assertIn("shop_b_c", d2)

    def test_should_wait_login_verification_for_sms_prompt(self):
        should_wait = JdPrescription._should_wait_login_verification(
            current_url="https://passport.shop.jd.com/login/index.action/jdm",
            page_source='<div>请输入短信验证码</div>',
        )
        self.assertTrue(should_wait)

    def test_should_not_wait_login_verification_after_login_success(self):
        should_wait = JdPrescription._should_wait_login_verification(
            current_url="https://rx.shop.jd.com/rx/rxInfo_list.action",
            page_source='<div>请输入短信验证码</div>',
        )
        self.assertFalse(should_wait)


    @patch("src.jd_prescription.main.time.sleep", return_value=None)
    def test_login_waits_for_manual_verification_after_submit(self, _mock_sleep):
        jd = JdPrescription.__new__(JdPrescription)
        jd.browser = MagicMock()
        jd.driver = MagicMock()
        jd.driver.find_element.return_value = MagicMock()
        jd.driver.doesWebElementExist.return_value = False

        with patch.object(JdPrescription, "_wait_for_login_verification", autospec=True) as wait_mock:
            jd.login("demo", "secret")

        wait_mock.assert_called_once_with(jd)


if __name__ == "__main__":
    unittest.main()

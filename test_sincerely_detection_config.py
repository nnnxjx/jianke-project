import os
import sys
import unittest
from unittest.mock import MagicMock, mock_open, patch

sys.path.append(os.path.join(os.path.dirname(__file__), "src"))

from src.common.utils.driver import sincerely_detection


class TestSincerelyDetectionConfig(unittest.TestCase):
    @patch("src.common.utils.driver.webdriver.Chrome")
    @patch("src.common.utils.driver.webdriver.ChromeOptions")
    @patch("src.common.utils.driver.Service")
    @patch("src.common.utils.driver._get_chromedriver_path", return_value="driver.exe")
    @patch("src.common.utils.driver.os.path.exists", return_value=True)
    @patch("src.common.utils.driver.os.environ.get")
    def test_sincerely_detection_uses_default_profile_without_stealth_flags(
        self,
        env_get_mock,
        _exists_mock,
        _driver_path_mock,
        _service_mock,
        options_cls_mock,
        chrome_cls_mock,
    ):
        env_get_mock.return_value = r"C:\Users\test\AppData\Local"
        options = MagicMock()
        options_cls_mock.return_value = options
        browser = MagicMock()
        chrome_cls_mock.return_value = browser

        with patch("builtins.open", mock_open(read_data="console.log('x')")):
            sincerely_detection()

        add_argument_calls = [
            call.args[0] for call in options.add_argument.call_args_list
        ]
        self.assertIn(
            r"--user-data-dir=C:\Users\test\AppData\Local\Chromium\User Data",
            add_argument_calls,
        )
        self.assertIn("--profile-directory=Default", add_argument_calls)
        self.assertNotIn(
            "--disable-blink-features=AutomationControlled", add_argument_calls
        )
        options.add_experimental_option.assert_not_called()
        browser.execute_cdp_cmd.assert_not_called()


if __name__ == "__main__":
    unittest.main()

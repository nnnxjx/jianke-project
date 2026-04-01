import os
import shutil
import sys
import unittest
import uuid


PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src"))

from common.utils import driver  # noqa: E402


class TestDriverVersion(unittest.TestCase):
    def test_get_browser_major_version_uses_latest_version_folder(self):
        tmpdir = os.path.join(PROJECT_ROOT, f"_tmp_driver_test_{uuid.uuid4().hex}")
        os.makedirs(tmpdir, exist_ok=True)
        try:
            app_dir = os.path.join(tmpdir, "Application")
            os.makedirs(os.path.join(app_dir, "145.0.1.2"))
            os.makedirs(os.path.join(app_dir, "146.0.7680.153"))
            chrome_exe = os.path.join(app_dir, "chrome.exe")
            open(chrome_exe, "w", encoding="utf-8").close()

            major = driver._get_browser_major_version(chrome_exe)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

        self.assertEqual(major, "146")

    def test_get_browser_major_version_raises_when_no_version_folder(self):
        tmpdir = os.path.join(PROJECT_ROOT, f"_tmp_driver_test_{uuid.uuid4().hex}")
        os.makedirs(tmpdir, exist_ok=True)
        try:
            app_dir = os.path.join(tmpdir, "Application")
            os.makedirs(app_dir)
            chrome_exe = os.path.join(app_dir, "chrome.exe")
            open(chrome_exe, "w", encoding="utf-8").close()

            with self.assertRaises(RuntimeError):
                driver._get_browser_major_version(chrome_exe)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_pick_cft_download_url_prefers_requested_platform(self):
        versions = [
            {
                "version": "146.0.7680.100",
                "downloads": {
                    "chromedriver": [
                        {"platform": "win32", "url": "https://example.com/win32_100.zip"},
                        {"platform": "win64", "url": "https://example.com/win64_100.zip"},
                    ]
                },
            },
            {
                "version": "146.0.7680.153",
                "downloads": {
                    "chromedriver": [
                        {"platform": "win32", "url": "https://example.com/win32_153.zip"},
                        {"platform": "win64", "url": "https://example.com/win64_153.zip"},
                    ]
                },
            },
        ]

        url = driver._pick_cft_download_url(versions, major="146", os_type="win64")
        self.assertEqual(url, "https://example.com/win64_153.zip")


if __name__ == "__main__":
    unittest.main()

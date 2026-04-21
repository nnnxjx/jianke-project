import pathlib
import tomllib
import unittest


ROOT = pathlib.Path(__file__).resolve().parent


class TestKuaishouSeleniumBuildConfig(unittest.TestCase):
    def test_pyproject_declares_runtime_and_build_dependencies(self):
        pyproject_path = ROOT / "pyproject.toml"
        self.assertTrue(pyproject_path.exists())

        data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
        dependencies = set(data["project"]["dependencies"])
        build_dependencies = set(data["project"]["optional-dependencies"]["build"])

        self.assertIn("selenium>=4.0", dependencies)
        self.assertIn("pandas>=2.0", dependencies)
        self.assertIn("requests>=2.0", dependencies)
        self.assertIn("webdriver-manager>=4.0", dependencies)
        self.assertIn("undetected-chromedriver>=3.5", dependencies)
        self.assertIn("pyautogui>=0.9", dependencies)
        self.assertIn("pyperclip>=1.8", dependencies)
        self.assertIn("beautifulsoup4>=4.0", dependencies)
        self.assertIn("cryptography>=42.0", dependencies)
        self.assertIn("pyinstaller>=6.0", build_dependencies)

    def test_spec_targets_selenium_entrypoint(self):
        spec_path = ROOT / "kuaishou_selenium.spec"
        self.assertTrue(spec_path.exists())

        spec_text = spec_path.read_text(encoding="utf-8")
        self.assertIn("src\\\\kuaishou_sale\\\\main_selenium.py", spec_text)
        self.assertIn("name = 'kuaishou-selenium-", spec_text)
        self.assertIn("icon='./resources/icon/ks.ico'", spec_text)


if __name__ == "__main__":
    unittest.main()

import time
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.common.exceptions import TimeoutException, StaleElementReferenceException


class Driver:
    def __init__(self, driver: WebDriver) -> None:
        self.browser = driver

    def isAlertPersent(self):
        try:
            self.browser.switch_to.alert
            return True
        except Exception as e:
            return False

    def find_element(self, xpath):
        try:
            element = WebDriverWait(self.browser, 10).until(
                EC.element_to_be_clickable((By.XPATH, xpath))
            )
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
                element,
            )
            return element
        except Exception as e:
            print(e)
            return None

    def closeMoreHandles(self):
        window_handles = self.browser.window_handles
        while len(window_handles) > 1:
            self.browser.switch_to.window(window_handles[-1])
            self.browser.close()
            window_handles = self.browser.window_handles
        self.browser.switch_to.window(window_handles[0])

    def doesWebElementExist(self, xpath: str):
        try:
            self.browser.find_element(By.XPATH, xpath)
            return True
        except Exception as e:
            return False

    def clickBlankArea(self):
        action = ActionChains(self.browser)
        action.move_by_offset(0, 0).click().perform()

    def element_blur(self):
        self.browser.execute_script(
            "arguments[0].blur();", self.browser.switch_to.active_element
        )

    def element_focus(self, element):
        self.browser.execute_script("arguments[0].focus();", element)
        self.browser.execute_script("arguments[0].click();", element)

    def waitThirdplatform(self, keywordinurl, timeout=120):
        while True:
            if keywordinurl in self.browser.current_url:
                return True
            timeout = timeout - 1
            time.sleep(1)
            if timeout < 0:
                return False

    def checkDevTools(self):
        self.browser.execute_script(
            "document.oncontextmenu = function () {return false;};"
        )
        self.browser.execute_script(
            "document.onkeydown = function (e) {if (e.keyCode === 123) {return false;}};"
        )

    def deleteEle(self, xpath):
        self.browser.execute_script(
            "var ele = document.evaluate('"
            + xpath
            + "',document).iterateNext();ele.parentNode.removeChild(ele);"
        )

    def not_remember_password(self, xpath):
        self.browser.execute_script(
            'document.evaluate(\'{}\',document).iterateNext().setAttribute("autocomplete", "new-password");'.format(
                xpath
            )
        )

    def coverEle(self, xpath, color="white"):
        js = """
        var coverDiv = document.createElement("div");
        coverDiv.style.position = "absolute";
        coverDiv.style.top = 0;coverDiv.style.left = 0;
        coverDiv.style.width = "100%";
        coverDiv.style.height = "100%";
        coverDiv.style.backgroundColor = "{}";
        coverDiv.style.zIndex = 1000;
        var ele = document.evaluate(\'{}\',document).iterateNext();
        ele.style.position="relative";
        ele.appendChild(coverDiv);
        """.format(color, xpath)
        self.browser.execute_script(js)

    def wait_for_element(self, xpath, timeout=10):
        """等待元素出现"""
        try:
            element = WebDriverWait(self.browser, timeout).until(
                EC.presence_of_element_located((By.XPATH, xpath))
            )
            return element
        except TimeoutException:
            return None

    def wait_for_clickable(self, xpath, timeout=10):
        """等待元素可点击"""
        try:
            element = WebDriverWait(self.browser, timeout).until(
                EC.element_to_be_clickable((By.XPATH, xpath))
            )
            return element
        except TimeoutException:
            return None

    def safe_click(self, xpath, timeout=10):
        """安全点击元素，遇到 stale element 自动按 xpath 重新定位重试。"""
        for _ in range(3):
            element = self.wait_for_element(xpath, timeout)
            if not element:
                return False
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
                element,
            )
            time.sleep(0.3)  # 等待滚动与可能的重渲染稳定
            try:
                element.click()
                return True
            except StaleElementReferenceException:
                time.sleep(0.5)
                continue
            except Exception:
                # 如果普通点击失败，尝试JS点击
                try:
                    self.browser.execute_script("arguments[0].click();", element)
                    return True
                except StaleElementReferenceException:
                    time.sleep(0.5)
                    continue
                except Exception:
                    return False
        return False

    def safe_type(self, xpath, text, clear=True, timeout=10):
        """安全输入文本，遇到 stale element 自动重新定位重试。"""
        for _ in range(3):
            element = self.wait_for_element(xpath, timeout)
            if not element:
                return False
            self.browser.execute_script(
                "arguments[0].scrollIntoView({block: 'center',behavior: 'smooth' , inline: 'center'});",
                element,
            )
            time.sleep(0.3)
            try:
                if clear:
                    element.clear()
                element.send_keys(text)
                return True
            except StaleElementReferenceException:
                time.sleep(0.5)
                continue
            except Exception:
                return False
        return False

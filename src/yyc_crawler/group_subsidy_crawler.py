"""Collect the Yaoex group-buying and subsidy hot lists in one login session."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlparse

from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

cur_path = os.path.abspath(os.path.dirname(__file__))
root_path = os.path.split(cur_path)[0]
if root_path not in sys.path:
    sys.path.append(root_path)

from common.service import raw_quote_service  # noqa: E402
from common.utils.driver import Driver, detection  # noqa: E402


GROUP_BUYING_URL = "https://mall.yaoex.com/groupBuying/#/home"
HUNDRED_SUBSIDY_URL = "https://mall.yaoex.com/v2/hundredSubsidy/#/home?labelId=918"
GROUP_BUYING_SOURCE = "group_buying"
HUNDRED_SUBSIDY_SOURCE = "hundred_subsidy"
GROUP_CARD_XPATH = '//li[contains(@class,"group-commodity-item")]'
SUBSIDY_CARD_XPATH = '//div[contains(@class,"normal-commodity-card")]'
SUBSIDY_NEXT_XPATH = (
    '//ul[contains(@class,"ant-pagination")]'
    '//li[contains(@class,"ant-pagination-next") '
    'and not(contains(@class,"ant-pagination-disabled"))]'
)
GROUP_HOT_XPATH = (
    '//div[contains(@class,"button-search")]'
    '//label[.//span[normalize-space()="热销"]]'
)
SUBSIDY_HOT_XPATH = (
    '//*[contains(@class,"subsidy-tab-bar__tab") and normalize-space()="热销榜"]'
)
LOGIN_SUCCESS_XPATH = (
    '//div[contains(@class,"yaoex-common-header")]'
    '[.//*[contains(@class,"yaoex-common-header__user-list")]'
    '//*[contains(@class,"ant-select-selection-selected-value") and normalize-space()]'
    ' and .//*[contains(@class,"login-out") and normalize-space()="退出"]]'
)
DEFAULT_PAGE_SIZE = 20
DEFAULT_SCROLL_ROUNDS = 80


if getattr(sys, "frozen", False):
    config_file_path = os.path.join(os.path.dirname(sys.executable), "config.json")
else:
    config_file_path = os.path.join(os.path.dirname(__file__), "config.json")


def read_config():
    try:
        with open(config_file_path, "r", encoding="utf-8") as file:
            return json.load(file)
    except Exception as error:
        print(f"读取配置文件失败: {error}")
        return {}


def clean_text(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def parse_price_text(value):
    text = clean_text(value)
    if not text:
        return None, "MISSING"
    if "签署协议后可见" in text:
        return -1, "AGREEMENT"
    normalized = text.replace("，", ",")
    normalized = re.sub(r"(?<=\d)\s+(?=[.,])", "", normalized)
    normalized = re.sub(r"(?<=[.,])\s+(?=\d)", "", normalized)
    match = re.search(r"(?:¥|￥)\s*(\d[\d,]*(?:\.\d+)?)", normalized)
    if not match:
        return None, "MISSING"
    return float(match.group(1).replace(",", "")), "TEXT"


def parse_date(value):
    text = clean_text(value)
    match = re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", text)
    if not match:
        return None
    return int(match.group(1)) * 10000 + int(match.group(2)) * 100 + int(match.group(3))


def parse_sensors(value) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def absolute_image_url(value):
    value = clean_text(value)
    if not value or value.startswith("data:"):
        return None
    absolute = urljoin("https://mall.yaoex.com", value)
    return absolute if urlparse(absolute).scheme in ("http", "https") else None


def derive_brand(title: str) -> str:
    first = clean_text(title).split(" ", 1)[0] if clean_text(title) else ""
    return "" if first.lower() in {"null", "none", "无"} else first


def chunked(items, size):
    for offset in range(0, len(items), size):
        yield [
            {**item, "pageRank": page_rank}
            for page_rank, item in enumerate(items[offset : offset + size], start=1)
        ]


def product_id_from_image(image_url):
    path = urlparse(image_url or "").path
    filename_id = PurePosixPath(path).stem.split("_", 1)[0]
    return filename_id if len(filename_id) >= 6 and filename_id.isdigit() else None


class YaoexGroupSubsidyCrawler:
    def __init__(self):
        self.browser = detection("yycuser")
        self.driver = Driver(self.browser)
        self.config = read_config()
        self.username = self.config.get("username")
        self.password = self.config.get("password")
        self.platform_code = self.config.get("platformCode", "YIYAOCHENG")
        self.platform_name = self.config.get("platformName", "一药城")
        self.api_base_url = self.config.get(
            "pricePulseApiBaseUrl", raw_quote_service.DEFAULT_API_BASE_URL
        )
        self.page_size = int(
            self.config.get("rawQuotePageSize", DEFAULT_PAGE_SIZE) or DEFAULT_PAGE_SIZE
        )
        self.scroll_rounds = int(
            self.config.get("rawQuoteScrollRounds", DEFAULT_SCROLL_ROUNDS)
            or DEFAULT_SCROLL_ROUNDS
        )

    def login(self):
        WebDriverWait(self.browser, 120).until(
            EC.visibility_of_element_located((By.XPATH, '//input[@id="username"]'))
        )
        self.driver.find_element('//input[@id="username"]').send_keys(
            self.username or ""
        )
        self.driver.find_element('//input[@id="password"]').send_keys(
            self.password or ""
        )
        time.sleep(2)
        captcha = self.driver.find_element('//*[@id="captcha-box"]')
        if captcha:
            ActionChains(self.browser).move_to_element(captcha).click().perform()
        time.sleep(2)
        self.driver.find_element('//input[@id="login-btn"]').click()
        self._wait_for_login_success()

    def _wait_for_login_success(self):
        WebDriverWait(self.browser, 120).until(
            EC.visibility_of_element_located((By.XPATH, LOGIN_SUCCESS_XPATH))
        )

    def start(self):
        self.collect_source(
            GROUP_BUYING_URL,
            GROUP_BUYING_SOURCE,
            GROUP_CARD_XPATH,
            GROUP_HOT_XPATH,
            self._extract_group_card,
        )
        self.collect_source(
            HUNDRED_SUBSIDY_URL,
            HUNDRED_SUBSIDY_SOURCE,
            SUBSIDY_CARD_XPATH,
            SUBSIDY_HOT_XPATH,
            self._extract_subsidy_card,
            paginated=True,
        )

    def collect_source(
        self, url, crawl_source, card_xpath, hot_xpath, extractor, paginated=False
    ):
        self.open_source(url, card_xpath)
        self.select_hot(hot_xpath, card_xpath)
        if paginated:
            return self.collect_paginated_pages(crawl_source, card_xpath, extractor)

        records = self.collect_cards(card_xpath, extractor)
        for page_no, page_records in enumerate(
            chunked(records, self.page_size), start=1
        ):
            self.report(crawl_source, page_no, page_records)
        print(f"{crawl_source} 采集完成，共 {len(records)} 条")

    def collect_paginated_pages(self, crawl_source, card_xpath, extractor):
        page_no = 1
        total_count = 0
        global_rank = 0
        while True:
            cards = self.browser.find_elements(By.XPATH, card_xpath)
            if not cards:
                break

            page_records = []
            for page_rank, card in enumerate(cards, start=1):
                global_rank += 1
                result = extractor(card, global_rank)
                result["pageRank"] = page_rank
                page_records.append(result)
            self.report(crawl_source, page_no, page_records)
            total_count += len(page_records)

            if not self.go_next_page(card_xpath):
                break
            page_no += 1

        print(f"{crawl_source} 采集完成，共 {total_count} 条，{page_no} 页")
        return total_count

    def open_source(self, url, card_xpath):
        self.browser.get(url)
        if not self.driver.wait_for_element(card_xpath, 10):
            self.login()
            self.browser.get(url)
        WebDriverWait(self.browser, 120).until(
            EC.visibility_of_element_located((By.XPATH, card_xpath))
        )

    def select_hot(self, hot_xpath, card_xpath):
        element = WebDriverWait(self.browser, 30).until(
            EC.presence_of_element_located((By.XPATH, hot_xpath))
        )
        was_active = any(
            token in (element.get_attribute("class") or "")
            for token in ("active", "checked")
        )
        previous_signature = self._page_signature(card_xpath)
        self.browser.execute_script("arguments[0].click();", element)
        WebDriverWait(self.browser, 30).until(
            lambda browser: any(
                token in (item.get_attribute("class") or "")
                for item in browser.find_elements(By.XPATH, hot_xpath)
                for token in ("active", "checked")
            )
        )
        WebDriverWait(self.browser, 30).until(
            EC.presence_of_element_located((By.XPATH, card_xpath))
        )
        if not was_active and previous_signature:
            WebDriverWait(self.browser, 30).until(
                lambda _browser: self._page_signature(card_xpath) != previous_signature
            )
        time.sleep(1)

    def go_next_page(self, card_xpath):
        previous_signature = self._page_signature(card_xpath)
        buttons = self.browser.find_elements(By.XPATH, SUBSIDY_NEXT_XPATH)
        if not buttons:
            return False

        next_button = buttons[0]
        self.browser.execute_script(
            "arguments[0].scrollIntoView({block:'center'});", next_button
        )
        self.browser.execute_script("arguments[0].click();", next_button)

        deadline = time.time() + 30
        while time.time() < deadline:
            time.sleep(1)
            signature = self._page_signature(card_xpath)
            if signature and signature != previous_signature:
                return True
        return False

    def _page_signature(self, card_xpath):
        cards = self.browser.find_elements(By.XPATH, card_xpath)
        return "||".join(self._card_key(card) for card in cards[:3])

    def collect_cards(self, card_xpath, extractor):
        records = []
        seen = set()
        stable_rounds = 0
        for _ in range(self.scroll_rounds):
            cards = self.browser.find_elements(By.XPATH, card_xpath)
            before = len(seen)
            for card in cards:
                key = self._card_key(card)
                if key in seen:
                    continue
                seen.add(key)
                records.append(extractor(card, len(records) + 1))
            stable_rounds = stable_rounds + 1 if len(seen) == before else 0
            if stable_rounds >= 3:
                break
            if cards:
                self.browser.execute_script(
                    "arguments[0].scrollIntoView({block:'center'});", cards[-1]
                )
            self.browser.execute_script(
                "window.scrollTo(0, document.body.scrollHeight);"
            )
            time.sleep(1)
        return records

    @staticmethod
    def _card_key(card):
        sensors = card.get_attribute("data-sensors")
        if sensors:
            return sensors
        image = next(
            (
                image.get_attribute("data-src") or image.get_attribute("src")
                for image in card.find_elements(By.XPATH, ".//img")
            ),
            "",
        )
        return f"{clean_text(card.text)[:240]}|{image}"

    def _extract_group_card(self, card, rank):
        title = self._text(card, './/*[contains(@class,"group-commodity__title")]')
        spec = self._text(
            card, './/*[contains(@class,"expiration-date_spec_unit")]//span[@title]'
        )
        price_text = self._text(card, './/*[contains(@class,"group-commodity__price")]')
        price, price_source = parse_price_text(price_text)
        return self._result(
            card,
            rank,
            title=title,
            brand=derive_brand(title),
            spec=spec,
            price=price,
            price_text=price_text,
            price_source=price_source,
            manufacturer=self._attr_or_text(
                card, './/*[contains(@class,"group-commodity__factory")]', "title"
            ),
            supplier=self._attr_or_text(
                card,
                './/*[contains(@class,"group-commodity__supplier")]//span',
                "title",
            ),
            sales_text=self._text(
                card, './/*[contains(@class,"group-commodity__progress")]'
            ),
            stock_text=self._text(
                card, './/*[contains(@class,"group-commodity__stock")]'
            ),
            validity_end_date=parse_date(
                self._text(
                    card, './/*[contains(@class,"expiration-date_spec_unit")]//span[1]'
                )
            ),
        )

    def _extract_subsidy_card(self, card, rank):
        data = parse_sensors(card.get_attribute("data-sensors"))
        title = clean_text(data.get("title")) or self._text(
            card, './/*[contains(@class,"pages-commodity-card__title")]'
        )
        price = data.get("price")
        price_text = (
            str(price)
            if price is not None
            else self._text(
                card, './/*[contains(@class,"pages-commodity-card__price")]'
            )
        )
        if price is None:
            price, price_source = parse_price_text(price_text)
        else:
            try:
                price = float(price)
                price_source = "TEXT"
            except (TypeError, ValueError):
                price, price_source = parse_price_text(price_text)
        return self._result(
            card,
            rank,
            platform_goods_id=data.get("spuCode") or data.get("id"),
            title=title,
            brand=clean_text(data.get("brand")) or derive_brand(title),
            spec=clean_text(data.get("spec"))
            or self._text(card, './/*[contains(@class,"pages-commodity-card__spec")]'),
            price=price,
            price_text=price_text,
            price_source=price_source,
            image_url=absolute_image_url(data.get("image")) or self._image_url(card),
            manufacturer=clean_text(data.get("factoryName"))
            or self._text(
                card, './/*[contains(@class,"pages-commodity-card__factory")]'
            ),
            supplier=clean_text(data.get("storeName"))
            or self._text(card, './/*[contains(@class,"supplier-store-name")]'),
            stock_text=str(data.get("inventory"))
            if data.get("inventory") is not None
            else self._text(card, './/*[contains(@class,"hover__stock")]'),
            validity_end_date=parse_date(data.get("expirationDate")),
        )

    def _result(self, card, rank, **values):
        image_url = values.pop("image_url", None) or self._image_url(card)
        title = values.pop("title", "")
        price = values.pop("price", None)
        price_source = values.pop("price_source", "MISSING")
        if price is None and image_url and price_source == "MISSING":
            price_source = "IMAGE"
        return {
            "pageRank": rank,
            "platformRank": rank,
            "platformGoodsId": values.pop("platform_goods_id", None)
            or product_id_from_image(image_url),
            "platformGoodsName": title,
            "supplier": values.pop("supplier", ""),
            "manufacturer": values.pop("manufacturer", ""),
            "brand": values.pop("brand", ""),
            "spec": values.pop("spec", ""),
            "price": price,
            "priceText": values.pop("price_text", ""),
            "priceSource": price_source,
            "imageUrl": image_url,
            "salesText": values.pop("sales_text", ""),
            "stockText": values.pop("stock_text", ""),
            "validityEndDate": values.pop("validity_end_date", None),
            "needsOcr": price_source in {"AGREEMENT", "IMAGE"},
            "rawData": {
                "cardText": clean_text(card.text),
                "currentUrl": self.browser.current_url,
            },
            "capturedAt": datetime.now().isoformat(timespec="seconds"),
        }

    @staticmethod
    def _text(card, xpath):
        for element in card.find_elements(By.XPATH, xpath):
            text = clean_text(element.text)
            if text:
                return text
        return ""

    def _attr_or_text(self, card, xpath, attr):
        for element in card.find_elements(By.XPATH, xpath):
            value = clean_text(element.get_attribute(attr))
            if value:
                return value
            value = clean_text(element.text)
            if value:
                return value
        return ""

    @staticmethod
    def _image_url(card):
        for image in card.find_elements(By.XPATH, ".//img"):
            for attr in ("data-src", "data-original", "src"):
                value = absolute_image_url(image.get_attribute(attr))
                if value:
                    return value
        return None

    def report(self, crawl_source, page_no, results):
        if not results:
            return
        payload = {
            "platformCode": self.platform_code,
            "platformName": self.platform_name,
            "crawlSource": crawl_source,
            "pageNo": page_no,
            "sourceUrl": self.browser.current_url,
            "results": results,
        }
        response = raw_quote_service.report_raw_quote_results(
            payload, api_base_url=self.api_base_url
        )
        print(
            f"{crawl_source} 第 {page_no} 页上报完成: "
            f"insertedCount={response.get('insertedCount')}, duplicate={response.get('duplicate')}"
        )


if __name__ == "__main__":
    crawler = YaoexGroupSubsidyCrawler()
    try:
        crawler.start()
    finally:
        crawler.browser.quit()

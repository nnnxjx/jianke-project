import json
import os
import re
import sys
import time
from datetime import datetime
from urllib.parse import parse_qs, urljoin, urlparse

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)

from common.service import raw_quote_service
from common.utils.driver import Driver, detection


ENTRY_URL = (
    "https://www.ybm100.com/search/skuInfoByCategory.htm?all=all&_v=1785204550015"
    "#/search/index"
)
LIST_ITEM_XPATH = '//li[contains(@class,"templist-item")]'
NO_GOODS_XPATH = '//*[contains(@class,"noGoods") or contains(@class,"no_goods")]'
BOTTOM_XPATH = '//*[contains(@class,"douDiText") or contains(text(),"到底") or contains(text(),"没有更多")]'
AGREEMENT_PRICE_TEXT = "签署协议后可见"

if getattr(sys, "frozen", False):
    base_path = sys._MEIPASS
    config_file_path = os.path.join(os.path.dirname(sys.executable), "config.json")
else:
    base_path = os.path.dirname(__file__)
    config_file_path = os.path.join(base_path, "config.json")

print(config_file_path)


def read_config():
    try:
        with open(config_file_path, "r", encoding="utf-8") as file:
            config = json.load(file)
            print("读取配置文件:", config)
            return config
    except Exception as e:
        print(f"读取配置文件失败: {e}")
        return {}


def _clean_text(value):
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def parse_price_text(price_text):
    text = _clean_text(price_text)
    if not text:
        return None, "MISSING"
    if AGREEMENT_PRICE_TEXT in text:
        return -1, "AGREEMENT"
    match = re.search(r"(?:¥|￥)?\s*(\d+(?:\.\d+)?)", text.replace(",", ""))
    if not match:
        return None, "MISSING"
    return float(match.group(1)), "TEXT"


def _absolute_url(url):
    if not url:
        return None
    return urljoin("https://www.ybm100.com", url)


def _first_attr(element, xpath, attr):
    for item in element.find_elements(By.XPATH, xpath):
        value = item.get_attribute(attr)
        if value:
            return _absolute_url(value) if attr in ("src", "data-src", "href") else value
    return None


def _first_text(element, xpaths):
    for xpath in xpaths:
        for item in element.find_elements(By.XPATH, xpath):
            text = _clean_text(item.text)
            if text:
                return text
    return ""


def _label_value_from_card(card, labels):
    card_text = _clean_text(card.text)
    for label in labels:
        pattern = rf"{re.escape(label)}\s*[:：]?\s*([^\s]+)"
        match = re.search(pattern, card_text)
        if match:
            return match.group(1).strip()
    return ""


def _extract_product_id(url):
    if not url:
        return None
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    if parsed.fragment:
        fragment_query = urlparse(parsed.fragment).query
        query.update(parse_qs(fragment_query))
    for key in ("skuId", "skuInfoId", "goodsId", "id", "itemId"):
        if query.get(key):
            return query[key][0]
    match = re.search(r"(?:skuId|skuInfoId|goodsId|itemId|id)[=/&?]+(\d+)", url, re.I)
    if match:
        return match.group(1)
    match = re.search(r"(?:sku|goods|product)[^0-9]{0,8}(\d+)", url, re.I)
    return match.group(1) if match else None


def resolve_price_ocr_candidate(price, price_source, price_image_url, image_url):
    if price is not None:
        return price_image_url, price_source, False
    price_image_url = price_image_url or image_url
    if price_image_url:
        price_source = "IMAGE"
    return price_image_url, price_source, bool(price_image_url)


class YBM_Crawler:
    def __init__(self):
        self.browser = detection("ybmuser")
        self.driver = Driver(self.browser)
        self.config = read_config()
        self.password = self.config.get("password")
        self.username = self.config.get("username")
        self.shardIndex = int(self.config.get("shardIndex", 0) or 0)
        self.shardTotal = int(self.config.get("shardTotal", 1) or 1)
        self.enable_shard = bool(self.config.get("enableShard", False))
        self.platform_name = self.config.get("platformName", "小药药")
        self.platform_code = self.config.get("platformCode", "XIAOYAOYAO")
        default_worker = f"RPA_{self.platform_code}_{self.shardIndex + 1:02d}"
        self.worker_code = self.config.get("workerCode", default_worker)
        self.api_base_url = self.config.get(
            "pricePulseApiBaseUrl", raw_quote_service.DEFAULT_API_BASE_URL
        )
        self.entry_url = self.config.get("entryUrl", ENTRY_URL)
        self.max_pages = int(self.config.get("maxPages", 0) or 0)
        self.report_batch_size = int(self.config.get("reportBatchSize", 50) or 50)
        self.crawl_batch_no = self.config.get("crawlBatchNo") or datetime.now().strftime(
            f"{self.platform_code}_SALES_%Y%m%d%H%M%S"
        )

    def login(self):
        self.browser.get("https://www.ybm100.com/login/login.htm")
        WebDriverWait(self.browser, 120).until(
            EC.visibility_of_element_located((By.XPATH, '//input[@placeholder="请输入账号"]'))
        )
        self.driver.find_element('//input[@placeholder="请输入账号"]').send_keys(self.username)
        self.driver.find_element('//input[@placeholder="请输入密码"]').send_keys(self.password)
        self.browser.execute_script(
            "document.evaluate('//input[@type=\"checkbox\"]',document).iterateNext().click()"
        )
        self.driver.find_element('//div[@class="el-form-item__content"]/button').click()
        WebDriverWait(self.browser, 120).until(
            EC.visibility_of_element_located((By.XPATH, '//div[@class="cms-page-container"]'))
        )

    def start(self):
        self.open_entry_page()
        self.guide()
        self.sort_by_sales_desc()
        self.collect_sales_pages()

    def open_entry_page(self):
        self.browser.get(self.entry_url)
        if not self.driver.wait_for_element('//input[@id="search"]', 10):
            self.login()
            time.sleep(2)
            self.browser.get(self.entry_url)
        WebDriverWait(self.browser, 120).until(
            EC.any_of(
                EC.visibility_of_element_located((By.XPATH, LIST_ITEM_XPATH)),
                EC.visibility_of_element_located((By.XPATH, '//input[@id="search"]')),
                EC.visibility_of_element_located((By.XPATH, NO_GOODS_XPATH)),
            )
        )

    def guide(self):
        time.sleep(1)
        try:
            if self.driver.doesWebElementExist(
                '//div[@id="pushModal" and contains(@style,"display: block;")]'
            ):
                self.driver.find_element('//div[@id="pushModal"]//div[@class="modal-content"]/img').click()
            if self.driver.doesWebElementExist('//div[@class="l-control" and not(@style="display: none;")]'):
                self.driver.find_element('//div[@class="iKnow"]').click()
        except Exception:
            return

    def sort_by_sales_desc(self):
        selectors = [
            '//div[contains(@class,"tableTop-left")]//button[contains(.,"销量")]',
            '//button[contains(.,"销量")]',
            '//*[contains(@class,"sort") and contains(.,"销量")]',
            '//*[contains(text(),"销量") and (self::button or self::a or self::span or self::div)]',
        ]
        for xpath in selectors:
            element = self.driver.wait_for_clickable(xpath, 5)
            if element:
                self.browser.execute_script("arguments[0].click();", element)
                time.sleep(2)
                if self._looks_sales_sort_ascending(element):
                    try:
                        self.browser.execute_script("arguments[0].click();", element)
                        time.sleep(2)
                    except Exception:
                        pass
                self._wait_list_ready()
                return True
        print("未找到销量排序按钮，继续采集当前列表顺序")
        return False

    def _looks_sales_sort_ascending(self, element):
        try:
            state = " ".join(
                _clean_text(element.get_attribute(attr))
                for attr in ("class", "aria-sort", "title", "data-sort", "data-order")
            ).lower()
        except Exception:
            return False
        if any(token in state for token in ("desc", "descending", "降序", "从高到低")):
            return False
        return any(token in state for token in ("asc", "ascending", "升序", "从低到高"))

    def collect_sales_pages(self):
        page_no = 1
        pending = []
        total_seen = 0
        global_rank = 0
        seen_keys = set()
        while True:
            self.guide()
            self._wait_list_ready()
            cards = self.browser.find_elements(By.XPATH, LIST_ITEM_XPATH)
            if not cards:
                print(f"第 {page_no} 页无列表商品，采集结束")
                break

            page_results = []
            for page_rank, card in enumerate(cards, start=1):
                global_rank += 1
                if not self._in_current_shard(global_rank):
                    continue
                item = self.extract_list_item(card, page_no, page_rank, global_rank)
                key = item.get("platformGoodsId") or item.get("rawData", {}).get("cardText")
                if key and key in seen_keys:
                    continue
                if key:
                    seen_keys.add(key)
                page_results.append(item)

            pending.extend(page_results)
            total_seen += len(page_results)
            print(f"第 {page_no} 页采集 {len(page_results)} 条，待提交 {len(pending)} 条")
            if len(pending) >= self.report_batch_size:
                self.report(pending)
                pending = []

            if self.max_pages and page_no >= self.max_pages:
                break
            if not self.go_next_page(page_no):
                break
            page_no += 1

        if pending:
            self.report(pending)
        print(f"采集完成，当前分片共提交 {total_seen} 条")

    def _wait_list_ready(self):
        try:
            WebDriverWait(self.browser, 120).until(
                EC.any_of(
                    EC.visibility_of_element_located((By.XPATH, LIST_ITEM_XPATH)),
                    EC.visibility_of_element_located((By.XPATH, NO_GOODS_XPATH)),
                    EC.visibility_of_element_located((By.XPATH, BOTTOM_XPATH)),
                )
            )
        except TimeoutException:
            print("等待列表加载超时")
        time.sleep(1)

    def _in_current_shard(self, global_rank):
        if not self.enable_shard or self.shardTotal <= 1:
            return True
        return (global_rank - 1) % self.shardTotal == self.shardIndex

    def extract_list_item(self, card, page_no, page_rank, global_rank):
        self.browser.execute_script(
            "arguments[0].scrollIntoView({block: 'center', inline: 'center'});", card
        )
        title = _first_text(
            card,
            [
                './/div[contains(@class,"commonName")]',
                './/*[contains(@class,"name") or contains(@class,"title")]'
            ],
        )
        card_text = _clean_text(card.text)
        image_url = self._extract_image_url(card)
        detail_url = _first_attr(card, './/a[@href]', "href")
        price_text = self._extract_price_text(card)
        price, price_source = parse_price_text(price_text)
        price_image_url, price_source, needs_ocr = resolve_price_ocr_candidate(
            price, price_source, self._extract_price_image_url(card), image_url
        )

        return {
            "pageNo": page_no,
            "pageRank": page_rank,
            "platformRank": global_rank,
            "platformGoodsId": _extract_product_id(detail_url),
            "platformGoodsName": title or card_text[:255],
            "supplier": self._extract_supplier(card),
            "manufacturer": self._extract_manufacturer(card),
            "brand": self._extract_brand(card),
            "spec": self._extract_spec(card),
            "price": price,
            "priceText": price_text,
            "priceSource": price_source,
            "priceImageUrl": price_image_url,
            "imageUrl": image_url,
            "salesText": self._extract_sales_text(card),
            "stockText": self._extract_stock_text(card),
            "validityEndDate": self._extract_validity_end_date(card),
            "needsOcr": needs_ocr,
            "rawData": {
                "cardText": card_text,
                "detailUrl": detail_url,
                "currentUrl": self.browser.current_url,
            },
            "capturedAt": datetime.now().isoformat(timespec="seconds"),
        }

    def _extract_image_url(self, card):
        return (
            _first_attr(card, './/div[contains(@class,"images")]//img', "src")
            or _first_attr(card, './/div[contains(@class,"images")]//img', "data-src")
            or _first_attr(card, './/img[contains(@src,"product")]', "src")
            or _first_attr(card, ".//img", "src")
            or _first_attr(card, ".//img", "data-src")
        )

    def _extract_price_text(self, card):
        text = _first_text(
            card,
            [
                './/*[contains(@class,"price")]',
                './/*[contains(@class,"Price")]',
                './/*[contains(text(),"￥") or contains(text(),"¥")]',
                f'.//*[contains(text(),"{AGREEMENT_PRICE_TEXT}")]',
            ],
        )
        if text:
            return text
        card_text = _clean_text(card.text)
        if AGREEMENT_PRICE_TEXT in card_text:
            return AGREEMENT_PRICE_TEXT
        match = re.search(r"(?:¥|￥)\s*\d+(?:\.\d+)?", card_text)
        return match.group(0) if match else ""

    def _extract_price_image_url(self, card):
        for img in card.find_elements(By.XPATH, ".//img"):
            src = img.get_attribute("src") or img.get_attribute("data-src")
            if not src:
                continue
            alt = _clean_text(img.get_attribute("alt"))
            class_name = _clean_text(img.get_attribute("class"))
            src_lower = src.lower()
            if "price" in src_lower or "price" in class_name.lower() or "价格" in alt:
                return _absolute_url(src)
        return None

    def _extract_supplier(self, card):
        return _first_text(
            card,
            [
                './/*[contains(@class,"supplier")]',
                './/*[contains(@class,"company")]',
                './/*[contains(text(),"供应商")]',
                './/*[contains(text(),"自营")]',
            ],
        ) or _label_value_from_card(card, ["供应商", "店铺"])

    def _extract_manufacturer(self, card):
        return _first_text(
            card,
            [
                './/*[contains(@class,"factory")]',
                './/*[contains(@class,"manufacturer")]',
                './/*[contains(text(),"厂家") or contains(text(),"生产企业") or contains(text(),"生产厂家")]',
            ],
        ) or _label_value_from_card(card, ["生产厂家", "厂家", "生产企业"])

    def _extract_brand(self, card):
        return _first_text(
            card,
            [
                './/*[contains(@class,"brand")]',
                './/*[contains(text(),"品牌")]',
            ],
        ) or _label_value_from_card(card, ["品牌"])

    def _extract_spec(self, card):
        return _first_text(
            card,
            [
                './/*[contains(@class,"spec")]',
                './/*[contains(text(),"规格")]',
            ],
        ) or _label_value_from_card(card, ["规格"])

    def _extract_sales_text(self, card):
        return _first_text(
            card,
            [
                './/*[contains(@class,"sale") or contains(@class,"sales")]',
                './/*[contains(text(),"销量") or contains(text(),"已售")]',
            ],
        ) or _label_value_from_card(card, ["销量", "已售"])

    def _extract_stock_text(self, card):
        return _first_text(
            card,
            [
                './/*[contains(@class,"stock")]',
                './/*[contains(text(),"库存")]',
            ],
        ) or _label_value_from_card(card, ["库存"])

    def _extract_validity_end_date(self, card):
        text = _first_text(
            card,
            [
                './/*[contains(text(),"效期") or contains(text(),"有效期")]',
            ],
        ) or _label_value_from_card(card, ["有效期", "效期"])
        match = re.search(r"(20\d{2})[-/.年]?(\d{1,2})[-/.月]?(\d{1,2})?", text)
        if not match:
            return None
        year = int(match.group(1))
        month = int(match.group(2))
        day = int(match.group(3) or 1)
        return year * 10000 + month * 100 + day

    def go_next_page(self, page_no):
        current_signature = self._current_page_signature()
        selectors = [
            '//button[contains(@class,"btn-next") and not(contains(@class,"disabled"))]',
            '//li[contains(@class,"next") and not(contains(@class,"disabled"))]',
            '//a[contains(.,"下一页") and not(contains(@class,"disabled"))]',
            '//button[contains(.,"下一页") and not(@disabled)]',
        ]
        next_button = None
        for xpath in selectors:
            next_button = self.driver.wait_for_clickable(xpath, 3)
            if next_button:
                class_name = next_button.get_attribute("class") or ""
                disabled = next_button.get_attribute("disabled")
                if "disabled" not in class_name and disabled is None:
                    break
        if not next_button:
            return False
        try:
            self.browser.execute_script("arguments[0].click();", next_button)
            return self._wait_page_changed(current_signature)
        except Exception as error:
            print(f"点击下一页失败，当前页 {page_no}: {error}")
            return False

    def _current_page_signature(self):
        cards = self.browser.find_elements(By.XPATH, LIST_ITEM_XPATH)
        return "||".join(_clean_text(card.text)[:120] for card in cards[:3])

    def _wait_page_changed(self, previous_signature):
        deadline = time.time() + 30
        while time.time() < deadline:
            time.sleep(1)
            self.guide()
            signature = self._current_page_signature()
            if signature and signature != previous_signature:
                return True
        return False

    def report(self, results):
        if not results:
            return
        payload = {
            "platformCode": self.platform_code,
            "platformName": self.platform_name,
            "workerCode": self.worker_code,
            "crawlBatchNo": self.crawl_batch_no,
            "sourceUrl": self.entry_url,
            "results": results,
        }
        response = raw_quote_service.report_raw_quote_results(
            payload, api_base_url=self.api_base_url
        )
        print(f"提交原始报价 {len(results)} 条: {response}")


if __name__ == "__main__":
    ybm = YBM_Crawler()
    try:
        ybm.start()
    except Exception as e:
        time.sleep(60)
        print(f"发生错误: {e}")
    finally:
        ybm.browser.quit()

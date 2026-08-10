import json

import pytest
import requests

from src.common.service import raw_quote_service
from src.ybm_crawler import list_page_crawler as crawler_module
from src.ybm_crawler.list_page_crawler import (
    YBMListCrawler,
    _extract_product_id,
    parse_price_text,
    resolve_price_ocr_candidate,
)


@pytest.mark.parametrize(
    "text,expected_price,expected_source",
    [
        ("签署协议后可见", -1, "AGREEMENT"),
        ("￥12.50", 12.5, "TEXT"),
        ("¥1,234.00/盒", 1234.0, "TEXT"),
        ("", None, "MISSING"),
        ("价格图片展示", None, "MISSING"),
    ],
)
def test_parse_price_text_handles_agreement_and_visible_prices(
    text, expected_price, expected_source
):
    assert parse_price_text(text) == (expected_price, expected_source)


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://www.ybm100.com/detail.htm?skuId=10001", "10001"),
        ("https://www.ybm100.com/detail.htm?skuInfoId=20002", "20002"),
        ("https://www.ybm100.com/#/detail?skuInfoId=22002", "22002"),
        ("https://www.ybm100.com/product/sku-30003.htm", "30003"),
        (None, None),
    ],
)
def test_extract_product_id_from_common_ybm_urls(url, expected):
    assert _extract_product_id(url) == expected


def test_login_selects_username_and_password_before_typing(monkeypatch):
    calls = []

    class FakeWait:
        def __init__(self, *_args):
            pass

        def until(self, _condition):
            return True

    class FakeElement:
        def __init__(self, name):
            self.name = name

        def send_keys(self, *values):
            calls.append((self.name, "send_keys", values))

        def click(self):
            calls.append((self.name, "click"))

    class FakeDriver:
        def find_element(self, xpath):
            if "请输入账号" in xpath:
                return FakeElement("username")
            if "请输入密码" in xpath:
                return FakeElement("password")
            return FakeElement("login_button")

    class FakeBrowser:
        def get(self, url):
            calls.append(("browser", "get", url))

        def execute_script(self, script):
            calls.append(("browser", "execute_script", script))

    def fake_uniform(start, end):
        calls.append(("random", "uniform", start, end))
        return 1.7

    def fake_sleep(seconds):
        calls.append(("sleep", seconds))

    monkeypatch.setattr(crawler_module, "WebDriverWait", FakeWait)
    monkeypatch.setattr(crawler_module.random, "uniform", fake_uniform)
    monkeypatch.setattr(crawler_module.time, "sleep", fake_sleep)

    crawler = YBMListCrawler.__new__(YBMListCrawler)
    crawler.browser = FakeBrowser()
    crawler.driver = FakeDriver()
    crawler.username = "demo_user"
    crawler.password = "demo_password"

    crawler.login()

    def assert_pause_before(target):
        target_index = calls.index(target)
        assert calls[target_index - 2] == ("random", "uniform", 1, 3)
        assert calls[target_index - 1] == ("sleep", 1.7)
        return target_index

    assert_pause_before(
        ("browser", "get", "https://www.ybm100.com/login/login.htm")
    )

    username_click_index = calls.index(("username", "click"))
    assert_pause_before(("username", "click"))
    username_select_index = username_click_index + 3
    assert calls[username_select_index] == (
        "username",
        "send_keys",
        (crawler_module.Keys.CONTROL, "a"),
    )
    assert calls[username_select_index - 2] == ("random", "uniform", 1, 3)
    assert calls[username_select_index - 1] == ("sleep", 1.7)
    assert calls[username_select_index + 3] == (
        "username",
        "send_keys",
        ("demo_user",),
    )
    assert calls[username_select_index + 1] == ("random", "uniform", 1, 3)
    assert calls[username_select_index + 2] == ("sleep", 1.7)

    password_click_index = calls.index(("password", "click"))
    assert_pause_before(("password", "click"))
    password_select_index = password_click_index + 3
    assert calls[password_select_index] == (
        "password",
        "send_keys",
        (crawler_module.Keys.CONTROL, "a"),
    )
    assert calls[password_select_index - 2] == ("random", "uniform", 1, 3)
    assert calls[password_select_index - 1] == ("sleep", 1.7)
    assert calls[password_select_index + 3] == (
        "password",
        "send_keys",
        ("demo_password",),
    )
    assert calls[password_select_index + 1] == ("random", "uniform", 1, 3)
    assert calls[password_select_index + 2] == ("sleep", 1.7)

    checkbox_index = next(
        index
        for index, call in enumerate(calls)
        if call[0:2] == ("browser", "execute_script")
    )
    assert calls[checkbox_index - 2] == ("random", "uniform", 1, 3)
    assert calls[checkbox_index - 1] == ("sleep", 1.7)
    assert_pause_before(("login_button", "click"))


def test_resolve_price_ocr_candidate_uses_product_image_when_text_price_missing():
    assert resolve_price_ocr_candidate(
        None,
        "MISSING",
        None,
        "https://upload.ybm100.com/ybm/product/min/1.jpeg",
    ) == (
        "https://upload.ybm100.com/ybm/product/min/1.jpeg",
        "IMAGE",
        True,
    )


def test_resolve_price_ocr_candidate_does_not_mark_visible_price_for_ocr():
    assert resolve_price_ocr_candidate(
        12.5,
        "TEXT",
        "https://upload.ybm100.com/ybm/product/min/1.jpeg",
        None,
    ) == (
        "https://upload.ybm100.com/ybm/product/min/1.jpeg",
        "TEXT",
        False,
    )


def test_resolve_price_ocr_candidate_marks_agreement_price_for_ocr():
    image_url = "https://upload.ybm100.com/ybm/product/min/agreement.jpeg"

    assert resolve_price_ocr_candidate(-1, "AGREEMENT", None, image_url) == (
        image_url,
        "AGREEMENT",
        True,
    )


def test_extract_supplier_prefers_shop_name_over_warehouse_label():
    class Element:
        def __init__(self, text):
            self.text = text

    class Card:
        text = "自营|长沙仓 长沙小药药自营旗舰店"

        def find_elements(self, _by, xpath):
            if "shopName" in xpath:
                return [Element("长沙小药药自营旗舰店")]
            if 'contains(text(),"自营")' in xpath:
                return [Element("自营|长沙仓")]
            return []

    crawler = YBMListCrawler.__new__(YBMListCrawler)

    assert crawler._extract_supplier(Card()) == "长沙小药药自营旗舰店"


def test_extract_image_url_prefers_real_lazy_url_over_data_placeholder():
    class Image:
        def get_attribute(self, name):
            return {
                "src": "data:image/png;base64,placeholder",
                "data-src": "//upload.ybm100.com/ybm/product/min/product.jpeg",
                "data-original": None,
            }.get(name)

    class Card:
        def __init__(self):
            self.xpaths = []

        def find_elements(self, _by, xpath):
            self.xpaths.append(xpath)
            return [Image()]

    card = Card()
    crawler = YBMListCrawler.__new__(YBMListCrawler)
    crawler.browser = object()

    assert crawler._extract_image_url(card) == (
        "https://upload.ybm100.com/ybm/product/min/product.jpeg"
    )
    assert any('contains(@class,"pic")' in xpath for xpath in card.xpaths)


def test_extract_image_url_waits_until_pic_src_is_real(monkeypatch):
    class Image:
        def __init__(self):
            self.src_reads = 0

        def get_attribute(self, name):
            if name in ("data-src", "data-original"):
                return None
            if name == "src":
                self.src_reads += 1
                if self.src_reads == 1:
                    return "data:image/png;base64,placeholder"
                return "//upload.ybm100.com/ybm/product/min/loaded.jpeg"
            return None

    class Card:
        def __init__(self):
            self.image = Image()

        def find_elements(self, _by, _xpath):
            return [self.image]

    class FakeWait:
        def __init__(self, _browser, timeout, poll_frequency):
            assert timeout == 5
            assert poll_frequency == 0.2

        def until(self, condition):
            for _ in range(3):
                value = condition(None)
                if value:
                    return value
            raise AssertionError("product image URL did not become ready")

    monkeypatch.setattr(crawler_module, "WebDriverWait", FakeWait)
    crawler = YBMListCrawler.__new__(YBMListCrawler)
    crawler.browser = object()

    assert crawler._extract_image_url(Card()) == (
        "https://upload.ybm100.com/ybm/product/min/loaded.jpeg"
    )


def test_rank_sharding_is_disabled_by_default_for_list_crawl():
    crawler = YBMListCrawler.__new__(YBMListCrawler)
    crawler.enable_shard = False
    crawler.shardTotal = 2
    crawler.shardIndex = 0

    assert crawler._in_current_shard(1)
    assert crawler._in_current_shard(2)


def test_rank_sharding_can_be_enabled_explicitly():
    crawler = YBMListCrawler.__new__(YBMListCrawler)
    crawler.enable_shard = True
    crawler.shardTotal = 2
    crawler.shardIndex = 0

    assert crawler._in_current_shard(1)
    assert not crawler._in_current_shard(2)


def test_list_crawler_reports_one_page_without_worker_or_client_batch(monkeypatch):
    crawler = YBMListCrawler.__new__(YBMListCrawler)
    crawler.platform_code = "XIAOYAOYAO"
    crawler.platform_name = "小药药"
    crawler.api_base_url = "http://price-pulse.dev.jianke.com/api/rpa"
    crawler._pause_before_action = lambda action: pytest.fail(
        f"report should not pause before action: {action}"
    )
    crawler.browser = type(
        "Browser",
        (),
        {"current_url": "https://www.ybm100.com/search/skuInfoByCategory.htm?page=2"},
    )()
    captured = []

    def fake_report(payload, api_base_url):
        captured.append((payload, api_base_url))
        return {
            "success": True,
            "crawlBatchNo": "20260730",
            "pageNo": 2,
            "insertedCount": 1,
            "duplicate": False,
        }

    monkeypatch.setattr(
        crawler_module.raw_quote_service,
        "report_raw_quote_results",
        fake_report,
    )

    crawler.report(
        2,
        [
            {
                "pageRank": 1,
                "platformRank": 21,
                "platformGoodsName": "阿莫西林胶囊",
            }
        ],
    )

    payload, api_base_url = captured[0]
    assert api_base_url == "http://price-pulse.dev.jianke.com/api/rpa"
    assert payload["platformCode"] == "XIAOYAOYAO"
    assert payload["platformName"] == "小药药"
    assert payload["crawlSource"] == "sales_rank"
    assert payload["pageNo"] == 2
    assert payload["sourceUrl"].endswith("page=2")
    assert "workerCode" not in payload
    assert "crawlBatchNo" not in payload


def test_report_raw_quote_results_posts_json_payload(monkeypatch):
    calls = []

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "success": True,
                "crawlBatchNo": "20260730",
                "pageNo": 1,
                "insertedCount": 1,
                "duplicate": False,
            }

    def fake_post(url, headers, data, timeout):
        calls.append((url, headers, json.loads(data), timeout))
        return FakeResponse()

    monkeypatch.setattr(raw_quote_service.requests, "post", fake_post)

    result = raw_quote_service.report_raw_quote_results(
        {
            "platformCode": "XIAOYAOYAO",
            "platformName": "小药药",
            "pageNo": 1,
            "sourceUrl": "https://www.ybm100.com/search/skuInfoByCategory.htm?all=all#/search/index",
            "results": [
                {
                    "pageRank": 1,
                    "platformRank": 1,
                    "price": -1,
                    "priceText": "签署协议后可见",
                    "priceSource": "AGREEMENT",
                }
            ],
        },
        api_base_url="http://price-pulse.dev.jianke.com/api/rpa/",
        timeout=5,
        retries=1,
    )

    assert result == {
        "success": True,
        "crawlBatchNo": "20260730",
        "pageNo": 1,
        "insertedCount": 1,
        "duplicate": False,
    }
    assert calls == [
        (
            "http://price-pulse.dev.jianke.com/api/rpa/raw-quote-results",
            {"Content-Type": "application/json"},
            {
                "platformCode": "XIAOYAOYAO",
                "platformName": "小药药",
                "pageNo": 1,
                "sourceUrl": "https://www.ybm100.com/search/skuInfoByCategory.htm?all=all#/search/index",
                "results": [
                    {
                        "pageRank": 1,
                        "platformRank": 1,
                        "price": -1,
                        "priceText": "签署协议后可见",
                        "priceSource": "AGREEMENT",
                    }
                ],
            },
            5,
        )
    ]


def test_report_raw_quote_results_logs_request_and_response_on_http_error(
    monkeypatch, capsys
):
    payload = {
        "platformCode": "XIAOYAOYAO",
        "crawlSource": "sales_rank",
        "pageNo": 1,
        "results": [{"pageRank": 1, "platformRank": 1}],
    }

    class FakeResponse:
        status_code = 500
        text = '{"detail":"database insert failed"}'

        def raise_for_status(self):
            raise requests.HTTPError(
                "500 Server Error: Internal Server Error",
                response=self,
            )

    monkeypatch.setattr(
        raw_quote_service.requests,
        "post",
        lambda *_args, **_kwargs: FakeResponse(),
    )

    with pytest.raises(RuntimeError, match="database insert failed"):
        raw_quote_service.report_raw_quote_results(payload, retries=1)

    output = capsys.readouterr().out
    assert "[raw_quote_results]" in output
    assert "status=500" in output
    assert 'responseBody={"detail":"database insert failed"}' in output
    assert f"requestPayload={json.dumps(payload, ensure_ascii=False)}" in output


def test_list_item_payload_does_not_include_page_no():
    crawler = YBMListCrawler.__new__(YBMListCrawler)
    crawler.browser = type(
        "Browser",
        (),
        {
            "current_url": "https://example.com/list",
            "execute_script": lambda *_args: None,
        },
    )()
    crawler._extract_image_url = lambda _card: "https://example.com/product.jpg"
    crawler._extract_price_text = lambda _card: "￥12.50"
    crawler._extract_price_image_url = lambda _card: None
    crawler._extract_supplier = lambda _card: "平台供应商"
    crawler._extract_manufacturer = lambda _card: "生产厂家"
    crawler._extract_brand = lambda _card: "品牌"
    crawler._extract_spec = lambda _card: "0.25g*24粒"
    crawler._extract_sales_text = lambda _card: "销量 100"
    crawler._extract_stock_text = lambda _card: "库存充足"
    crawler._extract_validity_end_date = lambda _card: 20261231
    crawler._pause_before_action = lambda action: pytest.fail(
        f"scrolling should not pause before action: {action}"
    )

    class Card:
        text = "阿莫西林胶囊"

        def find_elements(self, _by, _xpath):
            return []

    payload = crawler.extract_list_item(Card(), page_no=1, page_rank=1, global_rank=1)

    assert "pageNo" not in payload
    assert "priceImageUrl" not in payload
    assert payload["pageRank"] == 1
    assert payload["platformRank"] == 1
    assert payload["price"] == 12.5

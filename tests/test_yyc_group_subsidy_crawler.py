import json

from src.yyc_crawler.group_subsidy_crawler import (
    GROUP_BUYING_SOURCE,
    GROUP_BUYING_URL,
    HUNDRED_SUBSIDY_SOURCE,
    HUNDRED_SUBSIDY_URL,
    LOGIN_SUCCESS_XPATH,
    SUBSIDY_CARD_XPATH,
    YaoexGroupSubsidyCrawler,
    chunked,
    parse_date,
    parse_price_text,
    parse_sensors,
)


def test_parse_group_subsidy_values():
    assert parse_price_text("¥ 1,234.50 起") == (1234.5, "TEXT")
    assert parse_price_text("¥ 12 .79") == (12.79, "TEXT")
    assert parse_price_text("签署协议后可见") == (-1, "AGREEMENT")
    assert parse_date("效期 2028-04-13") == 20280413


def test_parse_sensors_rejects_invalid_json():
    assert parse_sensors(json.dumps({"spuCode": "A001", "price": 3.95})) == {
        "spuCode": "A001",
        "price": 3.95,
    }
    assert parse_sensors("not-json") == {}


def test_extract_subsidy_card_uses_data_sensors_fields():
    sensors = json.dumps(
        {
            "spuCode": "8353YCH130610",
            "title": "弘森药业 盐酸雷尼替丁胶囊",
            "image": "https://example.test/54390024_1.jpg",
            "factoryName": "苏州弘森药业股份有限公司",
            "expirationDate": "2028-04-13",
            "spec": "0.15g*30粒/瓶",
            "storeName": "广东壹号药业有限公司",
            "inventory": 18394,
            "price": "3.95",
        },
        ensure_ascii=False,
    )

    class FakeCard:
        text = "百亿补贴商品"

        def get_attribute(self, name):
            return sensors if name == "data-sensors" else None

        def find_elements(self, *_args):
            return []

    crawler = YaoexGroupSubsidyCrawler.__new__(YaoexGroupSubsidyCrawler)
    crawler.browser = type("Browser", (), {"current_url": HUNDRED_SUBSIDY_URL})()

    result = crawler._extract_subsidy_card(FakeCard(), 1)

    assert result["platformGoodsId"] == "8353YCH130610"
    assert result["platformGoodsName"] == "弘森药业 盐酸雷尼替丁胶囊"
    assert result["manufacturer"] == "苏州弘森药业股份有限公司"
    assert result["supplier"] == "广东壹号药业有限公司"
    assert result["spec"] == "0.15g*30粒/瓶"
    assert result["price"] == 3.95
    assert result["priceSource"] == "TEXT"
    assert result["stockText"] == "18394"
    assert result["validityEndDate"] == 20280413


def test_login_waits_until_authenticated_header_is_visible(monkeypatch):
    class FakeElement:
        def __init__(self):
            self.clicked = False

        def send_keys(self, _value):
            return None

        def click(self):
            self.clicked = True

    class FakeActions:
        def move_to_element(self, _element):
            return self

        def click(self):
            return self

        def perform(self):
            return None

    elements = {
        '//input[@id="username"]': FakeElement(),
        '//input[@id="password"]': FakeElement(),
        '//*[@id="captcha-box"]': FakeElement(),
        '//input[@id="login-btn"]': FakeElement(),
    }
    crawler = YaoexGroupSubsidyCrawler.__new__(YaoexGroupSubsidyCrawler)
    crawler.browser = object()
    crawler.driver = type(
        "Driver",
        (),
        {"find_element": lambda _self, xpath: elements[xpath]},
    )()
    crawler.username = "user"
    crawler.password = "password"
    completed = []
    crawler._wait_for_login_success = lambda: completed.append(True)
    monkeypatch.setattr(
        "src.yyc_crawler.group_subsidy_crawler.WebDriverWait",
        lambda *_args, **_kwargs: type(
            "Wait", (), {"until": lambda _self, _value: True}
        )(),
    )
    monkeypatch.setattr(
        "src.yyc_crawler.group_subsidy_crawler.ActionChains",
        lambda _browser: FakeActions(),
    )
    monkeypatch.setattr(
        "src.yyc_crawler.group_subsidy_crawler.time.sleep", lambda _seconds: None
    )

    crawler.login()

    assert elements['//input[@id="login-btn"]'].clicked is True
    assert completed == [True]
    assert "yaoex-common-header__user-list" in LOGIN_SUCCESS_XPATH
    assert "login-out" in LOGIN_SUCCESS_XPATH


def test_chunked_resets_page_rank_and_preserves_platform_rank():
    pages = list(
        chunked(
            [{"pageRank": rank, "platformRank": rank} for rank in range(1, 24)],
            20,
        )
    )

    assert [item["pageRank"] for item in pages[1]] == [1, 2, 3]
    assert [item["platformRank"] for item in pages[1]] == [21, 22, 23]


def test_start_collects_group_buying_before_hundred_subsidy():
    crawler = YaoexGroupSubsidyCrawler.__new__(YaoexGroupSubsidyCrawler)
    calls = []
    crawler.collect_source = lambda *args, **kwargs: calls.append((args, kwargs))

    crawler.start()

    assert [(args[0], args[1]) for args, _kwargs in calls] == [
        (GROUP_BUYING_URL, GROUP_BUYING_SOURCE),
        (HUNDRED_SUBSIDY_URL, HUNDRED_SUBSIDY_SOURCE),
    ]
    assert calls[1][1] == {"paginated": True}


def test_collect_paginated_pages_reports_every_page(monkeypatch):
    class FakeCard:
        def __init__(self, key):
            self.key = key
            self.text = key

        def get_attribute(self, name):
            return self.key if name == "data-sensors" else None

        def find_elements(self, *_args):
            return []

    class FakeBrowser:
        def __init__(self):
            self.page = 0
            self.pages = [[FakeCard("a"), FakeCard("b")], [FakeCard("c")]]

        def find_elements(self, _by, xpath):
            if xpath == SUBSIDY_CARD_XPATH:
                return self.pages[self.page]
            return [object()] if self.page == 0 else []

        def execute_script(self, script, _element):
            if script == "arguments[0].click();":
                self.page += 1

    crawler = YaoexGroupSubsidyCrawler.__new__(YaoexGroupSubsidyCrawler)
    crawler.browser = FakeBrowser()
    reports = []
    crawler.report = lambda source, page, results: reports.append(
        (source, page, results)
    )
    monkeypatch.setattr(
        "src.yyc_crawler.group_subsidy_crawler.time.sleep", lambda _seconds: None
    )

    crawler.collect_paginated_pages(
        HUNDRED_SUBSIDY_SOURCE,
        SUBSIDY_CARD_XPATH,
        lambda card, rank: {"platformGoodsId": card.key, "platformRank": rank},
    )

    assert [report[1] for report in reports] == [1, 2]
    assert [[item["pageRank"] for item in report[2]] for report in reports] == [
        [1, 2],
        [1],
    ]
    assert [item["platformRank"] for report in reports for item in report[2]] == [
        1,
        2,
        3,
    ]


def test_report_uses_distinct_sources_in_sequence(monkeypatch):
    crawler = YaoexGroupSubsidyCrawler.__new__(YaoexGroupSubsidyCrawler)
    crawler.platform_code = "YIYAOCHENG"
    crawler.platform_name = "一药城"
    crawler.api_base_url = "http://price-pulse.test/api/rpa"
    crawler.browser = type(
        "Browser", (), {"current_url": "https://mall.yaoex.com/list"}
    )()
    calls = []

    def fake_report(payload, api_base_url):
        calls.append((payload, api_base_url))
        return {"insertedCount": len(payload["results"]), "duplicate": False}

    monkeypatch.setattr(
        "src.yyc_crawler.group_subsidy_crawler.raw_quote_service.report_raw_quote_results",
        fake_report,
    )

    crawler.report(GROUP_BUYING_SOURCE, 1, [{"platformRank": 1}])
    crawler.report(HUNDRED_SUBSIDY_SOURCE, 1, [{"platformRank": 1}])

    assert [call[0]["crawlSource"] for call in calls] == [
        GROUP_BUYING_SOURCE,
        HUNDRED_SUBSIDY_SOURCE,
    ]
    assert all("workerCode" not in call[0] for call in calls)

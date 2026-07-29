import json

import pytest

from src.common.service import raw_quote_service
from src.ybm_crawler.main import (
    YBM_Crawler,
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


def test_rank_sharding_is_disabled_by_default_for_list_crawl():
    crawler = YBM_Crawler.__new__(YBM_Crawler)
    crawler.enable_shard = False
    crawler.shardTotal = 2
    crawler.shardIndex = 0

    assert crawler._in_current_shard(1)
    assert crawler._in_current_shard(2)


def test_rank_sharding_can_be_enabled_explicitly():
    crawler = YBM_Crawler.__new__(YBM_Crawler)
    crawler.enable_shard = True
    crawler.shardTotal = 2
    crawler.shardIndex = 0

    assert crawler._in_current_shard(1)
    assert not crawler._in_current_shard(2)


def test_report_raw_quote_results_posts_json_payload(monkeypatch):
    calls = []

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"success": True, "insertedCount": 1}

    def fake_post(url, headers, data, timeout):
        calls.append((url, headers, json.loads(data), timeout))
        return FakeResponse()

    monkeypatch.setattr(raw_quote_service.requests, "post", fake_post)

    result = raw_quote_service.report_raw_quote_results(
        {"results": [{"priceText": "签署协议后可见"}]},
        api_base_url="http://price-pulse.dev.jianke.com/api/rpa/",
        timeout=5,
        retries=1,
    )

    assert result == {"success": True, "insertedCount": 1}
    assert calls == [
        (
            "http://price-pulse.dev.jianke.com/api/rpa/raw-quote-results",
            {"Content-Type": "application/json"},
            {"results": [{"priceText": "签署协议后可见"}]},
            5,
        )
    ]

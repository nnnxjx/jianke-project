import math
from dataclasses import FrozenInstanceError

import pytest

from src.tmall_sale import main as tmall_main
from src.tmall_sale.main import TmallShelve
from src.tmall_sale.normalized_search import (
    NORMALIZE_API_URL,
    NormalizationError,
    NormalizedProduct,
    build_fallback_query,
    extract_brand,
    is_strict_match,
    normalize_title,
    parse_normalized_product,
)


class ImmediateWait:
    def __init__(self, *_args, **_kwargs):
        pass

    def until(self, _condition):
        return object()


class FakeCategoryBrowser:
    def __init__(self):
        self.urls = []
        self.scripts = []

    def get(self, url):
        self.urls.append(url)

    def execute_script(self, script):
        self.scripts.append(script)


class FakeCategoryDriver:
    def isAlertPersent(self):
        return False

    def doesWebElementExist(self, _xpath):
        return False


class FakeSpu:
    def __init__(self, class_name):
        self.class_name = class_name

    def get_attribute(self, name):
        assert name == "class"
        return self.class_name


def make_search_subject(monkeypatch, *, spu, next_button):
    monkeypatch.setattr(tmall_main, "WebDriverWait", ImmediateWait)
    monkeypatch.setattr(tmall_main.time, "sleep", lambda _seconds: None)
    subject = TmallShelve.__new__(TmallShelve)
    subject.browser = FakeCategoryBrowser()
    subject.driver = FakeCategoryDriver()
    calls = {"submitted": [], "fallback": [], "waited": [], "clicked": [], "normalized": []}
    subject._submit_category_search = lambda text: calls["submitted"].append(text)
    subject._find_spu_result = lambda: spu
    subject._wait_next_enabled = lambda timeout=5: calls["waited"].append(timeout) or next_button
    subject._click_next = lambda button=None: calls["clicked"].append(button)
    subject._fallback_search = lambda row: calls["fallback"].append(row) or False
    monkeypatch.setattr(
        "src.tmall_sale.normalized_search.normalize_title",
        lambda text: calls["normalized"].append(text),
    )
    return subject, calls


def test_search_uses_usable_barcode_result_without_fallback_or_normalization(monkeypatch):
    next_button = object()
    subject, calls = make_search_subject(
        monkeypatch,
        spu=FakeSpu("sell-component-general-category-result-spu result-item"),
        next_button=next_button,
    )

    result = subject.search({"条码": "6901234567890", "商品名称": "维生素片", "规格": "10mg*100片"})

    assert result is True
    assert calls == {
        "submitted": ["6901234567890"],
        "fallback": [],
        "waited": [5],
        "clicked": [next_button],
        "normalized": [],
    }


def test_search_falls_back_once_when_barcode_has_no_spu(monkeypatch):
    subject, calls = make_search_subject(monkeypatch, spu=None, next_button=object())
    row = {"条码": "6901234567890", "商品名称": "维生素片", "规格": "10mg*100片"}

    result = subject.search(row)

    assert result is False
    assert calls["fallback"] == [row]
    fallback_row = calls["fallback"][0]
    assert f'{fallback_row["商品名称"]} {fallback_row["规格"]}' == "维生素片 10mg*100片"
    assert calls["clicked"] == []


def test_search_falls_back_once_when_barcode_spu_is_readonly(monkeypatch):
    subject, calls = make_search_subject(
        monkeypatch,
        spu=FakeSpu("sell-component-general-category-result-spu result-item readonly"),
        next_button=object(),
    )

    result = subject.search({"条码": "6901234567890", "商品名称": "维生素片", "规格": "10mg*100片"})

    assert result is False
    assert len(calls["fallback"]) == 1
    assert calls["waited"] == []
    assert calls["clicked"] == []


def test_search_falls_back_once_when_next_button_stays_disabled(monkeypatch):
    subject, calls = make_search_subject(
        monkeypatch,
        spu=FakeSpu("sell-component-general-category-result-spu result-item"),
        next_button=None,
    )

    result = subject.search({"条码": "6901234567890", "商品名称": "维生素片", "规格": "10mg*100片"})

    assert result is False
    assert len(calls["fallback"]) == 1
    assert calls["waited"] == [5]
    assert calls["clicked"] == []


def test_build_fallback_query_joins_clean_values():
    assert build_fallback_query("谷维素片（益民）", "10mg*100片") == "谷维素片（益民） 10mg*100片"


@pytest.mark.parametrize("missing", ["", "   ", None, math.nan, "nan", " NaN "])
def test_build_fallback_query_omits_missing_values(missing):
    assert build_fallback_query("谷维素片", missing) == "谷维素片"
    assert build_fallback_query(missing, "10mg*100片") == "10mg*100片"


def test_extract_brand_supports_ascii_and_full_width_parentheses():
    assert extract_brand("谷维素片(Yimin)") == "Yimin"
    assert extract_brand("谷维素片（益民）") == "益民"


def test_extract_brand_returns_last_non_empty_parenthesized_group():
    assert extract_brand("谷维素片（ ）(第一品牌)（最终品牌）") == "最终品牌"


@pytest.mark.parametrize("value", ["谷维素片", "谷维素片()（ ）", "", None, math.nan, "nan"])
def test_extract_brand_returns_empty_when_no_usable_group(value):
    assert extract_brand(value) == ""


def test_normalized_product_is_frozen():
    product = NormalizedProduct(brand="益民", common_name="谷维素片", spec="10mg*100片")

    with pytest.raises(FrozenInstanceError):
        product.brand = "其他"


def test_parse_normalized_product_returns_clean_product():
    payload = {
        "data": {
            "trade_name": "  谷维素片（益民）  ",
            "common_name": " 谷维素片 ",
            "spec": " 10mg*100片 ",
        }
    }

    assert parse_normalized_product(payload) == NormalizedProduct(
        brand="益民", common_name="谷维素片", spec="10mg*100片"
    )


@pytest.mark.parametrize("payload", [None, [], {}, {"data": None}, {"data": []}])
def test_parse_normalized_product_requires_dict_data(payload):
    with pytest.raises(NormalizationError):
        parse_normalized_product(payload)


@pytest.mark.parametrize(
    "field,value",
    [
        ("trade_name", "谷维素片"),
        ("trade_name", "谷维素片（）"),
        ("common_name", " "),
        ("common_name", None),
        ("spec", "nan"),
        ("spec", math.nan),
    ],
)
def test_parse_normalized_product_requires_complete_fields(field, value):
    data = {
        "trade_name": "谷维素片（益民）",
        "common_name": "谷维素片",
        "spec": "10mg*100片",
        "brand": "ignored response brand",
    }
    data[field] = value

    with pytest.raises(NormalizationError):
        parse_normalized_product({"data": data})


@pytest.mark.parametrize("field", ["trade_name", "common_name", "spec"])
@pytest.mark.parametrize("value", [123, True, [], {}])
def test_parse_normalized_product_requires_string_fields(field, value):
    data = {
        "trade_name": "谷维素片（益民）",
        "common_name": "谷维素片",
        "spec": "10mg*100片",
    }
    data[field] = value

    with pytest.raises(NormalizationError, match="must be strings"):
        parse_normalized_product({"data": data})


def test_is_strict_match_accepts_exact_complete_products():
    source = NormalizedProduct("益民", "谷维素片", "10mg*100片")
    candidate = NormalizedProduct("益民", "谷维素片", "10mg*100片")

    assert is_strict_match(source, candidate)


@pytest.mark.parametrize(
    "candidate",
    [
        NormalizedProduct("其他", "谷维素片", "10mg*100片"),
        NormalizedProduct("益民", "维生素片", "10mg*100片"),
        NormalizedProduct("益民", "谷维素片", "20mg*100片"),
        NormalizedProduct("", "谷维素片", "10mg*100片"),
    ],
)
def test_is_strict_match_rejects_different_or_incomplete_candidates(candidate):
    source = NormalizedProduct("益民", "谷维素片", "10mg*100片")

    assert not is_strict_match(source, candidate)


def test_is_strict_match_rejects_incomplete_source():
    source = NormalizedProduct("益民", "", "10mg*100片")
    candidate = NormalizedProduct("益民", "", "10mg*100片")

    assert not is_strict_match(source, candidate)


class FakeResponse:
    def __init__(self, payload=None, *, status_error=None, json_error=None):
        self.payload = payload
        self.status_error = status_error
        self.json_error = json_error
        self.raise_for_status_called = False
        self.json_called = False

    def raise_for_status(self):
        self.raise_for_status_called = True
        if self.status_error:
            raise self.status_error

    def json(self):
        self.json_called = True
        if self.json_error:
            raise self.json_error
        return self.payload


def test_normalize_title_posts_json_and_parses_response():
    response = FakeResponse(
        {
            "data": {
                "trade_name": "谷维素片（益民）",
                "common_name": "谷维素片",
                "spec": "10mg*100片",
            }
        }
    )
    calls = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return response

    result = normalize_title("谷维素片（益民） 10mg*100片", post=fake_post, timeout=3.5)

    assert NORMALIZE_API_URL == "http://drug-api.internal.jianke.com/api/normalize"
    assert calls == [
        (
            (NORMALIZE_API_URL,),
            {
                "headers": {"Content-Type": "application/json"},
                "json": {"text": "谷维素片（益民） 10mg*100片"},
                "timeout": 3.5,
            },
        )
    ]
    assert math.isfinite(calls[0][1]["timeout"])
    assert response.raise_for_status_called
    assert response.json_called
    assert result == NormalizedProduct("益民", "谷维素片", "10mg*100片")


def test_normalize_title_uses_positive_finite_default_timeout():
    response = FakeResponse(
        {
            "data": {
                "trade_name": "谷维素片（益民）",
                "common_name": "谷维素片",
                "spec": "10mg*100片",
            }
        }
    )
    posted = {}

    def fake_post(*args, **kwargs):
        posted.update(kwargs)
        return response

    normalize_title("谷维素片（益民） 10mg*100片", post=fake_post)

    assert posted["timeout"] > 0
    assert math.isfinite(posted["timeout"])


def test_normalize_title_converts_request_failure():
    def failing_post(*args, **kwargs):
        raise OSError("network unavailable")

    with pytest.raises(NormalizationError, match="network unavailable"):
        normalize_title("谷维素片", post=failing_post)


@pytest.mark.parametrize(
    "response,error_message",
    [
        (FakeResponse(status_error=RuntimeError("HTTP 500")), "HTTP 500"),
        (FakeResponse(json_error=ValueError("invalid JSON")), "invalid JSON"),
        (FakeResponse({"unexpected": {}}), "data object"),
    ],
)
def test_normalize_title_converts_response_failures(response, error_message):
    with pytest.raises(NormalizationError, match=error_message):
        normalize_title("谷维素片", post=lambda *args, **kwargs: response)

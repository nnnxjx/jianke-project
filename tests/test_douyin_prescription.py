from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from selenium.common.exceptions import StaleElementReferenceException

import src.douyin_prescription.main as prescription_module
from src.douyin_prescription.main import (
    APPROVED_ORDERS_PATH,
    CONSUME_CALLBACK_PATH,
    SUBMIT_PATH,
    ApprovedOrder,
    DouyinPrescription,
    PrescriptionApiClient,
    PrescriptionApiError,
    _browser_session_alive,
    build_submit_payload,
    missing_submit_fields,
)


class FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code
        self.text = str(payload)

    def json(self) -> Any:
        return self.payload


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)


def sample_detail(order_id: str = "6928514257780374980") -> dict[str, Any]:
    return {
        "prescription": {
            "orderId": order_id,
            "prescriptionNo": "6889264855794432",
            "prescriptionPic": ["https://example.com/prescription.jpg"],
            "drugInfos": [
                {
                    "productName": "硝酸甘油舌下片",
                    "skuDetail": [{"DisplayName": "0.3mg*25片"}],
                    "skuNum": "1",
                    "useInfo": {
                        "useMethod": "舌下含服",
                        "frequencyUnit": "日",
                        "frequencyAmount": "3",
                        "eachDose": "1",
                        "perdoseUnit": "片",
                    },
                }
            ],
        },
        "consultationInfo": {
            "PatientInfo": {
                "PatientData": {"name": "张三", "gender": "男", "age": "42"}
            },
            "ConsultationInfo": {"DiseaseDetail": "冠心病"},
        },
    }


def test_build_submit_payload_matches_swagger_contract() -> None:
    payload = build_submit_payload(
        sample_detail(), shop_name="方舟健客医药旗舰店", platform="douyin"
    )

    assert payload == {
        "age": 42,
        "diagnosis": "冠心病",
        "dosageAdvice": "舌下含服 每日3次 每次1片",
        "gender": 0,
        "patientName": "张三",
        "platform": "douyin",
        "prescriptionCode": "6889264855794432",
        "prescriptionFile": "https://example.com/prescription.jpg",
        "productList": [
            {"productSpecName": "硝酸甘油舌下片 0.3mg*25片", "quantity": 1}
        ],
        "shopName": "方舟健客医药旗舰店",
        "thirdOrderCode": "6928514257780374980",
    }


def test_api_client_uses_documented_paths_and_payloads() -> None:
    session = FakeSession(
        [
            FakeResponse(
                {
                    "success": True,
                    "data": [
                        {
                            "thirdOrderCode": "O1",
                            "platform": "douyin",
                            "shopName": "店铺",
                        }
                    ],
                }
            ),
            FakeResponse({"success": True, "data": True}),
            FakeResponse({"success": True, "data": {"taskId": "T1"}}),
        ]
    )
    client = PrescriptionApiClient("http://service.test", session=session)

    orders = client.approved_orders("douyin", "店铺", limit=25)
    client.consume_callback("O1", "douyin")
    client.submit({"thirdOrderCode": "O2"})

    assert orders == [ApprovedOrder("O1", "douyin", "店铺")]
    assert session.calls[0] == (
        "GET",
        f"http://service.test{APPROVED_ORDERS_PATH}",
        {
            "params": {"platform": "douyin", "limit": 25, "shopName": "店铺"},
            "timeout": 30,
        },
    )
    assert session.calls[1][0:2] == (
        "POST",
        f"http://service.test{CONSUME_CALLBACK_PATH}",
    )
    assert session.calls[1][2]["json"] == {
        "platform": "douyin",
        "thirdOrderCode": "O1",
    }
    assert session.calls[2][0:2] == (
        "POST",
        f"http://service.test{SUBMIT_PATH}",
    )


def test_api_client_rejects_unsuccessful_result() -> None:
    client = PrescriptionApiClient(
        session=FakeSession(
            [FakeResponse({"success": False, "code": "B.ERROR", "message": "失败"})]
        )
    )

    with pytest.raises(PrescriptionApiError, match="失败"):
        client.approved_orders("douyin")


def test_api_client_retries_transient_gateway_failure(monkeypatch) -> None:
    session = FakeSession(
        [
            FakeResponse({}, status_code=502),
            FakeResponse(
                {
                    "success": True,
                    "data": [
                        {
                            "thirdOrderCode": "O-RETRY",
                            "platform": "tmall",
                        }
                    ],
                }
            ),
        ]
    )
    sleeps: list[float] = []
    monkeypatch.setattr(prescription_module.time, "sleep", sleeps.append)
    client = PrescriptionApiClient(
        "http://service.test", session=session, retry_attempts=2, retry_backoff=0.25
    )

    assert client.approved_orders("tmall", "店铺") == [
        ApprovedOrder("O-RETRY", "tmall")
    ]
    assert len(session.calls) == 2
    assert sleeps == [0.25]


def test_api_client_does_not_retry_submit_gateway_failure(monkeypatch) -> None:
    session = FakeSession(
        [FakeResponse({}, status_code=502), FakeResponse({"success": True})]
    )
    sleeps: list[float] = []
    monkeypatch.setattr(prescription_module.time, "sleep", sleeps.append)
    client = PrescriptionApiClient(
        "http://service.test", session=session, retry_attempts=3
    )

    with pytest.raises(PrescriptionApiError, match="after 1 attempt"):
        client.submit({"thirdOrderCode": "O-NO-RETRY"})

    assert len(session.calls) == 1
    assert sleeps == []


def test_flow_finishes_callbacks_before_pending_submissions(capsys) -> None:
    events: list[str] = []

    class FakeApi:
        def approved_orders(self, platform: str, shop_name: str) -> list[ApprovedOrder]:
            events.append("get-approved")
            return [ApprovedOrder("O1", platform, shop_name, audit_status=2)]

        def consume_callback(self, order_id: str, platform: str) -> None:
            events.append(f"callback:{order_id}")

        def submit(self, payload: dict[str, Any]) -> None:
            events.append(f"submit:{payload['thirdOrderCode']}")

    class TestFlow(DouyinPrescription):
        def _ensure_browser(self) -> None:
            events.append("open-page")
            self.page_shop_name = "店铺"

        def _select_all_tab(self) -> None:
            events.append("select-all")

        def search_and_review_order(self, order: ApprovedOrder) -> dict[str, Any]:
            events.append(f"review:{order.third_order_code}")
            return sample_detail(order.third_order_code)

        def iter_pending_details(self):
            events.append("search-pending")
            yield sample_detail("O2")

        def _close_detail(self) -> None:
            pass

    flow = TestFlow({"shopName": "店铺", "platform": "douyin"}, api_client=FakeApi())

    assert flow.start() == {
        "approved": 1,
        "rejected": 0,
        "callbacks": 1,
        "submitted": 1,
        "failed": 0,
    }
    assert events == [
        "open-page",
        "select-all",
        "get-approved",
        "review:O1",
        "callback:O1",
        "search-pending",
        "submit:O2",
    ]
    output = capsys.readouterr().out
    assert "[抖音处方] 当前店铺名称: 店铺" in output
    assert (
        '[抖音处方] consumeCallback 上报数据: {"platform": "douyin", '
        '"thirdOrderCode": "O1"}' in output
    )
    assert "[抖音处方] submit 上报数据:" in output
    assert '"thirdOrderCode": "O2"' in output
    assert '"shopName": "店铺"' in output


def test_flow_reports_exact_missing_prescription_fields(capsys) -> None:
    class FakeApi:
        def approved_orders(self, platform: str, shop_name: str) -> list[ApprovedOrder]:
            return []

        def submit(self, payload: dict[str, Any]) -> None:
            raise AssertionError("incomplete payload must not be submitted")

    class TestFlow(DouyinPrescription):
        def _ensure_browser(self) -> None:
            self.page_shop_name = "页面店铺"
            self.shop_name = self.page_shop_name

        def _select_all_tab(self) -> None:
            pass

        def iter_pending_details(self):
            yield {
                "prescription": {
                    "orderId": "O-MISSING",
                    "prescriptionNo": "P-MISSING",
                    "prescriptionPic": [],
                    "drugInfos": [],
                },
                "consultationInfo": {
                    "PatientInfo": {"PatientData": {}},
                    "ConsultationInfo": {},
                },
            }

        def _close_detail(self) -> None:
            pass

    flow = TestFlow(
        {"shopName": "页面店铺", "platform": "douyin"}, api_client=FakeApi()
    )

    result = flow.start()
    output = capsys.readouterr().out

    assert result["failed"] == 1
    assert "处方=P-MISSING" in output
    assert "订单=O-MISSING" in output
    assert "年龄(age)" in output
    assert "用药人姓名(patientName)" in output
    assert "诊断/主诉(diagnosis)" in output
    assert "处方图片(prescriptionFile)" in output
    assert "药品明细(productList)" in output


def test_flow_stops_before_any_api_call_when_page_shop_name_is_missing() -> None:
    class FakeApi:
        def approved_orders(self, platform: str, shop_name: str) -> list[ApprovedOrder]:
            raise AssertionError("shop guard must run before approvedOrders")

    class TestFlow(DouyinPrescription):
        def _ensure_browser(self) -> None:
            self.page_shop_name = ""

        def _select_all_tab(self) -> None:
            raise AssertionError("shop guard must run before selecting 全部")

    flow = TestFlow(
        {"shopName": "配置店铺", "platform": "douyin"}, api_client=FakeApi()
    )

    with pytest.raises(RuntimeError, match="未获取到店铺名称"):
        flow.start()


def test_not_found_order_is_still_consumed_without_platform_audit() -> None:
    events: list[str] = []

    class FakeApi:
        def approved_orders(self, platform: str, shop_name: str) -> list[ApprovedOrder]:
            return [ApprovedOrder("O-NOT-FOUND", platform, shop_name, audit_status=2)]

        def consume_callback(self, order_id: str, platform: str) -> None:
            events.append(f"callback:{order_id}")

    class TestFlow(DouyinPrescription):
        def _ensure_browser(self) -> None:
            self.page_shop_name = "页面店铺"
            self.shop_name = self.page_shop_name

        def _select_all_tab(self) -> None:
            events.append("select-all")

        def search_and_review_order(self, order: ApprovedOrder) -> None:
            events.append(f"not-found:{order.third_order_code}")
            return None

        def iter_pending_details(self):
            return iter(())

        def _close_detail(self) -> None:
            pass

    flow = TestFlow(
        {"shopName": "配置店铺", "platform": "douyin"}, api_client=FakeApi()
    )

    assert flow.start() == {
        "approved": 0,
        "rejected": 0,
        "callbacks": 1,
        "submitted": 0,
        "failed": 0,
    }
    assert events == ["select-all", "not-found:O-NOT-FOUND", "callback:O-NOT-FOUND"]


def test_already_approved_order_is_consumed_without_repeating_audit() -> None:
    events: list[str] = []

    class Cell:
        def __init__(self, text: str) -> None:
            self.text = text

    class ApprovedRow:
        def get_attribute(self, name: str) -> str:
            assert name == "data-row-key"
            return "7678601393946689843"

        def find_elements(self, by: str, value: str):
            if value == "./td":
                return [Cell("7678601393946689843"), Cell("审核通过"), Cell("查看")]
            if 'normalize-space()="审核"' in value:
                return []
            raise AssertionError(f"unexpected locator: {value}")

    row = ApprovedRow()

    class FakeApi:
        def approved_orders(self, platform: str, shop_name: str) -> list[ApprovedOrder]:
            return [ApprovedOrder("7678601393946689843", platform, shop_name, audit_status=2)]

        def consume_callback(self, order_id: str, platform: str) -> None:
            events.append(f"callback:{order_id}")

    class TestFlow(DouyinPrescription):
        def _ensure_browser(self) -> None:
            self.page_shop_name = "页面店铺"
            self.shop_name = self.page_shop_name

        def _select_all_tab(self) -> None:
            pass

        def search_order(self, order_id: str) -> None:
            events.append(f"search:{order_id}")

        def _order_results(self):
            return [(row, "7678601393946689843")]

        def iter_pending_details(self):
            return iter(())

        def _close_detail(self) -> None:
            pass

    flow = TestFlow({"shopName": "配置店铺"}, api_client=FakeApi())

    assert flow.start() == {
        "approved": 0,
        "rejected": 0,
        "callbacks": 1,
        "submitted": 0,
        "failed": 0,
    }
    assert events == [
        "search:7678601393946689843",
        "callback:7678601393946689843",
    ]


def test_pending_order_without_audit_permission_is_not_consumed() -> None:
    events: list[str] = []

    class Cell:
        def __init__(self, text: str) -> None:
            self.text = text

    class PendingRow:
        def get_attribute(self, name: str) -> str:
            assert name == "data-row-key"
            return "ORDER-NO-PERMISSION"

        def find_elements(self, by: str, value: str):
            if value == "./td":
                return [Cell("ORDER-NO-PERMISSION"), Cell("待审核"), Cell("查看")]
            if 'normalize-space()="审核"' in value:
                return []
            raise AssertionError(f"unexpected locator: {value}")

    row = PendingRow()

    class FakeApi:
        def approved_orders(self, platform: str, shop_name: str) -> list[ApprovedOrder]:
            return [ApprovedOrder("ORDER-NO-PERMISSION", platform, shop_name, audit_status=2)]

        def consume_callback(self, order_id: str, platform: str) -> None:
            events.append(f"callback:{order_id}")

    class TestFlow(DouyinPrescription):
        def _ensure_browser(self) -> None:
            self.page_shop_name = "页面店铺"
            self.shop_name = self.page_shop_name

        def _select_all_tab(self) -> None:
            pass

        def search_order(self, order_id: str) -> None:
            events.append(f"search:{order_id}")

        def _order_results(self):
            return [(row, "ORDER-NO-PERMISSION")]

        def iter_pending_details(self):
            return iter(())

        def _close_detail(self) -> None:
            pass

    flow = TestFlow({"shopName": "配置店铺"}, api_client=FakeApi())

    assert flow.start() == {
        "approved": 0,
        "rejected": 0,
        "callbacks": 0,
        "submitted": 0,
        "failed": 1,
    }
    assert events == ["search:ORDER-NO-PERMISSION"]


def test_first_search_result_reads_order_id_column_by_header() -> None:
    class Element:
        def __init__(self, text: str) -> None:
            self.text = text

    class Table:
        def find_elements(self, by: str, value: str):
            if value == "tbody tr.auxo-table-row[data-row-key]":
                return [Row()]
            assert value == ".//thead/tr[1]/th"
            return [
                Element(""),
                Element("订单ID"),
                Element("处方单ID"),
                Element("订单编号"),
            ]

    class Row:
        def find_elements(self, by: str, value: str):
            assert value == "./td"
            return [Element(""), Element("ORDER-ID"), Element("RX-ID"), Element("ORDER-NO")]

    class Browser:
        def find_elements(self, by: str, value: str):
            assert 'normalize-space()="订单ID"' in value
            return [Table()]

    flow = object.__new__(DouyinPrescription)
    flow.browser = Browser()

    _row, order_id = flow._first_order_result()
    assert order_id == "ORDER-ID"


def test_select_all_tab_waits_until_the_tab_is_selected() -> None:
    class Tab:
        selected = False

        def get_attribute(self, name: str) -> str:
            assert name == "aria-selected"
            return "true" if self.selected else "false"

        def click(self) -> None:
            self.selected = True

    tab = Tab()

    class Browser:
        def find_element(self, by: str, value: str):
            return tab

        def find_elements(self, by: str, value: str):
            return [tab]

    flow = object.__new__(DouyinPrescription)
    flow.browser = Browser()
    flow._random_wait = lambda: None

    flow._select_all_tab()

    assert tab.selected is True


@pytest.mark.parametrize(
    ("audit_status", "expected_action"),
    [(2, "审核通过"), (6, "驳回")],
)
def test_review_action_follows_audit_status(
    audit_status: int, expected_action: str
) -> None:
    events: list[str] = []
    class ReviewRow:
        def get_attribute(self, name: str) -> str:
            assert name == "data-row-key"
            return "review-row"

    row = ReviewRow()

    class TestFlow(DouyinPrescription):
        def search_order(self, order_id: str) -> None:
            events.append(f"search:{order_id}")

        def _order_results(self):
            return [(row, "ORDER-ID")]

        def _click_audit(self, actual_row: Any) -> None:
            assert actual_row is row
            events.append("click-audit")

        def collect_detail(self, *, order_id: str = "") -> dict[str, Any]:
            events.append(f"collect:{order_id}")
            return sample_detail(order_id)

        def _has_visible_button(self, text: str) -> bool:
            events.append(f"visible:{text}")
            return True

        def _click_text(self, text: str) -> None:
            events.append(f"action:{text}")

        def _wait_detail_status(self, text: str) -> None:
            events.append(f"wait:{text}")

    flow = TestFlow({"platform": "douyin"})
    result = flow.search_and_review_order(
        ApprovedOrder("ORDER-ID", "douyin", audit_status=audit_status)
    )

    assert result == sample_detail("ORDER-ID")
    assert events == [
        "search:ORDER-ID",
        "click-audit",
        "collect:ORDER-ID",
        f"visible:{expected_action}",
        f"action:{expected_action}",
        f"wait:{expected_action}",
    ]


def test_mismatched_first_order_id_never_opens_audit_drawer() -> None:
    class TestFlow(DouyinPrescription):
        def search_order(self, order_id: str) -> None:
            pass

        def _order_results(self):
            return [(object(), "OTHER-ID")]

        def _click_audit(self, row: Any) -> None:
            raise AssertionError("mismatched row must never be audited")

    flow = TestFlow({"platform": "douyin"})

    assert (
        flow.search_and_review_order(
            ApprovedOrder("ORDER-ID", "douyin", audit_status=2)
        )
        is None
    )


def test_multi_product_order_audits_every_matching_row_before_returning() -> None:
    events: list[str] = []

    class Row:
        def __init__(self, key: str) -> None:
            self.key = key

        def get_attribute(self, name: str) -> str:
            assert name == "data-row-key"
            return self.key

    rows = [Row("line-1"), Row("line-2")]

    class TestFlow(DouyinPrescription):
        def search_order(self, order_id: str) -> None:
            events.append(f"search:{order_id}")

        def _order_results(self):
            return [(rows[0], "ORDER-ID"), (rows[1], "ORDER-ID")]

        def _find_order_row_by_key(self, row_key: str):
            events.append(f"locate:{row_key}")
            return next(row for row in rows if row.key == row_key)

        def _click_audit(self, row: Row) -> None:
            events.append(f"audit:{row.key}")

        def collect_detail(self, *, order_id: str = "") -> dict[str, Any]:
            events.append("collect")
            return sample_detail(order_id)

        def _has_visible_button(self, text: str) -> bool:
            events.append(f"visible:{text}")
            return True

        def _click_text(self, text: str) -> None:
            events.append(f"action:{text}")

        def _wait_detail_status(self, text: str) -> None:
            events.append(f"wait:{text}")

        def _close_detail(self) -> None:
            events.append("close")

    flow = TestFlow({"platform": "douyin"})
    assert flow.search_and_review_order(
        ApprovedOrder("ORDER-ID", "douyin", audit_status=2)
    ) == sample_detail("ORDER-ID")
    assert events == [
        "search:ORDER-ID",
        "audit:line-1",
        "collect",
        "visible:审核通过",
        "action:审核通过",
        "wait:审核通过",
        "close",
        "locate:line-2",
        "audit:line-2",
        "collect",
        "visible:审核通过",
        "action:审核通过",
        "wait:审核通过",
        "close",
    ]


def test_pending_collection_uses_view_button_not_audit_button() -> None:
    events: list[str] = []

    class Button:
        def __init__(self, text: str) -> None:
            self.text = text

        def click(self) -> None:
            events.append(self.text)

    class Row:
        def find_elements(self, by: str, value: str):
            assert 'normalize-space()="查看"' in value
            return [Button("查看")]

    flow = object.__new__(DouyinPrescription)
    flow._random_wait = lambda: None

    flow._click_view(Row())

    assert events == ["查看"]


def test_pagination_does_not_reuse_stale_elements() -> None:
    class StaleElement:
        @property
        def text(self) -> str:
            raise StaleElementReferenceException("pagination rerendered")

        def get_attribute(self, name: str) -> str:
            raise StaleElementReferenceException("pagination rerendered")

    class FakeBrowser:
        def __init__(self) -> None:
            self.states = [
                {"page": "1", "hasNext": True, "disabled": False},
                {"page": "2", "hasNext": True, "disabled": False},
            ]

        def find_elements(self, by: str, value: str):
            return [StaleElement()]

        def execute_script(self, script: str):
            if "button.click()" in script:
                return True
            return self.states.pop(0)

    flow = object.__new__(DouyinPrescription)
    flow.browser = FakeBrowser()
    flow._random_wait = lambda: None

    assert flow._advance_pending_page("1") is True


def test_each_page_action_waits_randomly_between_one_and_three_seconds(
    monkeypatch,
) -> None:
    sampled: list[tuple[float, float]] = []
    slept: list[float] = []

    def fake_uniform(lower: float, upper: float) -> float:
        sampled.append((lower, upper))
        return 2.25

    monkeypatch.setattr(prescription_module.random, "uniform", fake_uniform)
    monkeypatch.setattr(prescription_module.time, "sleep", slept.append)

    DouyinPrescription._random_wait()

    assert sampled == [(1.0, 3.0)]
    assert slept == [2.25]


def test_read_label_value_extracts_inline_prescription_number() -> None:
    class InlineHeaderContainer:
        text = (
            "创建时间：2026/08/11 处方单编号：6896433624548096 "
            "订单编号：6928618592400211070"
        )

        def find_elements(self, by: str, value: str) -> list[Any]:
            return []

    assert (
        DouyinPrescription._read_label_value(
            InlineHeaderContainer(), ("处方单编号", "处方编号")
        )
        == "6896433624548096"
    )


def test_empty_prescription_code_is_rejected_before_submit() -> None:
    payload = build_submit_payload(
        sample_detail(), shop_name="测试店铺", platform="douyin"
    )
    payload["prescriptionCode"] = ""

    assert "处方编号(prescriptionCode)" in missing_submit_fields(payload)


def test_closed_browser_session_is_detected() -> None:
    class Process:
        def __init__(self, code):
            self.code = code

        def poll(self):
            return self.code

    class Browser:
        def __init__(self, code):
            self.service = type("Service", (), {"process": Process(code)})()

    assert _browser_session_alive(Browser(None)) is True
    assert _browser_session_alive(Browser(0)) is False
    assert _browser_session_alive(None) is False


def test_douyin_platform_is_fixed_by_script_constant() -> None:
    flow = DouyinPrescription({"platform": "tmall"})

    assert flow.platform == "douyin"


def test_douyin_login_uses_rpa_sdk_session_before_sending_sms() -> None:
    events: list[str] = []

    class Element:
        def __init__(self, name: str) -> None:
            self.name = name

        def clear(self) -> None:
            events.append(f"{self.name}:clear")

        def send_keys(self, value: str) -> None:
            events.append(f"{self.name}:send:{value}")

        def click(self) -> None:
            events.append(f"{self.name}:click")

    class OtpSession:
        def wait_code(self) -> str:
            events.append("otp:wait")
            return "445159"

        def close(self) -> None:
            events.append("otp:close")

    class OtpClient:
        def open_session(self, *, channel: str, timeout_seconds: int):
            events.append(f"otp:open:{channel}:{timeout_seconds}")
            return OtpSession()

    browser = type("Browser", (), {"current_url": "https://fxg.jinritemai.com/login"})()
    flow = DouyinPrescription(
        {"username": "18550109050", "otpChannelId": "ch-douyin", "otpTimeoutSeconds": 90},
        browser=browser,
        otp_client=OtpClient(),
    )
    elements = iter((Element("phone"), Element("send"), Element("code"), Element("login")))
    flow._wait_login_element = lambda locators, **kwargs: next(elements)

    flow._complete_otp_login()

    assert events == [
        "otp:open:ch-douyin:90",
        "phone:clear",
        "phone:send:18550109050",
        "send:click",
        "otp:wait",
        "code:clear",
        "code:send:445159",
        "login:click",
        "otp:close",
    ]


def test_douyin_config_includes_sms_login_account() -> None:
    config_path = (
        Path(prescription_module.__file__).resolve().with_name("config.json")
    )

    config = prescription_module.read_config(config_path)

    assert {
        "username": "18550109050",
        "otpChannelId": "ch-622a14cb424c42a79384726f1241dc56",
        "otpTimeoutSeconds": 120,
    }.items() <= config["accounts"][0].items()


def test_douyin_login_finds_actual_div_send_code_control(monkeypatch) -> None:
    events: list[str] = []

    class Element:
        def __init__(self, name: str) -> None:
            self.name = name
            self.class_reads = 0

        def clear(self) -> None:
            events.append(f"{self.name}:clear")

        def send_keys(self, value: str) -> None:
            events.append(f"{self.name}:send:{value}")

        def click(self) -> None:
            events.append(f"{self.name}:click")

        def is_displayed(self) -> bool:
            return True

        def is_enabled(self) -> bool:
            return True

        def get_attribute(self, name: str) -> str | None:
            if name == "class" and self.name == "send":
                self.class_reads += 1
                if self.class_reads == 1:
                    return "account-center-code-captcha disable"
                return "account-center-code-captcha"
            return None

    phone = Element("phone")
    send = Element("send")
    code = Element("code")
    login = Element("login")

    class Browser:
        current_url = "https://fxg.jinritemai.com/login"

        def find_elements(self, by: str, value: str) -> list[Element]:
            matches = {
                (
                    prescription_module.By.CSS_SELECTOR,
                    "input[placeholder*='手机号']",
                ): [phone],
                (
                    prescription_module.By.CSS_SELECTOR,
                    ".account-center-code-captcha",
                ): [send],
                (
                    prescription_module.By.CSS_SELECTOR,
                    "input[placeholder*='验证码']",
                ): [code],
                (
                    prescription_module.By.XPATH,
                    "//button[normalize-space(.)='登录']",
                ): [login],
            }
            return matches.get((by, value), [])

    browser = Browser()

    class ImmediateWait:
        def __init__(self, target: Browser, timeout: int) -> None:
            self.target = target

        def until(self, predicate):
            for _ in range(2):
                result = predicate(self.target)
                if result:
                    return result
            raise prescription_module.TimeoutException()

    class OtpSession:
        def wait_code(self) -> str:
            events.append("otp:wait")
            return "445159"

        def close(self) -> None:
            events.append("otp:close")

    class OtpClient:
        def open_session(self, *, channel: str, timeout_seconds: int):
            events.append(f"otp:open:{channel}:{timeout_seconds}")
            return OtpSession()

    monkeypatch.setattr(prescription_module, "WebDriverWait", ImmediateWait)
    flow = DouyinPrescription(
        {
            "username": "18550109050",
            "otpChannelId": "ch-douyin",
            "otpTimeoutSeconds": 90,
        },
        browser=browser,
        otp_client=OtpClient(),
    )

    flow._complete_otp_login()

    assert events == [
        "otp:open:ch-douyin:90",
        "phone:clear",
        "phone:send:18550109050",
        "send:click",
        "otp:wait",
        "code:clear",
        "code:send:445159",
        "login:click",
        "otp:close",
    ]


def test_douyin_login_closes_otp_session_when_page_step_fails() -> None:
    events: list[str] = []

    class PhoneInput:
        def clear(self) -> None:
            events.append("phone:clear")

        def send_keys(self, value: str) -> None:
            events.append(f"phone:send:{value}")

    class OtpSession:
        def close(self) -> None:
            events.append("otp:close")

    class OtpClient:
        def open_session(self, *, channel: str, timeout_seconds: int):
            events.append("otp:open")
            return OtpSession()

    browser = type("Browser", (), {"current_url": "https://fxg.jinritemai.com/login"})()
    flow = DouyinPrescription(
        {"username": "18550109050", "otpChannelId": "ch-douyin"},
        browser=browser,
        otp_client=OtpClient(),
    )
    page_steps = iter((PhoneInput(), prescription_module.TimeoutException()))

    def wait_for_step(locators, **kwargs):
        result = next(page_steps)
        if isinstance(result, Exception):
            raise result
        return result

    flow._wait_login_element = wait_for_step

    with pytest.raises(prescription_module.TimeoutException):
        flow._complete_otp_login()

    assert events == [
        "otp:open",
        "phone:clear",
        "phone:send:18550109050",
        "otp:close",
    ]


def test_douyin_login_runs_when_form_is_on_business_url() -> None:
    events: list[str] = []

    class Element:
        def __init__(self, name: str) -> None:
            self.name = name

        def clear(self) -> None:
            events.append(f"{self.name}:clear")

        def send_keys(self, value: str) -> None:
            events.append(f"{self.name}:send:{value}")

        def click(self) -> None:
            events.append(f"{self.name}:click")

        def is_displayed(self) -> bool:
            return True

        def is_enabled(self) -> bool:
            return True

        def get_attribute(self, name: str) -> str | None:
            return "account-center-code-captcha" if name == "class" else None

    class Browser:
        current_url = "https://fxg.jinritemai.com/ffa/instant-retail-industry/medicine/prescription/list"

        def find_elements(self, by: str, value: str) -> list[Element]:
            if by == prescription_module.By.CSS_SELECTOR and value == "input[name='mobile']":
                return [Element("login-form")]
            return []

    class OtpSession:
        def wait_code(self) -> str:
            events.append("otp:wait")
            return "445159"

        def close(self) -> None:
            events.append("otp:close")

    class OtpClient:
        def open_session(self, *, channel: str, timeout_seconds: int):
            events.append("otp:open")
            return OtpSession()

    flow = DouyinPrescription(
        {"username": "18550109050", "otpChannelId": "ch-douyin"},
        browser=Browser(),
        otp_client=OtpClient(),
    )
    elements = iter((Element("phone"), Element("send"), Element("code"), Element("login")))
    flow._wait_login_element = lambda locators, **kwargs: next(elements)

    flow._complete_otp_login()

    assert events == [
        "otp:open",
        "phone:clear",
        "phone:send:18550109050",
        "send:click",
        "otp:wait",
        "code:clear",
        "code:send:445159",
        "login:click",
        "otp:close",
    ]


def test_ensure_browser_waits_for_login_or_authenticated_surface(monkeypatch) -> None:
    events: list[str] = []

    class Element:
        def __init__(self, text: str = "") -> None:
            self.text = text

        def is_displayed(self) -> bool:
            return True

    class Browser:
        current_url = "https://fxg.jinritemai.com/ffa/instant-retail-industry/medicine/prescription/list"

        def __init__(self) -> None:
            self.state = "login"

        def get(self, url: str) -> None:
            events.append(f"get:{url}")

        def find_elements(self, by: str, value: str) -> list[Element]:
            if self.state == "login" and value == "input[name='mobile']":
                return [Element()]
            if self.state == "authenticated" and by == prescription_module.By.ID:
                return [Element()]
            if self.state == "authenticated" and "headerShopName" in value:
                return [Element("测试店铺")]
            return []

    class ImmediateWait:
        def __init__(self, browser: Browser, timeout: int) -> None:
            self.browser = browser

        def until(self, predicate):
            for _ in range(2):
                result = predicate(self.browser)
                if result:
                    return result
            raise prescription_module.TimeoutException()

    browser = Browser()
    monkeypatch.setattr(prescription_module, "WebDriverWait", ImmediateWait)
    monkeypatch.setattr(
        prescription_module.DouyinPrescription,
        "_random_wait",
        staticmethod(lambda: None),
    )
    flow = DouyinPrescription({"username": "18550109050"}, browser=browser)

    def complete_login() -> None:
        events.append("complete-login")
        browser.state = "authenticated"

    flow._complete_otp_login = complete_login
    flow._ensure_browser()

    assert events == [
        f"get:{flow.page_url}",
        "complete-login",
    ]
    assert flow.page_shop_name == "测试店铺"


def test_douyin_agreement_checkbox_is_relocated_after_stale_rerender(monkeypatch) -> None:
    monkeypatch.setattr(prescription_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(prescription_module.random, "uniform", lambda *_: 1.0)

    class Input:
        def __init__(self, owner):
            self.owner = owner

        def is_selected(self):
            if self.owner.stale_once:
                self.owner.stale_once = False
                raise StaleElementReferenceException("policy rerendered")
            return self.owner.checked

        def get_attribute(self, name):
            return None

    class Label:
        def __init__(self, owner):
            self.owner = owner

        def find_elements(self, by, value):
            return [Input(self.owner)]

        def click(self):
            self.owner.checked = True

    class Browser:
        def __init__(self):
            self.checked = False
            self.stale_once = True

        def find_elements(self, by, value):
            if "policyWrapper" in value:
                return [Label(self)]
            return []

    browser = Browser()
    flow = DouyinPrescription({}, browser=browser)
    flow._accept_login_agreement()

    assert browser.checked is True


def test_douyin_email_login_does_not_wait_for_second_login_button(monkeypatch) -> None:
    events: list[str] = []

    class Element:
        def __init__(self, name: str) -> None:
            self.name = name

        def click(self) -> None:
            events.append(f"{self.name}:click")

        def clear(self) -> None:
            events.append(f"{self.name}:clear")

        def send_keys(self, value: str) -> None:
            events.append(f"{self.name}:send:{value}")

    flow = DouyinPrescription(
        {"email": "user@example.com", "password": "secret"},
        browser=object(),
    )
    flow._login_surface_present = lambda: True
    elements = iter((Element("email"), Element("password")))
    switch_probe = True

    def wait_login_element(locators, **kwargs):
        nonlocal switch_probe
        if switch_probe:
            switch_probe = False
            raise prescription_module.TimeoutException()
        return next(elements)

    flow._wait_login_element = wait_login_element
    flow._accept_login_agreement = lambda: events.append("agreement:click")
    monkeypatch.setattr(flow, "_pause_before_action", lambda action: None)

    flow._complete_email_login()

    assert events == [
        "email:click",
        "email:clear",
        "email:send:user@example.com",
        "password:click",
        "password:clear",
        "password:send:secret",
        "agreement:click",
    ]

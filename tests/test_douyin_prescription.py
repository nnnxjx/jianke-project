from __future__ import annotations

from typing import Any

import pytest

from src.douyin_prescription.main import (
    APPROVED_ORDERS_PATH,
    CONSUME_CALLBACK_PATH,
    SUBMIT_PATH,
    ApprovedOrder,
    DouyinPrescription,
    PrescriptionApiClient,
    PrescriptionApiError,
    build_submit_payload,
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


def test_flow_finishes_callbacks_before_pending_submissions() -> None:
    events: list[str] = []

    class FakeApi:
        def approved_orders(self, platform: str, shop_name: str) -> list[ApprovedOrder]:
            events.append("get-approved")
            return [ApprovedOrder("O1", platform, shop_name)]

        def consume_callback(self, order_id: str, platform: str) -> None:
            events.append(f"callback:{order_id}")

        def submit(self, payload: dict[str, Any]) -> None:
            events.append(f"submit:{payload['thirdOrderCode']}")

    class TestFlow(DouyinPrescription):
        def _ensure_browser(self) -> None:
            events.append("open-page")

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
        "callbacks": 1,
        "submitted": 1,
        "failed": 0,
    }
    assert events == [
        "open-page",
        "get-approved",
        "review:O1",
        "callback:O1",
        "search-pending",
        "submit:O2",
    ]

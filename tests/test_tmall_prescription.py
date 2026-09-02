from __future__ import annotations

from typing import Any

import pytest
from selenium.common.exceptions import TimeoutException

from src.douyin_prescription.main import ApprovedOrder
from src.tmall_prescription.main import TmallPrescription


def complete_detail(order_id: str = "O2") -> dict[str, Any]:
    return {
        "prescription": {
            "orderId": order_id,
            "prescriptionNo": "P2",
            "prescriptionPic": ["https://example.com/p.jpg"],
            "drugInfos": [
                {
                    "productName": "螺内酯片",
                    "skuDetail": [{"value": "20mg*100片"}],
                    "skuNum": "2",
                    "useInfo": "每日一次",
                }
            ],
        },
        "consultationInfo": {
            "PatientInfo": {
                "PatientData": {"name": "张三", "gender": "男", "age": "53"}
            },
            "ConsultationInfo": {"DiseaseDetail": "高血压"},
        },
    }


def test_tmall_finishes_audit_callbacks_before_pending_collection(capsys) -> None:
    events: list[str] = []

    class FakeApi:
        def approved_orders(self, platform: str, shop_name: str):
            events.append(f"approved:{platform}:{shop_name}")
            return [ApprovedOrder("O1", platform, shop_name, audit_status=2)]

        def consume_callback(self, order_id: str, platform: str) -> None:
            events.append(f"callback:{order_id}:{platform}")

        def submit(self, payload: dict[str, Any]) -> None:
            events.append(f"submit:{payload['thirdOrderCode']}:{payload['platform']}")

    class TestFlow(TmallPrescription):
        def _ensure_browser(self) -> None:
            events.append("open")
            self.page_shop_name = "测试店铺"
            self.shop_name = self.page_shop_name
            self.shop_name_source = "页面"

        def search_and_review_order(self, order: ApprovedOrder):
            events.append(f"audit:{order.third_order_code}")
            return complete_detail(order.third_order_code)

        def iter_pending_details(self):
            events.append("pull-pending")
            yield complete_detail("O2")

        def _close_detail(self) -> None:
            pass

    flow = TestFlow({"shopName": "测试店铺", "platform": "tmall"}, api_client=FakeApi())

    assert flow.start() == {
        "approved": 1,
        "rejected": 0,
        "callbacks": 1,
        "submitted": 1,
        "failed": 0,
    }
    assert events == [
        "open",
        "approved:tmall:测试店铺",
        "audit:O1",
        "callback:O1:tmall",
        "pull-pending",
        "submit:O2:tmall",
    ]
    output = capsys.readouterr().out
    assert "[天猫处方] 当前店铺名称: 测试店铺; 来源=页面" in output
    assert "列表页已确认字段: 订单号、订单创建时间" in output
    assert "图片弹窗确认字段: 处方图片、通过、拒绝、取消" in output
    assert '"thirdOrderCode": "O1"' in output
    assert "approvedOrders 请求参数:" in output
    assert "platform=tmall, shopName=测试店铺, limit=1000" in output
    assert "[天猫处方] 处方采集数据:" in output
    assert "[天猫处方] submit 候选上报数据:" in output
    assert "[天猫处方] submit 正式上报数据:" in output
    assert '"platform": "tmall"' in output


def test_tmall_submits_collected_fields_without_missing_field_guard(capsys) -> None:
    submitted: list[dict[str, Any]] = []

    class FakeApi:
        def approved_orders(self, platform: str, shop_name: str):
            return []

        def submit(self, payload: dict[str, Any]) -> None:
            submitted.append(payload)

    class TestFlow(TmallPrescription):
        def _ensure_browser(self) -> None:
            self.page_shop_name = "页面店铺"
            self.shop_name = self.page_shop_name
            self.shop_name_source = "页面"

        def iter_pending_details(self):
            yield {
                "prescription": {
                    "orderId": "3316352055727005250",
                    "prescriptionNo": "",
                    "prescriptionPic": [],
                    "drugInfos": [
                        {
                            "productName": "民生 螺内酯片 20mg*100片/瓶",
                            "skuNum": "2",
                        }
                    ],
                    "auditStatus": "待审核",
                },
                "consultationInfo": {
                    "PatientInfo": {"PatientData": {}},
                    "ConsultationInfo": {},
                },
            }

        def _close_detail(self) -> None:
            pass

    result = TestFlow(
        {"shopName": "", "platform": "tmall"}, api_client=FakeApi()
    ).start()
    output = capsys.readouterr().out

    assert result["submitted"] == 1
    assert result["failed"] == 0
    assert submitted == [
        {
            "platform": "tmall",
            "productList": [
                {
                    "productSpecName": "民生 螺内酯片 20mg*100片/瓶",
                    "quantity": 2,
                }
            ],
                "shopName": "页面店铺",
                "thirdOrderCode": "3316352055727005250",
                "prescriptionCode": "3316352055727005250",
        }
    ]
    assert "当前店铺名称: 页面店铺; 来源=页面" in output
    assert '"thirdOrderCode": "3316352055727005250"' in output
    assert '"listStatus": "待审核"' in output
    assert "[天猫处方] submit 候选上报数据:" in output
    assert "[天猫处方] submit 正式上报数据:" in output
    assert '"shopName": "页面店铺"' in output
    assert "跳过正式上报" not in output


@pytest.mark.parametrize(
    ("audit_status", "expected_labels"),
    [(2, ("审核通过", "通过")), (6, ("驳回", "拒绝"))],
)
def test_tmall_review_action_follows_audit_status(
    audit_status: int, expected_labels: tuple[str, str]
) -> None:
    events: list[Any] = []

    class TestFlow(TmallPrescription):
        def search_order(self, order_id: str) -> None:
            events.append(("search", order_id))

        def _find_order_row(self, order_id: str):
            return {"orderId": order_id, "auditStatus": "待审核"}

        def _open_prescription(self, order_id: str) -> None:
            events.append(("open", order_id))

        def collect_detail(self, row_data: dict[str, str]):
            return complete_detail(row_data["orderId"])

        def _has_visible_button(self, labels):
            events.append(("visible", labels))
            return True

        def _click_dialog_button(self, labels):
            events.append(("action", labels))

        def _wait_audit_completed(self) -> None:
            events.append(("wait",))

    flow = TestFlow({"platform": "tmall"})
    detail = flow.search_and_review_order(
        ApprovedOrder("O1", "tmall", audit_status=audit_status)
    )

    assert detail == complete_detail("O1")
    assert ("visible", expected_labels) in events
    assert ("action", expected_labels) in events


def test_tmall_stops_before_api_calls_without_page_shop_name() -> None:
    class FakeApi:
        def approved_orders(self, platform: str, shop_name: str):
            raise AssertionError("shop guard must run before approvedOrders")

    class TestFlow(TmallPrescription):
        def _ensure_browser(self) -> None:
            self.page_shop_name = ""

    flow = TestFlow(
        {"shopName": "配置店铺", "platform": "tmall"}, api_client=FakeApi()
    )

    with pytest.raises(RuntimeError, match="未获取到店铺名称"):
        flow.start()


def test_tmall_reads_inline_detail_labels() -> None:
    class InlineContainer:
        text = "处方单编号：RX123 患者姓名：李四 性别：女 年龄：36 诊断：湿疹"

        def find_elements(self, by: str, value: str):
            return []

    container = InlineContainer()

    assert TmallPrescription._read_label_value(container, ("处方单编号",)) == "RX123"
    assert TmallPrescription._read_label_value(container, ("患者姓名",)) == "李四"
    assert TmallPrescription._read_label_value(container, ("年龄",)) == "36"


def test_tmall_pagination_does_not_hold_rerendered_elements() -> None:
    class FakeBrowser:
        def __init__(self) -> None:
            self.states = [
                {"page": "1", "hasNext": True, "disabled": False},
                {"page": "2", "hasNext": True, "disabled": False},
            ]

        def execute_script(self, script: str):
            if "next.click()" in script:
                return True
            return self.states.pop(0)

    flow = object.__new__(TmallPrescription)
    flow.browser = FakeBrowser()
    flow._random_wait = lambda: None

    assert flow._advance_page("1") is True


def test_tmall_row_product_fallback_preserves_two_products() -> None:
    row_data = {
        "orderId": "5127195099329020840",
        "productName": "商品一",
        "quantity": "1",
        "sku": "标准装",
        "products": '[{"productName":"商品一","quantity":"1","sku":"标准装"},'
        '{"productName":"商品二","quantity":"2","sku":"大包装"}]',
    }

    products = TmallPrescription._row_products_fallback(row_data)

    assert products == [
        {
            "productName": "商品一",
            "skuDetail": [{"value": "标准装"}],
            "skuNum": "1",
            "useInfo": "",
        },
        {
            "productName": "商品二",
            "skuDetail": [{"value": "大包装"}],
            "skuNum": "2",
            "useInfo": "",
        },
    ]


def test_tmall_collect_products_reads_all_table_rows() -> None:
    class Element:
        def __init__(self, text: str):
            self.text = text

    class Row:
        def __init__(self, values: list[str]):
            self.values = values

        def find_elements(self, by: str, value: str):
            return [Element(value) for value in self.values]

    class Table:
        def find_elements(self, by: str, value: str):
            if value == "thead th":
                return [Element("宝贝"), Element("数量"), Element("sku")]
            if value == "tbody tr":
                return [
                    Row(["商品一", "1", "标准装"]),
                    Row(["商品二", "2", "大包装"]),
                ]
            return []

    class Container:
        def find_elements(self, by: str, value: str):
            return [Table()] if value == "table" else []

    products = TmallPrescription._collect_products(Container())

    assert [item["productName"] for item in products] == ["商品一", "商品二"]
    assert [item["skuNum"] for item in products] == ["1", "2"]


def test_tmall_omits_fields_not_collected_from_image_only_dialog() -> None:
    flow = TmallPrescription({"shopName": "测试店铺", "platform": "tmall"})
    detail = {
        "prescription": {
            "orderId": "3316352055727005250",
            "prescriptionNo": "",
            "prescriptionPic": ["https://example.com/prescription.jpg"],
            "drugInfos": [
                {
                    "productName": "民生 螺内酯片 20mg*100片/瓶",
                    "skuNum": "2",
                }
            ],
        },
        "consultationInfo": {
            "PatientInfo": {"PatientData": {}},
            "ConsultationInfo": {},
        },
    }

    payload = flow._build_submit_payload(detail)

    assert "age" not in payload
    assert "gender" not in payload
    assert "patientName" not in payload
    assert "diagnosis" not in payload
    assert payload["prescriptionCode"] == "3316352055727005250"
    assert payload["shopName"] == "测试店铺"
    assert payload["prescriptionFile"] == "https://example.com/prescription.jpg"


def test_tmall_uses_third_order_code_when_prescription_code_is_missing() -> None:
    flow = TmallPrescription({"shopName": "测试店铺", "platform": "tmall"})
    detail = {
        "prescription": {
            "orderId": "5127637428226023246",
            "prescriptionNo": "",
            "prescriptionPic": ["https://example.com/prescription.jpg"],
            "drugInfos": [],
        },
        "consultationInfo": {},
    }

    payload = flow._build_submit_payload(detail)

    assert payload["thirdOrderCode"] == "5127637428226023246"
    assert payload["prescriptionCode"] == "5127637428226023246"


def test_tmall_image_only_dialog_selector_does_not_require_prescription_text() -> None:
    captured = []

    class FakeWait:
        def until(self, condition):
            return condition

    flow = object.__new__(TmallPrescription)
    flow.browser = object()

    import src.tmall_prescription.main as module

    original_wait = module.WebDriverWait
    original_visibility = module.EC.visibility_of_element_located
    module.WebDriverWait = lambda browser, timeout: FakeWait()
    module.EC.visibility_of_element_located = (
        lambda locator: captured.append(locator) or True
    )
    try:
        flow._detail_container()
    finally:
        module.WebDriverWait = original_wait
        module.EC.visibility_of_element_located = original_visibility

    _, locator = captured[0]
    assert 'contains(@class,"next-dialog")' in locator
    assert ".//img" in locator
    assert 'contains(normalize-space(),"处方")' not in locator


def test_tmall_reads_shop_name_from_workbench_header() -> None:
    class FakeElement:
        def __init__(self, text: str = "", title: str = "") -> None:
            self.text = text
            self.title = title

        def get_attribute(self, name: str) -> str:
            return self.title if name == "title" else ""

    class FakeBrowser:
        def find_elements(self, by: str, selector: str):
            if selector == ".drone-b2c-pc-shell-header__user-name-txt":
                return [FakeElement("方舟云康大药房旗舰店")]
            return []

    flow = object.__new__(TmallPrescription)
    flow.browser = FakeBrowser()

    assert flow._read_page_shop_name() == "方舟云康大药房旗舰店"


def test_tmall_reads_shop_name_from_header_avatar_title_fallback() -> None:
    class FakeElement:
        text = ""

        def get_attribute(self, name: str) -> str:
            return "方舟云康大药房旗舰店" if name == "title" else ""

    class FakeBrowser:
        def find_elements(self, by: str, selector: str):
            if selector == ".drone-b2c-pc-shell-header__user-faceimg[title]":
                return [FakeElement()]
            return []

    flow = object.__new__(TmallPrescription)
    flow.browser = FakeBrowser()

    assert flow._read_page_shop_name() == "方舟云康大药房旗舰店"


def test_tmall_profile_name_prefers_explicit_stable_name() -> None:
    assert (
        TmallPrescription._safe_profile_name(
            {"profileName": "tmall-main", "shopName": "changed"}
        )
        == "tmall-main"
    )
    assert TmallPrescription._safe_profile_name({"shopName": "changed"}) == "changed"
    assert TmallPrescription._safe_profile_name({}) == "default"


def test_tmall_platform_is_fixed_by_script_constant() -> None:
    flow = TmallPrescription({"platform": "douyin"})

    assert flow.platform == "tmall"


def test_tmall_browser_enables_cookie_and_session_persistence(monkeypatch) -> None:
    import src.tmall_prescription.main as module

    captured = {}

    class FakeBrowser:
        current_url = "https://myseller.taobao.com/home.htm/QnworkbenchHome/"
        calls = 0

        def get(self, url: str) -> None:
            captured["url"] = url
            self.calls += 1
            if self.calls > 1:
                self.current_url = url

        def find_elements(self, by: str, value: str):
            if by == "css selector" and "ShopInfo_name__" in value:
                return [type("Shop", (), {"text": "测试店铺"})()]
            if (by, value) == ("id", "orderId"):
                return [object()]
            if by == "xpath" and "button" in value:
                return [object()]
            return []

    def fake_undriver_detection(profile_name: str, **kwargs):
        captured["profile_name"] = profile_name
        captured.update(kwargs)
        return FakeBrowser()

    monkeypatch.setattr(module, "undriver_detection", fake_undriver_detection)
    monkeypatch.setattr(module, "Driver", lambda browser: browser)
    monkeypatch.setattr(TmallPrescription, "_random_wait", staticmethod(lambda: None))

    flow = TmallPrescription({"profileName": "main-account"})
    flow._ensure_browser()

    assert captured["profile_name"] == "tmall_prescription_main-account"
    assert captured["allow_third_party_cookies"] is True
    assert captured["restore_session"] is True
    assert captured["url"] == module.PAGE_URL
    assert flow.page_shop_name == "测试店铺"


def test_tmall_login_redirect_reopens_prescription_page(monkeypatch) -> None:
    import src.tmall_prescription.main as module

    class FakeBrowser:
        def __init__(self) -> None:
            self.current_url = "about:blank"
            self.urls: list[str] = []

        def get(self, url: str) -> None:
            self.urls.append(url)
            if len(self.urls) == 1:
                self.current_url = (
                    "https://myseller.taobao.com/home.htm/QnworkbenchHome/"
                )
            else:
                self.current_url = url

        def find_elements(self, by: str, value: str):
            if by == "css selector" and "ShopInfo_name__" in value:
                return [type("Shop", (), {"text": "测试店铺"})()]
            if self.current_url == module.PAGE_URL:
                if (by, value) == ("id", "orderId"):
                    return [object()]
                if by == "xpath" and "button" in value:
                    return [object()]
            return []

    browser = FakeBrowser()

    def fake_undriver_detection(profile_name: str, **kwargs):
        return browser

    monkeypatch.setattr(module, "undriver_detection", fake_undriver_detection)
    monkeypatch.setattr(module, "Driver", lambda browser: browser)
    monkeypatch.setattr(TmallPrescription, "_random_wait", staticmethod(lambda: None))

    flow = TmallPrescription({"profileName": "login-account"})
    flow._ensure_browser()

    assert browser.urls == [module.WORKBENCH_HOME_URL, module.PAGE_URL]
    assert flow.page_shop_name == "测试店铺"


def test_tmall_pending_status_accepts_preselected_hidden_combobox(monkeypatch) -> None:
    import src.tmall_prescription.main as module

    class HiddenInput:
        pass

    class FakeBrowser:
        def __init__(self) -> None:
            self.script_calls = []

        def find_element(self, by: str, value: str):
            assert (by, value) == ("id", "auditStatus")
            return HiddenInput()

        def execute_script(self, script: str, *args):
            self.script_calls.append((script, args))
            if "selectedText" in script:
                return {"selectedText": "待审核", "expanded": False}
            raise AssertionError("preselected status must not open the dropdown")

    class FakeWait:
        def __init__(self, browser, timeout: int) -> None:
            self.browser = browser

        def until(self, condition):
            return condition(self.browser)

    flow = object.__new__(TmallPrescription)
    flow.browser = FakeBrowser()
    flow._random_wait = lambda: None
    monkeypatch.setattr(module, "WebDriverWait", FakeWait)

    flow._select_pending_status()

    assert flow._stage == "审核状态已是待审核"
    assert len(flow.browser.script_calls) == 1


def test_tmall_pending_initialization_logs_stage_and_empty_timeout(capsys) -> None:
    class FakeApi:
        def approved_orders(self, platform: str, shop_name: str):
            return []

    class TestFlow(TmallPrescription):
        def _ensure_browser(self) -> None:
            self.page_shop_name = "方舟云康大药房旗舰店"
            self.shop_name = self.page_shop_name
            self.shop_name_source = "页面"

        def iter_pending_details(self):
            self._stage = "等待待审核列表刷新"
            raise TimeoutException()
            yield

        def _browser_diagnostics(self):
            return {
                "url": "https://alihealth.taobao.com/test",
                "orderInputExists": True,
                "auditStatusExists": True,
                "rowCount": 0,
            }

        def _close_detail(self) -> None:
            pass

    flow = TestFlow(
        {"shopName": "方舟云康大药房旗舰店", "platform": "tmall"},
        api_client=FakeApi(),
    )

    result = flow.start()
    output = capsys.readouterr().out

    assert result["failed"] == 1
    assert "待审核流程失败" in output
    assert "阶段=等待待审核列表刷新" in output
    assert "异常类型=TimeoutException" in output
    assert "异常信息=<空异常信息>" in output
    assert '"rowCount": 0' in output
    assert "Traceback (most recent call last)" in output

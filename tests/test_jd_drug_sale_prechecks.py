import pandas as pd

from src.jd_drug_sale import main as module


def test_jd_banned_precheck_can_be_disabled_while_price_check_runs(monkeypatch, tmp_path) -> None:
    events = []
    bot = module.JDDrug.__new__(module.JDDrug)
    bot.browser = type("Browser", (), {"get": lambda self, url: events.append(("get", url))})()
    bot.driver = type(
        "Driver", (), {"wait_for_element": lambda self, selector, timeout: True}
    )()
    bot.excel = tmp_path / "products.xlsx"
    bot.error_message = ""
    bot.max_spec_num = 1
    bot.banned_preflight = None
    bot.is_browser_alive = lambda: True
    bot.single_process = lambda row: events.append(("process", row["商品ID"])) or True

    frame = pd.DataFrame([{"商品ID": "12345", "结果": ""}])
    monkeypatch.setattr(module.base, "readFiles", lambda path: frame)
    preflight = type(
        "Preflight",
        (),
        {
            "shop_name": "shop",
            "check": lambda self, _code: (_ for _ in ()).throw(
                AssertionError("banned-product check must be disabled for this test")
            ),
        },
    )()
    price_checks = []
    monkeypatch.setattr(module, "make_preflight", lambda *a, **kw: preflight)
    monkeypatch.setattr(
        module,
        "check_one_product",
        lambda row, **kwargs: price_checks.append((row["商品ID"], kwargs)) or (True, ""),
    )
    monkeypatch.setattr(frame, "to_excel", lambda *a, **kw: None)

    assert module.JD_PRECHECKS_ENABLED is False
    bot.start()

    assert events[0] == ("get", "https://shop.jd.com/jdm/home/")
    assert events[1] == ("process", "12345")
    assert frame.at[0, "结果"] == "上传成功"
    assert bot.banned_preflight is preflight
    assert price_checks == [
        ("12345", {"platform": "jd", "shop_name": "shop", "channel_code": None})
    ]

import pytest

from src.douyin_sale import main as module


def test_main_intercepts_frozen_multiprocessing_children_before_starting_rpa(
    monkeypatch,
) -> None:
    events = []

    class FakeBot:
        browser = None

        def __init__(self) -> None:
            events.append("browser")

        def start(self) -> None:
            events.append("start")

    monkeypatch.setattr(
        module.multiprocessing, "freeze_support", lambda: events.append("freeze")
    )
    monkeypatch.setattr(module, "DyShelvesSelenium", FakeBot)

    module.main()

    assert events == ["freeze", "browser", "start"]


def test_main_does_not_start_rpa_when_freeze_support_handles_a_child(monkeypatch) -> None:
    def stop_child() -> None:
        raise SystemExit(0)

    monkeypatch.setattr(module.multiprocessing, "freeze_support", stop_child)
    monkeypatch.setattr(
        module,
        "DyShelvesSelenium",
        lambda: pytest.fail("multiprocessing child must not create an RPA browser"),
    )

    with pytest.raises(SystemExit):
        module.main()

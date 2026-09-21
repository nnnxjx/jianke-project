"""无浏览器联网的流程 smoke test。"""

from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import main


class FakeWait:
    def load_start(self) -> None:
        pass

    def __call__(self, _seconds: float) -> None:
        pass


class FakePage:
    def __init__(self) -> None:
        self.wait = FakeWait()
        self.url = None

    def get(self, url: str) -> None:
        self.url = url

    def run_js(self, _script: str, *, as_expr: bool = False):
        if not as_expr:
            return None
        return [
            {"name": "测试商品", "url": "https://www.jianke.com/product/1.html", "price": "￥9.90", "image": "", "text": "测试商品 ￥9.90"},
        ]


def test_run_extracts_products_without_starting_browser() -> None:
    result = main.run({"url": "https://www.jianke.com/", "limit": 20}, page=FakePage())
    assert result["status"] == "SUCCEEDED"
    assert result["count"] == 1
    assert result["products"][0]["url"].endswith("/product/1.html")


def test_output_schema_is_json_object() -> None:
    schema = json.loads((Path(__file__).parents[1] / "schemas/result.json").read_text(encoding="utf-8"))
    assert schema["type"] == "object"
    assert "products" in schema["required"]

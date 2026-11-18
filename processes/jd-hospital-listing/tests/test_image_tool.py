from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from modules.image_tool import FlowError, ImageTool


class _DummyRuntime:
    work = Path(".")

    def log(self, *args, **kwargs):
        pass


class _FakeResponse:
    def __init__(self, payload=None, content=b""):
        self._payload = payload
        self.content = content
        self.status_code = 200

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class _FakeSession:
    def __init__(self, payload=None, content=b""):
        self.payload = payload
        self.content = content
        self.headers = {}
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        return _FakeResponse(self.payload, self.content)


def _tool(payload=None, content=b"", **kwargs):
    tool = ImageTool(page=None, runtime=_DummyRuntime(), **kwargs)
    tool.session = _FakeSession(payload, content)
    return tool


def _white_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (10, 10), (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


API_PAYLOAD = {
    "mainData": {
        "product": {
            "productCode": 31411,
            "productName": "伊曲康唑胶囊(美扶)",
            "productImageUrl": "https://img.tianditao.com/a.jpg",
            "productImageList": [
                "https://img.tianditao.com/a.jpg",
                "https://img.tianditao.com/b.jpg",
            ],
        }
    }
}


def test_fetch_product_parses_api():
    tool = _tool(API_PAYLOAD)
    product = tool.fetch_product("31411")
    assert product["productImageUrl"] == "https://img.tianditao.com/a.jpg"
    assert tool.session.calls[0].endswith("/31411")


def test_main_image_url():
    tool = _tool(API_PAYLOAD)
    assert tool.main_image_url("31411") == "https://img.tianditao.com/a.jpg"


def test_detail_image_urls():
    tool = _tool(API_PAYLOAD)
    # detail_image_urls 会排除与主图相同的那张（a.jpg 即主图），故只剩 b.jpg
    assert tool.detail_image_urls("31411") == [
        "https://img.tianditao.com/b.jpg",
    ]


def test_prepare_returns_api_url_without_jfs_tool():
    tool = _tool(API_PAYLOAD)
    product = {"productId": "31411", "drugName": "x", "spec": ""}
    assert tool.prepare(product, Path(".")) == "https://img.tianditao.com/a.jpg"


def test_prepare_reuses_jfs():
    tool = _tool(API_PAYLOAD)
    product = {"productId": "31411", "jfs": "https://jfs.jd.com/abc", "drugName": "x", "spec": ""}
    assert tool.prepare(product, Path(".")) == "https://jfs.jd.com/abc"


def test_compose_template_creates_image(tmp_path):
    bg = tmp_path / "white.png"
    Image.new("RGB", (400, 400), (255, 255, 255)).save(bg)
    tool = _tool()
    out = tool.compose_template(str(bg), "美扶", "0.1g*14粒", tmp_path, "P123")
    assert Path(out).is_file()


class _FakeTab:
    url = ""

    def ele(self, *args, **kwargs):
        return None

    def frames(self):
        return []


class _FakePage:
    def new_tab(self, url):
        return _FakeTab()


def test_prepare_ignores_jfs_tool_and_returns_api_url():
    # 配置了 jfs_tool_url 也不再走羚珑：默认仍返回接口主图 URL（本地套模板由 compose_local 负责）
    tool = _tool(API_PAYLOAD, jfs_tool_url="http://tool")
    product = {"productId": "31411", "drugName": "x", "spec": ""}
    assert tool.prepare(product, Path(".")) == "https://img.tianditao.com/a.jpg"


def test_compose_local_names_file_by_product_id(tmp_path, monkeypatch):
    # compose_local 把主图保存为 {productId}.png：以商品ID命名，天然唯一且与商品绑定
    import modules.poster as poster_mod

    captured = {}

    def fake_compose(data, out):
        captured["out"] = Path(out)
        Path(out).write_bytes(b"")
        return str(out)

    monkeypatch.setattr(poster_mod, "compose_poster", fake_compose)
    monkeypatch.setattr(ImageTool, "download", lambda self, url, path: str(path))
    monkeypatch.setattr(ImageTool, "main_image_url", lambda self, pid: "https://x/y.jpg")

    tool = _tool(API_PAYLOAD)
    product = {"productId": "31411", "drugName": "美扶", "spec": "0.1g*14粒", "whiteBgPath": ""}
    out = tool.compose_local(product, tmp_path)
    assert Path(out).name == "31411.png"
    assert captured["out"].name == "31411.png"

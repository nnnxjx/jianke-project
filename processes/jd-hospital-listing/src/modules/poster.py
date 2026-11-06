"""本地主图模板：用 Chromium 渲染 HTML 模板并截 .poster 元素 → 精确 800×800 PNG。

不依赖 WeasyPrint / GTK / Pillow 裁切；只依赖 DrissionPage（项目已有）与 jinja2。
直接对 800×800 的 .poster 元素截图，天然无空白、无需 @page 或裁切兜底。

预览用法:
    python -m src.modules.poster \
        --drug "美扶 伊曲康唑胶囊 0.1g*14粒" \
        --img tests/html/drug.jpg --out preview_poster.png

批量: 调用 compose_poster(data, out_png)
"""
from __future__ import annotations

import argparse
import base64
import os
import sys
import tempfile
from pathlib import Path

from jinja2 import Template
from DrissionPage import ChromiumPage, ChromiumOptions

from .catalog import FlowError

def _template_path() -> Path:
    """定位海报 HTML 模板。

    冻结态(EXE)下 __file__ 在临时解压目录(AppData\\Local\\Temp\\_MEI...)，
    不能依赖它找模板；改为优先从 EXE 所在目录的 templates/ 取，便于随包分发与修改。
    dev 态回退到模块同目录；若 spec 已把模板打进包(_MEI/modules)，最后兜底也能命中。
    """
    if getattr(sys, "frozen", False):
        base = Path(os.path.dirname(sys.executable))
    else:
        base = Path(__file__).resolve().parent
    cands = [
        base / "templates" / "poster_template.html",
        base / "poster_template.html",
        Path(__file__).resolve().parent / "poster_template.html",
    ]
    for c in cands:
        if c.is_file():
            return c
    raise FlowError("POSTER_TEMPLATE_MISSING",
                    "找不到海报模板 poster_template.html，请放到 EXE 旁 templates/ 目录")


def _load_template() -> Template:
    return Template(_template_path().read_text(encoding="utf-8"))


def _image_data_uri(path) -> str:
    p = Path(path)
    if not p.exists():
        raise FlowError("IMAGE_INVALID", f"商品主图不存在: {p}")
    mime = {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".webp": "image/webp",
    }.get(p.suffix.lower(), "image/jpeg")
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def render_html(data: dict) -> str:
    """把 data 渲染成完整 HTML 字符串（图片以 data URI 内嵌，避免路径问题）。

    模板中只有 drug_name / drug_img 两个动态位，其余文案已写死在模板里。
    """
    return _load_template().render(
        drug_name=data["drug_name"],
        drug_img=_image_data_uri(data["drug_img"]),
    )


def compose_poster(data: dict, out_png, browser: "ChromiumPage | None" = None,
                  close: bool = True) -> str:
    """渲染并截 .poster → 保存为 out_png(精确 800×800)。返回绝对路径。

    browser 可传入已打开的 ChromiumPage 复用；不传则内部新建并在结束时关闭。
    """
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)

    html_str = render_html(data)
    tmp = Path(tempfile.gettempdir()) / f"_poster_{abs(hash(html_str))}.html"
    tmp.write_text(html_str, encoding="utf-8")

    own = browser is None
    if browser is None:
        # 每次用全新无头浏览器 + 独立用户目录，避免连到僵死进程或端口冲突；
        # 固定窗口尺寸确保 .poster 完整落在视口内，元素截图不超时。
        co = (ChromiumOptions()
              .headless(True)
              .set_user_data_path(str(Path(tempfile.gettempdir()) / f"_poster_ua_{os.getpid()}"))
              .set_argument("--window-size", "1000,1000"))
        page = ChromiumPage(co)
    else:
        page = browser
    try:
        page.get(tmp.resolve().as_uri())
        page.wait.load_start()
        ele = page.ele(".poster")
        ele.get_screenshot(str(out_png))
    except Exception as exc:
        raise FlowError("POSTER_RENDER_FAIL", f"海报渲染失败: {exc}") from exc
    finally:
        if own and close:
            page.quit()
        tmp.unlink(missing_ok=True)
    return str(out_png.resolve())


def _main():
    ap = argparse.ArgumentParser(description="本地合成京东主图（Chromium 渲染预览）")
    ap.add_argument("--drug", required=True, help="药品名称+规格")
    ap.add_argument("--img", required=True, help="商品白底主图路径")
    ap.add_argument("--out", default="preview_poster.png")
    args = ap.parse_args()

    data = {
        "drug_name": args.drug,
        "drug_img": args.img,
    }
    out = compose_poster(data, args.out)
    print("已生成预览主图:", out)


if __name__ == "__main__":
    _main()
# -*- coding: utf-8 -*-

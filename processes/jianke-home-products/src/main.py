"""抓取健客首页商品信息的 RPA 入口。

运行时由桌面 Agent 注入 RPA_INPUT_FILE、RPA_OUTPUT_FILE 和可选的
RPA_BROWSER_SPEC_FILE。浏览器控制统一通过 DrissionPage 完成。
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from DrissionPage import ChromiumOptions, ChromiumPage


DEFAULT_URL = "https://www.jianke.com/"
DEFAULT_LIMIT = 20


def _read_inputs() -> dict[str, Any]:
    path = os.getenv("RPA_INPUT_FILE")
    if not path:
        return {}
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("输入参数必须是 JSON 对象")
    return value


def _browser_page() -> ChromiumPage:
    spec_path = os.getenv("RPA_BROWSER_SPEC_FILE")
    options = ChromiumOptions()
    if spec_path and Path(spec_path).exists():
        spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
        endpoint = str(spec.get("cdpEndpoint", "")).strip()
        if endpoint:
            options.set_address(endpoint)
    return ChromiumPage(addr_or_opts=options)


def _extract_products(page: ChromiumPage, limit: int) -> list[dict[str, str]]:
    # The product floors are loaded on scroll. Walk the page before reading
    # the DOM so the result contains real product cards rather than search tags.
    for offset in range(600, 9000, 600):
        page.run_js(f"window.scrollTo(0, {offset})")
        page.wait(0.2)
    script = """
    (() => {
      const seen = new Set();
      const products = [];
      for (const anchor of document.querySelectorAll('a[href*="/product/"]')) {
        const href = anchor.href;
        if (!href || seen.has(href)) continue;
        const image = anchor.querySelector('img');
        const imageUrl = image && (image.currentSrc || image.src || image.getAttribute('data-src') || image.getAttribute('lazy-src') || '');
        const rawName = (anchor.getAttribute('title') || (image && image.getAttribute('alt')) || anchor.textContent || '').trim();
        const name = rawName.split(/\\n+/).map(value => value.trim()).find(Boolean) || '';
        if (!name || !imageUrl) continue;
        seen.add(href);
        const card = anchor.closest('li, [class*="product"], [class*="goods"]') || anchor.parentElement;
        const price = card && card.querySelector('[class*="price"], .p-price, .price');
        products.push({
          name,
          url: href,
          price: price ? price.textContent.trim() : '',
          image: imageUrl,
          text: card ? card.textContent.trim().replace(/\\s+/g, ' ').slice(0, 500) : anchor.textContent.trim()
        });
        if (products.length >= %d) break;
      }
      return products;
    })()
    """ % limit
    values = page.run_js(script, as_expr=True)
    if not isinstance(values, list):
        return []
    products: list[dict[str, str]] = []
    for value in values[:limit]:
        if not isinstance(value, dict):
            continue
        products.append(
            {
                "name": str(value.get("name", "")).strip(),
                "url": urljoin(DEFAULT_URL, str(value.get("url", "")).strip()),
                "price": str(value.get("price", "")).strip(),
                "image": urljoin(DEFAULT_URL, str(value.get("image", "")).strip()) if value.get("image") else "",
                "text": str(value.get("text", "")).strip(),
            }
        )
    return products


def run(inputs: dict[str, Any] | None = None, page: ChromiumPage | None = None) -> dict[str, Any]:
    inputs = inputs or {}
    url = str(inputs.get("url") or DEFAULT_URL).strip()
    limit = min(max(int(inputs.get("limit", DEFAULT_LIMIT)), 1), DEFAULT_LIMIT)
    own_page = page is None
    browser = page or _browser_page()
    try:
        browser.get(url)
        browser.wait.load_start()
        products = _extract_products(browser, limit)
        return {
            "status": "SUCCEEDED",
            "url": url,
            "count": len(products),
            "products": products,
            "fetchedAt": datetime.now(timezone.utc).isoformat(),
        }
    finally:
        if own_page:
            browser.quit()


def _write_output(value: dict[str, Any]) -> None:
    path = os.getenv("RPA_OUTPUT_FILE")
    if not path:
        print(json.dumps(value, ensure_ascii=False, indent=2))
        return
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(destination)


def main() -> int:
    try:
        result = run(_read_inputs())
    except Exception as exc:
        result = {
            "status": "FAILED",
            "url": DEFAULT_URL,
            "count": 0,
            "products": [],
            "error": f"{type(exc).__name__}: {exc}",
            "fetchedAt": datetime.now(timezone.utc).isoformat(),
        }
        _write_output(result)
        return 1
    _write_output(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

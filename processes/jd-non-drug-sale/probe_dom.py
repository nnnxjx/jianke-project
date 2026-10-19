# -*- coding: utf-8 -*-
"""侦查脚本：dump 京东商品编辑页 DOM，并自动统计「必填标记」的候选写法。

在写正式的字段采集脚本前，先跑一次这个，确认京东到底用什么 DOM 特征
标注必填项（红星 class？aria-required？文字 *？）。不同类目的表单容器
class 可能不同，所以这一步不能跳过。

用法：
    python probe_dom.py
按提示在浏览器里手动选好类目、进入商品编辑页，然后回车导出。

产物（probe/ 目录）：
    edit-page.html   编辑页完整 HTML
    edit-page.txt    编辑页纯文本（快速浏览字段清单）
    markers.json     自动统计出的必填标记候选 + 命中次数 + 样例
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "src"))

from rpa_sdk import browser  # noqa: E402

CATEGORY_URL = "https://wares-jdm.jd.com/ware/categorySelectNew?source=1"
OUT_DIR = HERE / "probe"

BROWSER_CONFIG = {
    "type": "sincerely",
    "executablePath": r"C:\Users\hwj\AppData\Local\Chromium\Application\chrome.exe",
    "profileDir": r"D:\rpa-work\browser-profiles\jd-shop-01",
    "headless": False,
    "keepOpen": True,
}

# 统计页面上可能代表「必填」的 DOM 特征，各给出命中数与样例
# 注意：DrissionPage 的 run_js 期望「函数体 + return」，不是箭头函数表达式
MARKER_PROBE_JS = """
const root = document.querySelector('.content-box') || document.body;
const specs = [
  ['class 含 required',      '[class*="required"]'],
  ['class 含 is-required',   '[class*="is-required"]'],
  ['class 含 must',          '[class*="must"]'],
  ['class 含 star',          '[class*="star"]'],
  ['aria-required="true"',   '[aria-required="true"]'],
  ['HTML required 属性',     '[required]'],
  ['class 含 rcd-form-item--required', '[class*="form-item"][class*="required"]'],
];
const markers = [];
for (const [name, sel] of specs) {
  const els = [...root.querySelectorAll(sel)];
  markers.push({
    marker: name,
    count: els.length,
    samples: els.slice(0, 3).map(e => e.outerHTML.slice(0, 300)),
  });
}
// 文本恰好是 * 的叶子元素（最常见的红星写法）
const stars = [...root.querySelectorAll('*')].filter(
  e => e.children.length === 0 && e.textContent.trim() === '*');
markers.push({
  marker: '文本为 * 的叶子元素',
  count: stars.length,
  samples: stars.slice(0, 3).map(e => e.outerHTML.slice(0, 300)),
});

// 编辑页里所有可见的字段标签（带 * 的原样保留，方便人工核对）
const labels = [...root.querySelectorAll('label, [class*="label"], [title]')]
  .map(e => (e.getAttribute('title') || e.textContent || '').replace(/\\s+/g, ' ').trim())
  .filter(t => t && t.length <= 40);
const uniqueLabels = [...new Set(labels)];

return {
  url: location.href,
  title: document.title,
  contentBoxFound: !!document.querySelector('.content-box'),
  markers: markers,
  labels: uniqueLabels.slice(0, 200),
  labelCount: uniqueLabels.length,
};
"""


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with browser.open(BROWSER_CONFIG) as session:
        page = session.page
        page.get(CATEGORY_URL)
        print("=" * 78)
        print("类目选择页已打开。")
        print("请手动操作：")
        print("  1. 如需切换，先点「普通发品」标签")
        print("  2. 选一个类目，例如 医疗保健 > 保健器械 > 养生器械")
        print("  3. 点「下一步」进入商品编辑页，等页面完全加载")
        print("=" * 78)
        input("进入商品编辑页后，按回车导出 DOM ...")

        html = page.html
        (OUT_DIR / "edit-page.html").write_text(html, encoding="utf-8")

        box = page.ele(".content-box")
        (OUT_DIR / "edit-page.txt").write_text(
            box.text if box else "(未找到 .content-box)", encoding="utf-8")

        data = page.run_js(MARKER_PROBE_JS)
        if not data:
            raise SystemExit(
                "页面脚本未返回结果。请确认当前停在「商品编辑页」"
                "（而不是类目选择页或登录页），然后重跑。")
        (OUT_DIR / "markers.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

        print(f"\n已导出到 {OUT_DIR}")
        print(f"  edit-page.html   {len(html)} 字符")
        print(f"  edit-page.txt    {data['labelCount']} 个标签")
        print(f"  markers.json")
        print(f"\n页面: {data['url']}")
        print(f".content-box 存在: {data['contentBoxFound']}")
        print("\n必填标记候选统计（count>0 的才是有效特征）：")
        for m in data["markers"]:
            flag = "  <== 可用" if m["count"] else ""
            print(f"  {m['count']:>4}  {m['marker']}{flag}")
            if m["count"]:
                print(f"        样例: {m['samples'][0][:180]}")
        print("\n字段标签（前 40 个，* 原样保留）：")
        for label in data["labels"][:40]:
            print(f"  - {label}")


if __name__ == "__main__":
    main()

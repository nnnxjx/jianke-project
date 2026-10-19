"""快手发品页结构侦查：手动导航到发品页，脚本打印 DOM 结构。

用法：
    python probe_dom.py

流程：打开快手商家后台 -> 手动登录并点进「发布商品」页、选好一个类目
      -> 回车 -> 打印结构。
目的：拿到类目选择、表单项、下拉控件的真实选择器，为正式采集脚本铺路。
"""
import json
import os
import time
from contextlib import contextmanager

from rpa_sdk import browser

LOCK_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "probe", ".probe.lock")


@contextmanager
def single_instance(lock_path):
    """进程级单例锁：防止同一脚本被重复启动。

    为什么需要：browser.open 的 profile 锁只保证「一个浏览器」，
    但两个采集进程可以各用不同 profile 却写同一个 JSON，
    而 flush_json 是全量重写——后写的会把先采的覆盖掉，静默丢数据。
    这里在数据文件层面再挡一道。
    """
    os.makedirs(os.path.dirname(lock_path), exist_ok=True)
    stream = open(lock_path, "a+b")
    stream.seek(0, 2)
    if stream.tell() == 0:
        stream.write(b"0")
        stream.flush()
    stream.seek(0)
    acquired = False
    try:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except OSError as exc:
            raise SystemExit(
                f"另一个采集/侦查进程正在运行，请先关闭它。\n"
                f"（若确认没有，删除 {lock_path} 后重试）") from exc
        yield
    finally:
        if acquired:
            stream.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_UN)
        stream.close()


BROWSER_CONFIG = {
    "type": "sincerely",
    "executablePath": r"C:\Users\hwj\AppData\Local\Chromium\Application\chrome.exe",
    # 独立 profile：与京东/天猫的 cookie 完全隔离，互不影响
    "profileDir": r"D:\rpa-work\browser-profiles\ks-shop-01",
    "headless": False,
    "keepOpen": True,
}

# 快手商家后台；如果你知道发品页直链，直接改成那个
HOME = "https://sfz.kwaixiaodian.com/"

PROBE_JS = """
return {
  url: location.href,
  title: document.title,
  // 可能是类目选择/表单/下拉的容器
  containers: [...document.querySelectorAll(
    '[class*="categor"],[class*="form"],[class*="select"],[class*="sku"],'
    + '[class*="publish"],[class*="goods"],[class*="attr"],[id*="form"],[id*="categor"]')]
    .slice(0, 50).map(n => ({
      tag: n.tagName.toLowerCase(),
      cls: (n.className || '').toString().slice(0, 100),
      id: n.id || '',
      children: n.children.length,
      text: (n.textContent || '').trim().slice(0, 40),
    })),
  // 所有控件：区分原生 select / input / 自定义
  controls: [...document.querySelectorAll('input,select,textarea')]
    .slice(0, 60).map(n => ({
      tag: n.tagName.toLowerCase(),
      type: n.type || '',
      cls: (n.className || '').toString().slice(0, 70),
      placeholder: n.placeholder || '',
      name: n.name || '',
      ariaHaspopup: n.getAttribute('aria-haspopup') || '',
      readOnly: n.readOnly === true,
    })),
  // 疑似下拉的自定义组件
  fakeSelects: [...document.querySelectorAll(
    '[class*="select"],[class*="picker"],[class*="dropdown"],[role="combobox"]')]
    .slice(0, 50).map(n => ({
      tag: n.tagName.toLowerCase(),
      cls: (n.className || '').toString().slice(0, 100),
      text: (n.textContent || '').trim().slice(0, 40),
    })),
  // 原生 select 的选项（若快手用原生 select，采集会非常简单）
  nativeSelects: [...document.querySelectorAll('select')].slice(0, 20).map(s => ({
    cls: (s.className || '').toString().slice(0, 70),
    options: [...s.options].slice(0, 30).map(o => (o.textContent || '').trim()),
  })),
};
"""


def main():
    with browser.open(BROWSER_CONFIG) as session:
        page = session.page
        page.get(HOME)
        page.wait.load_start()
        time.sleep(2)
        print(f"[侦查] 后台首页 URL: {page.url}")
        print(f"[侦查] 标题: {page.title}")

        # 登录/跳转中 run_js 可能失败（页面正在导航），包一层不影响主流程
        try:
            links = page.run_js("""
return [...document.querySelectorAll('a')]
  .map(a => ({text: (a.textContent || '').trim().slice(0, 24), href: a.href}))
  .filter(x => /发布|商品|类目|上架|新增/.test(x.text)
              && x.href && x.href.startsWith('http'))
  .slice(0, 40);
""") or []
        except Exception as exc:  # noqa: BLE001
            print(f"[侦查] 链接获取失败（页面可能在跳转，不影响）: {exc}")
            links = []
        print("[侦查] 可能的发品入口:")
        print(json.dumps(links, ensure_ascii=False, indent=2))

        # 这一步是无限等待：登录、扫码、二次验证要多久都行，
        # 脚本会一直停在这里，直到你按回车。
        input("\n" + "=" * 60 +
              "\n>>> 请在浏览器里完成：1) 登录  2) 进入「发布商品」页  3) 选好一个类目"
              "\n>>> 没有时间限制，准备好后回到这里按回车继续..."
              "\n" + "=" * 60 + "\n")

        info = page.run_js(PROBE_JS)
        print("[侦查] 发品页结构:")
        print(json.dumps(info, ensure_ascii=False, indent=2))
        print("\n[侦查] 把上面输出发我，我来定采集脚本的选择器")


if __name__ == "__main__":
    with single_instance(LOCK_PATH):
        main()

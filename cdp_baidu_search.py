#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
简易 CDP 浏览器自动化脚本
功能：打开百度 → 输入 "codex" → 点击搜索
依赖：pip install websocket-client requests
"""

import json
import time
import subprocess
import sys
import os
import signal
import atexit

import requests
import websocket

# ==================== 配置 ====================
DEBUG_PORT = 9222
TARGET_URL = "https://www.baidu.com"
KEYWORD = "codex"
CHROME_PATH = None  # 自动检测，或手动指定如："/usr/bin/google-chrome"

# ==================== 自动查找 Chrome ====================
def find_chrome():
    """尝试在不同系统上找到 Chrome/Chromium 可执行文件"""
    candidates = {
        "darwin": [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ],
        "linux": [
            "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"
        ],
        "win32": [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        ],
    }
    plat = sys.platform
    if plat.startswith("win"):
        plat = "win32"
    elif plat.startswith("linux"):
        plat = "linux"

    for path in candidates.get(plat, []):
        if os.path.exists(path) or subprocess.run(["which", path], capture_output=True).returncode == 0:
            return path
    return None

# ==================== 启动 Chrome ====================
def launch_chrome(chrome_path):
    """启动 Chrome 并开启远程调试端口"""
    user_data_dir = os.path.join(os.path.expanduser("~"), ".cdp_automation_profile")
    os.makedirs(user_data_dir, exist_ok=True)

    cmd = [
        chrome_path,
        f"--remote-debugging-port={DEBUG_PORT}",
        "--remote-allow-origins=*",
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-default-apps",
        "--disable-popup-blocking",
        "--disable-blink-features=AutomationControlled",  # 尝试隐藏自动化特征
    ]

    print(f"[启动] 正在启动 Chrome，调试端口: {DEBUG_PORT}")
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # 确保退出时关闭 Chrome
    def cleanup():
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except:
            proc.kill()
    atexit.register(cleanup)

    # 等待 Chrome 就绪
    for i in range(30):
        try:
            resp = requests.get(f"http://127.0.0.1:{DEBUG_PORT}/json/version", timeout=1)
            if resp.status_code == 200:
                print(f"[就绪] Chrome 已启动，WebSocket URL: {resp.json().get('webSocketDebuggerUrl', 'N/A')}")
                return proc
        except:
            pass
        time.sleep(0.5)
    raise RuntimeError("Chrome 启动超时")

# ==================== CDP 客户端 ====================
class CDPClient:
    def __init__(self, ws_url):
        self.ws_url = ws_url
        self.ws = None
        self.msg_id = 0
        self.pending = {}  # 等待响应的 Future
        self.event_handlers = {}

    def connect(self):
        print(f"[连接] 正在连接 CDP: {self.ws_url}")
        self.ws = websocket.create_connection(self.ws_url, timeout=10)
        # 启动后台线程持续读取消息
        import threading
        self.reader_thread = threading.Thread(target=self._read_loop, daemon=True)
        self.reader_thread.start()
        print("[连接] CDP WebSocket 已建立")

    def _read_loop(self):
        """后台线程：持续读取 WebSocket 消息"""
        while True:
            try:
                msg = self.ws.recv()
                data = json.loads(msg)
                if "id" in data:
                    # 是对命令的响应
                    future = self.pending.pop(data["id"], None)
                    if future:
                        future["result"] = data.get("result")
                        future["error"] = data.get("error")
                        future["done"] = True
                else:
                    # 是事件推送
                    method = data.get("method", "")
                    for handler in self.event_handlers.get(method, []):
                        try:
                            handler(data.get("params", {}))
                        except Exception as e:
                            print(f"[事件错误] {e}")
            except Exception as e:
                print(f"[读取错误] {e}")
                break

    def send(self, method, params=None, timeout=10):
        """发送 CDP 命令并等待响应"""
        self.msg_id += 1
        msg = {"id": self.msg_id, "method": method, "params": params or {}}
        future = {"done": False, "result": None, "error": None}
        self.pending[self.msg_id] = future
        self.ws.send(json.dumps(msg))

        # 等待响应
        start = time.time()
        while not future["done"]:
            if time.time() - start > timeout:
                self.pending.pop(self.msg_id, None)
                raise TimeoutError(f"CDP 命令超时: {method}")
            time.sleep(0.05)

        if future["error"]:
            raise RuntimeError(f"CDP 错误 [{method}]: {future['error']}")
        return future["result"]

    def on(self, event, handler):
        """订阅 CDP 事件"""
        self.event_handlers.setdefault(event, []).append(handler)

    def close(self):
        if self.ws:
            self.ws.close()

# ==================== 主流程 ====================
def main():
    # 1. 查找 Chrome
    chrome_path = CHROME_PATH or find_chrome()
    if not chrome_path:
        print("[错误] 未找到 Chrome/Chromium，请手动设置 CHROME_PATH")
        sys.exit(1)
    print(f"[信息] 使用浏览器: {chrome_path}")

    # 2. 启动 Chrome
    chrome_proc = launch_chrome(chrome_path)

    # 3. 获取 WebSocket 调试地址
    resp = requests.get(f"http://127.0.0.1:{DEBUG_PORT}/json/list").json()
    # 找已打开的页面，或新建一个
    ws_url = None
    for page in resp:
        if page.get("type") == "page" and page.get("url") in ("about:blank", "chrome://newtab/"):
            ws_url = page["webSocketDebuggerUrl"]
            break
    if not ws_url:
        # 没有空白页，用第一个页面
        ws_url = resp[0]["webSocketDebuggerUrl"]

    # 4. 连接 CDP
    cdp = CDPClient(ws_url)
    cdp.connect()

    try:
        # 5. 启用必要的 Domain
        print("[启用] Runtime / Page / DOM / Input")
        cdp.send("Runtime.enable")
        cdp.send("Page.enable")
        cdp.send("DOM.enable")

        # 6. 导航到百度
        print(f"[导航] 正在打开 {TARGET_URL}")
        cdp.send("Page.navigate", {"url": TARGET_URL})

        # 7. 等待页面加载完成
        loaded = {"done": False}
        def on_load(params):
            loaded["done"] = True
        cdp.on("Page.loadEventFired", on_load)

        print("[等待] 等待页面加载...")
        for _ in range(60):  # 最多等30秒
            if loaded["done"]:
                break
            time.sleep(0.5)
        if not loaded["done"]:
            print("[警告] 页面加载超时，继续执行")
        time.sleep(1)  # 额外等待 JS 初始化

        # 8. 获取搜索框并输入关键词
        print(f"[输入] 正在搜索框输入: {KEYWORD}")
        # 通过 Runtime.evaluate 执行 JS 定位并输入
        # 百度首页搜索框 id 通常是 "kw"
        input_script = """
            (function() {
                var input = document.querySelector('#kw');
                if (!input) input = document.querySelector('input[name="wd"]');
                if (!input) input = document.querySelector('input[type="text"]');
                if (input) {
                    input.focus();
                    input.value = 'codex';
                    input.dispatchEvent(new Event('input', { bubbles: true }));
                    input.dispatchEvent(new Event('change', { bubbles: true }));
                    return {success: true, element: !!input};
                }
                return {success: false, error: '未找到搜索框'};
            })()
        """
        result = cdp.send("Runtime.evaluate", {
            "expression": input_script,
            "returnByValue": True,
            "awaitPromise": True
        })
        print(f"[结果] 输入操作: {result}")

        time.sleep(0.5)

        # 9. 点击搜索按钮
        print("[点击] 正在点击搜索按钮")
        click_script = """
            (function() {
                var btn = document.querySelector('#su');
                if (!btn) btn = document.querySelector('input[type="submit"]');
                if (!btn) btn = document.querySelector('button[type="submit"]');
                if (btn) {
                    btn.click();
                    return {success: true};
                }
                // 如果找不到按钮，尝试按回车
                var input = document.querySelector('#kw');
                if (input) {
                    var e = new KeyboardEvent('keydown', {key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true});
                    input.dispatchEvent(e);
                    return {success: true, method: 'enter'};
                }
                return {success: false, error: '未找到搜索按钮'};
            })()
        """
        result = cdp.send("Runtime.evaluate", {
            "expression": click_script,
            "returnByValue": True,
            "awaitPromise": True
        })
        print(f"[结果] 点击操作: {result}")

        # 10. 等待搜索结果加载
        print("[等待] 等待搜索结果页面...")
        time.sleep(3)

        # 可选：截图保存
        screenshot = cdp.send("Page.captureScreenshot", {"format": "png"})
        img_data = screenshot.get("data", "")
        if img_data:
            import base64
            with open("baidu_search_result.png", "wb") as f:
                f.write(base64.b64decode(img_data))
            print("[截图] 已保存: baidu_search_result.png")

        print("[完成] 自动化流程结束")

    finally:
        cdp.close()
        # Chrome 会在 atexit 时自动关闭
        print("[清理] 关闭连接")

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[退出] 用户中断")
    except Exception as e:
        print(f"[错误] {e}")
        import traceback
        traceback.print_exc()

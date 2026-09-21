"""Manual integration check against an isolated real Chromium and local HTTP server."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import time

from rpa_sdk import browser


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"<!doctype html><title>SDK local test</title>")

    def log_message(self, *args):
        pass


def run():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory(prefix="rpa-sdk-browser-") as temp:
            config = {"profileDir": str(Path(temp) / "profile"), "headless": True, "keepOpen": False}
            url = f"http://127.0.0.1:{server.server_port}/"
            with browser.open(config) as session:
                session.page.get(url)
                session.page.run_js("localStorage.setItem('sdk-proof', 'persistent')")
                assert browser._in_use(Path(config["profileDir"]).resolve())
            with browser.open({**config, "keepOpen": True}) as session:
                session.page.get(url)
                assert session.page.run_js("return localStorage.getItem('sdk-proof')") == "persistent"
                try:
                    with browser.open(config):
                        raise AssertionError("occupied profile was accepted")
                except browser.BrowserError as exc:
                    assert exc.code == "BROWSER_PROFILE_BUSY"
                session.close()
            print("SDK_BROWSER: PASS; local launch, persistent profile, keepOpen, occupied-profile rejection, cleanup")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


if __name__ == "__main__":
    run()

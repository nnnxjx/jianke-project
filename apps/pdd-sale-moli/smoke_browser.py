"""Exercise real Moli locally, without merchant credentials or product writes."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from common.utils.moli import create_moli_browser
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait


PAGE = b'''<!doctype html><html><head><title>Moli PDD smoke</title></head><body>
<input id="name"><button onclick="document.querySelector('#value').textContent=document.querySelector('#name').value">Apply</button>
<div id="value"></div><input type="file" id="file"><div id="uploaded"></div>
<script>document.querySelector('#file').addEventListener('change', async event => {
  const form = new FormData(); form.append('file', event.target.files[0]);
  const result = await fetch('/upload', {method:'POST', body:form});
  document.querySelector('#uploaded').textContent=await result.text();
});</script></body></html>'''


def main():
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(PAGE)

        def do_POST(self):
            received.append(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"uploaded")

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    browser = None
    try:
        browser = create_moli_browser()
        if browser.capabilities.get("browserName") != "moli":
            raise AssertionError("Browser kernel is not Moli")
        browser.get(f"http://127.0.0.1:{server.server_port}/")
        assert browser.title == "Moli PDD smoke"
        browser.find_element(By.XPATH, '//input[@id="name"]').send_keys("pdd-moli")
        browser.find_element(By.XPATH, '//button').click()
        assert browser.find_element(By.ID, "value").text == "pdd-moli"
        assert browser.execute_script("return document.querySelector('#name').value") == "pdd-moli"
        with TemporaryDirectory(prefix="pdd-moli-smoke-") as temporary:
            sample = Path(temporary) / "sample.txt"
            sample.write_text("pdd-moli-file-content", encoding="utf-8")
            browser.find_element(By.ID, "file").send_keys(str(sample.resolve()))
            WebDriverWait(browser, 10).until(
                lambda driver: driver.find_element(By.ID, "uploaded").text == "uploaded"
            )
        assert any(b"pdd-moli-file-content" in body and b"sample.txt" in body for body in received)
        process = browser.moli_service.process
        browser.quit()
        assert process.poll() is not None
        browser.quit()  # the flow destructor may call quit a second time
        print("PASS: Moli WebDriver, XPath, JavaScript, input, click, multipart upload, process cleanup")
        return 0
    finally:
        if browser is not None:
            browser.quit()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())

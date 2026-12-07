"""Opt-in real Chrome profile reuse, against local HTML and temporary user data."""
import json
import os
from pathlib import Path
import threading
from tempfile import mkdtemp, gettempdir
import shutil
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

pytestmark = pytest.mark.skipif(os.getenv('RPA_RUN_PROFILE_BROWSER_LIVE') != '1',
                                reason='opt-in real browser with isolated temporary profile')


@pytest.fixture
def short_profile_user():
    # Chromium's storage subpaths can exceed MAX_PATH under pytest's long tmp_path.
    folder = Path(mkdtemp(prefix='rpa-profile-')).resolve()
    assert folder.parent == Path(gettempdir()).resolve() and folder.name.startswith('rpa-profile-')
    try:
        yield folder
    finally:
        # Windows Chromium extension paths can exceed MAX_PATH even under a short root.
        cleanup = '\\\\?\\' + str(folder) if os.name == 'nt' else str(folder)
        for attempt in range(10):
            try:
                shutil.rmtree(cleanup)
                break
            except FileNotFoundError:
                break
            except OSError:
                if attempt == 9:
                    raise
                time.sleep(0.5)


def test_real_chrome_retains_local_storage_across_consumers(tmp_path, monkeypatch, short_profile_user):
    from rpa_sdk import browser, profiles
    executable = os.getenv('RPA_PROFILE_TEST_CHROME', 'C:/Program Files/Google/Chrome/Application/chrome.exe')
    if not Path(executable).is_file():
        pytest.fail('RPA_PROFILE_TEST_CHROME must point to an installed Chrome')
    spec = {'managedProfile': True, 'profileId': '01KAAAAAAA0000000000000000', 'originType': '003',
            'browserType': 'chrome', 'generation': 1, 'environmentRevision': 1,
            'serviceScope': 'https://isolated-profile-test.local'}
    source = tmp_path / 'spec.json'
    source.write_text(json.dumps(spec))
    monkeypatch.setenv('LOCALAPPDATA', str(short_profile_user))
    monkeypatch.setenv('RPA_BROWSER_SPEC_FILE', str(source))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.end_headers()
            self.wfile.write(b'<html><title>isolated profile test</title></html>')

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f'http://127.0.0.1:{server.server_port}/'
    config = {'executablePath': executable, 'headless': True, 'keepOpen': False}
    try:
        with browser.open(config) as first:
            first.page.get(url)
            first.page.run_js("localStorage.setItem('test-login-marker','shop003')")
            assert first.page.run_js("return localStorage.getItem('test-login-marker')") == 'shop003'
        # A platform job, then an independent consumer using the same public profile identity.
        with profiles.session(spec) as independent:
            assert independent.path.is_dir()
        with browser.open(config) as second:
            second.page.get(url)
            assert second.page.run_js("return localStorage.getItem('test-login-marker')") == 'shop003'
        other = {**spec, 'profileId': '01KBBBBBBB0000000000000000', 'originType': '004'}
        source.write_text(json.dumps(other))
        with browser.open(config) as third:
            third.page.get(url)
            assert third.page.run_js("return localStorage.getItem('test-login-marker')") is None
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

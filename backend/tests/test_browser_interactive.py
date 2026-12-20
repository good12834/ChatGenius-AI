"""Real Playwright interaction tests against a controlled local site.

Skipped automatically when the Python playwright package is unavailable.
The local test server is reached through an injected URL validator, since the
production policy rejects private addresses (that policy is tested separately).
"""

import base64
import http.server
import os
import sys
import threading
import time
import unittest
from urllib.parse import parse_qs, urlparse

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app.services.browser.driver import (  # noqa: E402
    PlaywrightBrowserDriver,
)
from app.services.browser_service import BrowserError  # noqa: E402

PAGES = {
    "/": (
        "<html><head><title>Home</title></head><body>"
        "<h1>Home</h1>"
        "<a id='next' href='/second'>Second page</a> "
        "<a id='form' href='/form'>Form</a> "
        "<a id='dl' href='/data.csv' download='data.csv'>Download</a> "
        "<button id='alert' "
        "onclick=\"document.getElementById('out').textContent='clicked'\""
        ">Click</button> "
        "<div id='out'></div><div id='dynamic'></div>"
        "<script>setTimeout(() => {"
        "document.getElementById('dynamic').textContent='Loaded dynamically';"
        "}, 400);</script>"
        "</body></html>"
    ),
    "/second": (
        "<html><head><title>Second</title></head><body>"
        "<h1>Second page</h1></body></html>"
    ),
    "/form": (
        "<html><head><title>Form</title></head><body>"
        "<form action='/submitted' method='get'>"
        "<input name='name' id='name'>"
        "<button id='send' type='submit'>Send</button>"
        "</form></body></html>"
    ),
}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/submitted":
            name = parse_qs(parsed.query).get("name", [""])[0]
            body = (
                "<html><head><title>Submitted</title></head><body>"
                f"<h1>Hello {name}</h1></body></html>"
            ).encode()
            content_type = "text/html"
        elif path == "/data.csv":
            body = b"a,b\n1,2\n"
            content_type = "text/csv"
        elif path == "/evil.exe":
            body = b"MZ fake executable"
            content_type = "application/octet-stream"
        elif path == "/slow":
            time.sleep(2)
            body = b"<html><head><title>Slow</title></head><body>slow</body></html>"
            content_type = "text/html"
        elif path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "http://blocked.example/secret")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        else:
            body = PAGES.get(path, "<html><body>missing</body></html>").encode()
            content_type = "text/html"

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if path in ("/data.csv", "/evil.exe"):
            self.send_header(
                "Content-Disposition", f"attachment; filename={path[1:]}"
            )
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        return None


@unittest.skipUnless(
    PlaywrightBrowserDriver.available(), "playwright is not installed"
)
class InteractiveDriverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), Handler
        )
        cls.thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True
        )
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        # The production policy rejects private addresses; the local test
        # server is allowed explicitly for these driver tests only.
        self.driver = PlaywrightBrowserDriver(
            url_validator=lambda url: url,
            page_timeout_ms=3000,
        )

    def tearDown(self):
        self.driver.close()

    def test_navigate_between_pages(self):
        snapshot = self.driver.open(f"{self.base}/")
        self.assertEqual(snapshot.title, "Home")
        self.assertIn("Home", snapshot.text)

        snapshot = self.driver.open(f"{self.base}/second")
        self.assertEqual(snapshot.title, "Second")
        self.assertIn("Second page", snapshot.text)

    def test_click_link_and_button(self):
        self.driver.open(f"{self.base}/")
        snapshot = self.driver.click("a#next")
        self.assertEqual(snapshot.title, "Second")

        self.driver.open(f"{self.base}/")
        snapshot = self.driver.click("button#alert")
        self.assertIn("clicked", snapshot.text)

    def test_fill_and_submit_form(self):
        self.driver.open(f"{self.base}/form")
        snapshot = self.driver.type_text("#name", "Alice", submit=True)
        self.assertEqual(snapshot.title, "Submitted")
        self.assertIn("Hello Alice", snapshot.text)
        self.assertTrue(snapshot.forms is not None)

    def test_dynamic_content(self):
        self.driver.open(f"{self.base}/")
        self.driver.wait_for("text=Loaded dynamically", timeout_ms=3000)
        snapshot = self.driver.inspect()
        self.assertIn("Loaded dynamically", snapshot.text)

    def test_screenshot(self):
        self.driver.open(f"{self.base}/")
        encoded = self.driver.screenshot()
        self.assertIsNotNone(encoded)
        raw = base64.b64decode(encoded)
        self.assertTrue(raw.startswith(b"\x89PNG"))
        self.assertGreater(len(raw), 100)

    def test_timeout_then_recovery(self):
        self.driver.page_timeout_ms = 500
        self.driver._page.set_default_timeout(500) if self.driver._page else None

        with self.assertRaises(BrowserError):
            self.driver.open(f"{self.base}/slow")

        # The browser remains usable after a navigation timeout.
        snapshot = self.driver.open(f"{self.base}/second")
        self.assertEqual(snapshot.title, "Second")

    def test_default_policy_blocks_local_addresses(self):
        default = PlaywrightBrowserDriver()
        try:
            with self.assertRaises(BrowserError):
                default.open(f"{self.base}/")
        finally:
            default.close()

    def test_channel_compatibility(self):
        """Edge and Chrome both launch, navigate, interact and download."""
        for channel in ("msedge", "chrome"):
            driver = PlaywrightBrowserDriver(
                url_validator=lambda url: url,
                page_timeout_ms=3000,
                channel=channel,
            )
            try:
                snapshot = driver.open(f"{self.base}/")
                self.assertEqual(snapshot.title, "Home")
                self.assertEqual(driver.browser_channel, channel)

                clicked = driver.click("a#next")
                self.assertEqual(clicked.title, "Second")

                driver.open(f"{self.base}/")
                download = driver.download(user_id=1, selector="a#dl")
                self.assertTrue(download["stored"])
                os.remove(download["file_path"])
            finally:
                driver.close()

    def test_unavailable_channel_reports_clearly(self):
        driver = PlaywrightBrowserDriver(
            channel="firefox", url_validator=lambda url: url
        )
        try:
            with self.assertRaises(Exception) as caught:
                driver.open(f"{self.base}/")
            self.assertIn("firefox", str(caught.exception).lower())
        finally:
            driver.close()

    def test_redirect_to_disallowed_host_is_blocked(self):
        def validator(url):
            if "blocked.example" in url:
                raise BrowserError("blocked domain")
            return url

        driver = PlaywrightBrowserDriver(
            url_validator=validator, page_timeout_ms=3000
        )
        try:
            with self.assertRaises(BrowserError):
                driver.open(f"{self.base}/redirect")

            # A disallowed final URL is never reported as loaded.
            self.assertNotIn("blocked.example", driver._page.url if driver._page else "")
        finally:
            driver.close()

    def test_download_is_stored_with_metadata(self):
        self.driver.open(f"{self.base}/")
        outcome = self.driver.download(
            user_id=1, selector="a#dl"
        )

        self.assertTrue(outcome["stored"])
        self.assertTrue(os.path.isfile(outcome["file_path"]))
        self.assertEqual(outcome["extension"], ".csv")
        self.assertGreater(outcome["size_bytes"], 0)

        with open(outcome["file_path"], "rb") as handle:
            self.assertIn(b"1,2", handle.read())
        os.remove(outcome["file_path"])


if __name__ == "__main__":
    unittest.main()

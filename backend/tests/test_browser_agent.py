import os
import sys
import unittest
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app.agents.multi_agent.agent_context import AgentContext  # noqa: E402
from app.agents.multi_agent.specialized.browser_agent import (  # noqa: E402
    BrowserAgent,
    extract_url,
)
from app.services import browser_service  # noqa: E402
from app.services.browser_service import (  # noqa: E402
    BrowserError,
    BrowserPage,
    BrowserService,
)
from app.services.web_fallback_service import WebFallbackService  # noqa: E402


def context(message="browse", **metadata):
    return AgentContext(user_id=1, message=message, metadata=metadata)


class FakeResponse:
    def __init__(self, status_code=200, headers=None, content=b"", encoding="utf-8"):
        self.status_code = status_code
        self.headers = headers or {}
        self._content = content
        self.encoding = encoding
        self.closed = False

    def iter_content(self, chunk_size=65536):
        for index in range(0, len(self._content), chunk_size):
            yield self._content[index:index + chunk_size]

    def close(self):
        self.closed = True


HTML = b"""<!DOCTYPE html>
<html><head><title>Solar Guide</title><style>.x{}</style></head>
<body>
<nav>Menu</nav>
<article>
  <h1>Solar power</h1>
  <p>Panels convert sunlight into electricity.</p>
  <table>
    <tr><th>Year</th><th>Output</th></tr>
    <tr><td>2024</td><td>10</td></tr>
    <tr><td>2025</td><td>14</td></tr>
  </table>
  <a href="/details">Details</a>
  <a href="javascript:alert(1)">Bad</a>
</article>
<script>steal()</script>
</body></html>"""


class UrlValidationTests(unittest.TestCase):
    def test_accepts_public_https_ip(self):
        url, host = BrowserService.validate_url(
            "https://93.184.216.34/page?q=1"
        )
        self.assertEqual(host, "93.184.216.34")
        self.assertTrue(url.startswith("https://"))

    def test_rejects_unsafe_schemes_and_credentials(self):
        for url in (
            "file:///C:/secret.txt",
            "javascript:alert(1)",
            "ftp://93.184.216.34/file",
            "https://user:pass@93.184.216.34/",
            "",
        ):
            with self.assertRaises(BrowserError, msg=url):
                BrowserService.validate_url(url)

    def test_rejects_private_and_metadata_addresses(self):
        for url in (
            "http://127.0.0.1/",
            "http://localhost/",
            "http://10.0.0.5/admin",
            "http://192.168.1.1/",
            "http://169.254.169.254/latest/meta-data",
            "http://[::1]/",
        ):
            with self.assertRaises(BrowserError, msg=url):
                BrowserService.validate_url(url)

    def test_domain_allowlist_and_blocklist(self):
        with patch.object(
            BrowserService, "_is_public_host", return_value=True
        ):
            url, _ = BrowserService.validate_url(
                "https://sub.example.com/page",
                allowed_domains=["example.com"],
                blocked_domains=[],
            )
            self.assertIn("sub.example.com", url)

            with self.assertRaises(BrowserError):
                BrowserService.validate_url(
                    "https://other.com/page",
                    allowed_domains=["example.com"],
                    blocked_domains=[],
                )

            with self.assertRaises(BrowserError):
                BrowserService.validate_url(
                    "https://example.com/page",
                    allowed_domains=[],
                    blocked_domains=["example.com"],
                )


class FetchTests(unittest.TestCase):
    def test_fetch_and_extract(self):
        response = FakeResponse(
            headers={"Content-Type": "text/html; charset=utf-8"},
            content=HTML,
        )
        with patch.object(
            browser_service.requests, "get", return_value=response
        ) as get:
            page = BrowserService.fetch("https://93.184.216.34/guide")

        self.assertEqual(page.title, "Solar Guide")
        self.assertIn("Panels convert sunlight", page.article)
        self.assertNotIn("steal()", page.article)
        self.assertNotIn("Menu", page.article)
        self.assertEqual(len(page.tables), 1)
        self.assertEqual(page.tables[0]["headers"], ["Year", "Output"])
        self.assertEqual(page.tables[0]["rows"], [["2024", "10"], ["2025", "14"]])
        self.assertEqual(
            [link["url"] for link in page.links],
            ["https://93.184.216.34/details"],
        )
        self.assertTrue(response.closed)
        self.assertEqual(get.call_args.kwargs["allow_redirects"], False)

    def test_redirect_is_revalidated(self):
        redirect = FakeResponse(
            status_code=302, headers={"Location": "http://127.0.0.1/secret"}
        )
        with patch.object(
            browser_service.requests, "get", return_value=redirect
        ):
            with self.assertRaises(BrowserError):
                BrowserService.fetch("https://93.184.216.34/start")

    def test_redirect_to_public_page(self):
        redirect = FakeResponse(
            status_code=302,
            headers={"Location": "https://93.184.216.34/next"},
        )
        page_response = FakeResponse(
            headers={"Content-Type": "text/plain"},
            content=b"final page",
        )
        with patch.object(
            browser_service.requests,
            "get",
            side_effect=[redirect, page_response],
        ):
            page = BrowserService.fetch("https://93.184.216.34/start")

        self.assertEqual(page.final_url, "https://93.184.216.34/next")
        self.assertIn("final page", page.text)

    def test_too_many_redirects(self):
        redirect = FakeResponse(
            status_code=302,
            headers={"Location": "https://93.184.216.34/loop"},
        )
        with patch.object(
            browser_service.requests, "get", return_value=redirect
        ):
            with self.assertRaises(BrowserError) as caught:
                BrowserService.fetch("https://93.184.216.34/start")
        self.assertIn("redirect", str(caught.exception).lower())

    def test_unsupported_content_type(self):
        response = FakeResponse(
            headers={"Content-Type": "application/octet-stream"},
            content=b"\x00\x01",
        )
        with patch.object(
            browser_service.requests, "get", return_value=response
        ):
            with self.assertRaises(BrowserError):
                BrowserService.fetch("https://93.184.216.34/file")

    def test_size_is_bounded(self):
        response = FakeResponse(
            headers={"Content-Type": "text/plain"},
            content=b"a" * 5000,
        )
        with patch.object(
            browser_service.requests, "get", return_value=response
        ):
            page = BrowserService.fetch(
                "https://93.184.216.34/big", max_bytes=1024
            )

        self.assertTrue(page.truncated)
        self.assertLessEqual(page.bytes_read, 1024)

    def test_download_restrictions(self):
        csv_response = FakeResponse(
            headers={"Content-Type": "text/csv"},
            content=b"a,b\n1,2\n",
        )
        with patch.object(
            browser_service.requests, "get", return_value=csv_response
        ):
            page = BrowserService.fetch(
                "https://93.184.216.34/data.csv", download=True
            )
        self.assertTrue(page.is_download)
        self.assertIn("1,2", page.text)

        pdf_response = FakeResponse(
            headers={"Content-Type": "application/pdf"},
            content=b"%PDF-1.4",
        )
        with patch.object(
            browser_service.requests, "get", return_value=pdf_response
        ):
            with self.assertRaises(BrowserError):
                BrowserService.fetch(
                    "https://93.184.216.34/data.pdf", download=True
                )


class BrowserAgentTests(unittest.TestCase):
    def setUp(self):
        self.agent = BrowserAgent()

    def test_registration_and_url_extraction(self):
        self.assertEqual(
            self.agent.config.display_name, "Browser Agent"
        )
        self.assertIn("web_navigation", self.agent.capabilities)
        self.assertIn("web", self.agent.config.permissions)
        self.assertEqual(
            extract_url("Please read https://example.com/a?b=1 now."),
            "https://example.com/a?b=1",
        )
        self.assertIsNone(extract_url("no link here"))

    def test_navigates_and_extracts(self):
        page = BrowserPage(
            url="https://example.com/",
            final_url="https://example.com/",
            title="Example",
            content_type="text/html",
            article="Hello article.",
            tables=[
                {"headers": ["a", "b"], "rows": [["1", "2"]], "row_count": 1}
            ],
            links=[{"url": "https://example.com/x", "text": "X"}],
        )
        with patch.object(
            BrowserService, "fetch", return_value=page
        ) as fetch:
            result = self.agent.run(
                context("summarize https://example.com/")
            )

        self.assertTrue(result.success)
        self.assertEqual(result.tools_used, ["browser_fetch"])
        self.assertIn("Hello article.", result.answer)
        self.assertIn("| a | b |", result.answer)
        self.assertEqual(fetch.call_args.kwargs.get("download"), False)

    def test_download_requires_approval(self):
        page = BrowserPage(
            url="https://example.com/data.csv",
            final_url="https://example.com/data.csv",
            content_type="text/csv",
            article="a,b\n1,2",
            is_download=True,
        )

        with patch.object(BrowserService, "fetch", return_value=page):
            denied = self.agent.run(
                context(
                    "download https://example.com/data.csv",
                    approval_fn=lambda details: False,
                )
            )
            approved = self.agent.run(
                context(
                    "download https://example.com/data.csv",
                    approval_fn=lambda details: details["name"]
                    == "browser_download",
                )
            )

        self.assertFalse(denied.success)
        self.assertIn("approval", denied.error.lower())
        self.assertTrue(approved.success)
        self.assertEqual(
            approved.tools_used, ["browser_fetch", "download"]
        )
        self.assertIn("a,b", approved.answer)

    def test_search_websites(self):
        results = [
            {
                "title": "Solar power",
                "url": "https://example.com/solar",
                "domain": "example.com",
                "snippet": "All about solar",
            }
        ]
        with patch.object(
            WebFallbackService, "search", return_value=results
        ):
            result = self.agent.run(context("search online for solar power"))

        self.assertTrue(result.success)
        self.assertEqual(result.tools_used, ["web_search"])
        self.assertIn("Solar power", result.answer)
        self.assertEqual(
            result.data["sources"][0]["url"], "https://example.com/solar"
        )

    def test_failures_are_safe(self):
        with patch.object(
            BrowserService,
            "fetch",
            side_effect=BrowserError("This address is private."),
        ):
            result = self.agent.run(context("read https://127.0.0.1/"))
        self.assertFalse(result.success)
        self.assertIn("private", result.error)

        with patch.object(
            WebFallbackService,
            "search",
            side_effect=RuntimeError("network down"),
        ):
            result = self.agent.run(context("search online"))
        self.assertFalse(result.success)
        self.assertNotIn("network down", result.error)


if __name__ == "__main__":
    unittest.main()

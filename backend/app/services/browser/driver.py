"""Driver abstraction for browser sessions.

Two drivers are provided:

* :class:`HttpBrowserDriver` – static fetching and inspection through
  :class:`BrowserService` (always available, read-only).
* :class:`PlaywrightBrowserDriver` – real interaction (click, type, scroll,
  screenshot) through the installed Edge/Chrome. It is enabled only when the
  Python ``playwright`` package is available.
"""

from __future__ import annotations

import base64
import logging
import os
import tempfile
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

MAX_TEXT_CHARS = 20000
MAX_SCREENSHOT_BYTES = 1_500_000
DEFAULT_PAGE_TIMEOUT_MS = 15000
MAX_DOWNLOAD_BYTES = 10 * 1024 * 1024

DOWNLOAD_EXTENSIONS = {
    ".pdf",
    ".csv",
    ".json",
    ".txt",
    ".md",
    ".xml",
    ".xlsx",
}

INTERACTION_ACTIONS = ("click", "type", "scroll", "screenshot")

SUPPORTED_CHANNELS = ("msedge", "chrome")


@dataclass(frozen=True)
class BrowserCapabilities:
    """What a driver can do, independent of the concrete browser."""

    name: str
    interactive: bool = False
    javascript: bool = False
    screenshots: bool = False
    downloads: bool = False
    channels: tuple = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "interactive": self.interactive,
            "javascript": self.javascript,
            "screenshots": self.screenshots,
            "downloads": self.downloads,
            "channels": list(self.channels),
        }


class BrowserActionUnsupported(RuntimeError):
    """The active driver cannot perform this action."""


@dataclass
class PageSnapshot:
    url: str = ""
    title: str = ""
    text: str = ""
    tables: List[Dict[str, Any]] = field(default_factory=list)
    links: List[Dict[str, str]] = field(default_factory=list)
    forms: List[Dict[str, Any]] = field(default_factory=list)
    accessibility: Dict[str, Any] = field(default_factory=dict)
    screenshot: Optional[str] = None
    driver: str = ""

    def to_dict(self, *, include_text: bool = True) -> Dict[str, Any]:
        payload = {
            "url": self.url,
            "title": self.title,
            "origin": "untrusted_web_page",
            "injection_signals": self.injection_signals(),
            "tables": self.tables[:10],
            "links": self.links[:50],
            "forms": self.forms[:10],
            "accessibility": self.accessibility,
            "driver": self.driver,
        }
        if include_text:
            payload["text"] = self.text[:MAX_TEXT_CHARS]
        if self.screenshot:
            payload["screenshot"] = self.screenshot
        return payload

    def injection_signals(self) -> List[str]:
        from app.services.browser.content_security import (
            detect_instruction_patterns,
        )

        return detect_instruction_patterns(self.text)

    def prompt_text(self) -> str:
        """Untrusted content wrapped for a model prompt."""
        from app.services.browser.content_security import wrap_untrusted

        return wrap_untrusted(self.text, origin=f"{self.driver}_page")


class BrowserDriver(ABC):
    name = "abstract"
    supports_interaction = False

    @property
    def capabilities(self) -> BrowserCapabilities:
        return BrowserCapabilities(name=self.name)

    @abstractmethod
    def open(self, url: str) -> PageSnapshot:
        """Navigate to a URL and return the page snapshot."""

    @abstractmethod
    def inspect(self) -> PageSnapshot:
        """Return the current page snapshot."""

    def click(self, selector: str) -> PageSnapshot:
        raise BrowserActionUnsupported(
            f"The {self.name} driver cannot click elements."
        )

    def type_text(
        self, selector: str, text: str, *, submit: bool = False
    ) -> PageSnapshot:
        raise BrowserActionUnsupported(
            f"The {self.name} driver cannot type into pages."
        )

    def scroll(self, direction: str = "down", amount: int = 500) -> Dict[str, Any]:
        raise BrowserActionUnsupported(
            f"The {self.name} driver cannot scroll pages."
        )

    def screenshot(self) -> Optional[str]:
        raise BrowserActionUnsupported(
            f"The {self.name} driver cannot take screenshots."
        )

    def wait_for(self, selector: str, timeout_ms: int = 5000) -> None:
        raise BrowserActionUnsupported(
            f"The {self.name} driver cannot wait for elements."
        )

    def download(
        self,
        *,
        user_id: Optional[int] = None,
        selector: Optional[str] = None,
        url: Optional[str] = None,
    ) -> Dict[str, Any]:
        raise BrowserActionUnsupported(
            f"The {self.name} driver cannot retrieve downloads."
        )

    def close(self) -> None:
        return None


class HttpBrowserDriver(BrowserDriver):
    """Static, read-only browser driver backed by requests + lxml."""

    name = "http"
    supports_interaction = False

    def __init__(
        self,
        *,
        allowed_domains: Optional[List[str]] = None,
        blocked_domains: Optional[List[str]] = None,
        timeout: Optional[int] = None,
        url_validator: Optional[Any] = None,
    ):
        self.allowed_domains = allowed_domains
        self.blocked_domains = blocked_domains
        self.timeout = timeout
        self.url_validator = url_validator
        self._page = None

    def open(self, url: str) -> PageSnapshot:
        from app.services.browser_service import BrowserService

        if self.url_validator is not None:
            self.url_validator(url)

        self._page = BrowserService.fetch(
            url,
            timeout=self.timeout,
            allowed_domains=self.allowed_domains,
            blocked_domains=self.blocked_domains,
        )
        return self.inspect()

    def download(
        self,
        *,
        user_id: Optional[int] = None,
        selector: Optional[str] = None,
        url: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not url:
            raise BrowserActionUnsupported(
                "The static driver needs a URL for downloads."
            )

        from app.services.browser_service import BrowserService

        page = BrowserService.fetch(
            url,
            download=True,
            timeout=self.timeout,
            allowed_domains=self.allowed_domains,
            blocked_domains=self.blocked_domains,
        )
        return {
            "file_name": (url.rsplit("/", 1)[-1] or "download")[:200],
            "content_type": page.content_type,
            "text": page.text,
            "size_bytes": len(page.text or ""),
            "stored": False,
        }

    def inspect(self) -> PageSnapshot:
        if self._page is None:
            return PageSnapshot(driver=self.name)

        page = self._page
        return PageSnapshot(
            url=page.final_url or page.url,
            title=page.title,
            text=page.article or page.text,
            tables=page.tables,
            links=page.links,
            forms=page.forms,
            accessibility=page.accessibility,
            driver=self.name,
        )


class PlaywrightBrowserDriver(BrowserDriver):
    """Interactive driver using Microsoft Edge/Chrome via Playwright."""

    name = "playwright"
    supports_interaction = True

    @property
    def capabilities(self) -> BrowserCapabilities:
        return BrowserCapabilities(
            name=self.name,
            interactive=True,
            javascript=True,
            screenshots=True,
            downloads=True,
            channels=SUPPORTED_CHANNELS,
        )

    def __init__(
        self,
        *,
        headless: bool = True,
        allowed_domains: Optional[List[str]] = None,
        blocked_domains: Optional[List[str]] = None,
        url_validator: Optional[Any] = None,
        page_timeout_ms: int = DEFAULT_PAGE_TIMEOUT_MS,
        channel: Optional[str] = None,
    ):
        self.headless = headless
        self.allowed_domains = allowed_domains
        self.blocked_domains = blocked_domains
        self.url_validator = url_validator
        self.page_timeout_ms = max(500, int(page_timeout_ms))
        self.channel = channel
        self.browser_channel = None
        self._playwright = None
        self._browser = None
        self._context = None
        self._page = None

    @staticmethod
    def available() -> bool:
        try:
            import playwright  # noqa: F401

            return True
        except Exception:
            return False

    def _ensure_page(self):
        if self._page is not None:
            return self._page

        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        last_error = None

        candidates = (
            [self.channel] if self.channel else ["msedge", "chrome", None]
        )
        for candidate in candidates:
            try:
                kwargs = {"headless": self.headless}
                if candidate:
                    kwargs["channel"] = candidate
                self._browser = self._playwright.chromium.launch(**kwargs)
                self.browser_channel = candidate or "chromium"
                break
            except Exception as error:  # try the next installed browser
                last_error = error
                self._browser = None

        if self._browser is None:
            self._playwright.stop()
            self._playwright = None
            requested = self.channel or "a supported browser"
            raise BrowserActionUnsupported(
                f"{requested} could not be launched."
            ) from last_error

        self._context = self._browser.new_context(
            viewport={"width": 1280, "height": 800}
        )
        self._page = self._context.new_page()
        self._page.set_default_timeout(self.page_timeout_ms)
        self._install_url_guard(self._page)
        return self._page

    def _install_url_guard(self, page) -> None:
        """Validate every request: redirects, subresources and navigations."""

        def guard(route, request):
            url = request.url
            if url.startswith(
                ("data:", "blob:", "about:", "chrome-error:")
            ):
                return route.continue_()
            try:
                self._validate_url(url)
            except Exception:
                logger.warning(
                    "Blocked a browser request to a disallowed URL"
                )
                return route.abort()
            return route.continue_()

        try:
            page.route("**/*", guard)
        except Exception:  # pragma: no cover - defensive
            logger.warning("Could not install the URL guard", exc_info=True)

    def _validate_url(self, url: str) -> None:
        if self.url_validator is not None:
            self.url_validator(url)
            return

        from app.services.browser_service import BrowserService

        BrowserService.validate_url(
            url,
            allowed_domains=self.allowed_domains,
            blocked_domains=self.blocked_domains,
        )

    def _navigate(self, url: str) -> None:
        page = self._ensure_page()
        try:
            page.goto(url, wait_until="domcontentloaded")
        except Exception as error:
            from app.services.browser_service import BrowserError

            if "Timeout" in type(error).__name__:
                raise BrowserError(
                    "The page took too long to load."
                ) from error
            raise BrowserError(
                "The page could not be loaded."
            ) from error

        # Re-validate the destination after redirects as well.
        if page.url.startswith(("http://", "https://")):
            self._validate_url(page.url)

    def open(self, url: str) -> PageSnapshot:
        self._validate_url(url)
        self._navigate(url)
        return self.inspect()

    def inspect(self) -> PageSnapshot:
        if self._page is None:
            return PageSnapshot(driver=self.name)

        page = self._page

        tables: List[Dict[str, Any]] = []
        try:
            tables = page.evaluate(
                """() => Array.from(document.querySelectorAll('table')).slice(0, 10).map((table) => ({
                    headers: Array.from(table.querySelectorAll('thead th, tr:first-child th')).map((c) => c.innerText.trim()),
                    rows: Array.from(table.querySelectorAll('tr')).slice(0, 50).map((row) =>
                        Array.from(row.querySelectorAll('td')).map((cell) => cell.innerText.trim())
                    ).filter((cells) => cells.length),
                }))"""
            )
        except Exception:  # pragma: no cover - defensive
            tables = []

        links: List[Dict[str, str]] = []
        try:
            links = page.evaluate(
                """() => Array.from(document.querySelectorAll('a[href]')).slice(0, 50).map((a) => ({
                    url: a.href, text: (a.innerText || '').trim().slice(0, 120),
                }))"""
            )
        except Exception:  # pragma: no cover - defensive
            links = []

        forms: List[Dict[str, Any]] = []
        try:
            forms = page.evaluate(
                """() => Array.from(document.querySelectorAll('form')).slice(0, 10).map((form) => ({
                    action: form.action, method: (form.method || 'get').toLowerCase(),
                    inputs: Array.from(form.querySelectorAll('input, textarea, select')).slice(0, 20).map((field) => ({
                        tag: field.tagName.toLowerCase(), name: field.name || '',
                        type: field.type || field.tagName.toLowerCase(),
                        placeholder: field.placeholder || '',
                        required: !!field.required,
                    })),
                }))"""
            )
        except Exception:  # pragma: no cover - defensive
            forms = []

        accessibility: Dict[str, Any] = {}
        try:
            accessibility = {
                "aria": page.locator("body").aria_snapshot()[:8000]
            }
        except Exception:
            try:
                accessibility = {
                    "headings": page.evaluate(
                        """() => Array.from(document.querySelectorAll('h1,h2,h3')).slice(0, 40).map((h) => ({
                            level: Number(h.tagName.slice(1)), text: h.innerText.trim().slice(0, 200),
                        }))"""
                    )
                }
            except Exception:  # pragma: no cover - defensive
                accessibility = {}

        try:
            text = page.inner_text("body")
        except Exception:  # pragma: no cover - defensive
            text = ""

        return PageSnapshot(
            url=page.url,
            title=page.title(),
            text=text[:MAX_TEXT_CHARS],
            tables=tables,
            links=links,
            forms=forms,
            accessibility=accessibility,
            driver=self.name,
        )

    def click(self, selector: str) -> PageSnapshot:
        page = self._ensure_page()
        try:
            page.click(selector)
            page.wait_for_load_state("domcontentloaded")
        except Exception as error:
            from app.services.browser_service import BrowserError

            raise BrowserError(
                "The element could not be clicked."
            ) from error
        return self.inspect()

    def type_text(
        self, selector: str, text: str, *, submit: bool = False
    ) -> PageSnapshot:
        page = self._ensure_page()
        try:
            page.fill(selector, text)
            if submit:
                page.press(selector, "Enter")
                page.wait_for_load_state("domcontentloaded")
        except Exception as error:
            from app.services.browser_service import BrowserError

            raise BrowserError(
                "The text could not be entered."
            ) from error
        return self.inspect()

    def scroll(
        self, direction: str = "down", amount: int = 500
    ) -> Dict[str, Any]:
        page = self._ensure_page()
        delta = abs(int(amount)) * (1 if direction != "up" else -1)
        position = page.evaluate(f"() => {{ window.scrollBy(0, {delta}); return window.scrollY; }}")
        return {"scrolled": True, "direction": direction, "position": position}

    def screenshot(self) -> Optional[str]:
        page = self._ensure_page()
        content = page.screenshot(type="png", full_page=False)
        if not isinstance(content, bytes) or len(content) > MAX_SCREENSHOT_BYTES:
            return None
        return base64.b64encode(content).decode("ascii")

    def wait_for(self, selector: str, timeout_ms: int = 5000) -> None:
        page = self._ensure_page()
        page.wait_for_selector(selector, timeout=int(timeout_ms))

    def _download_root(self, user_id: Optional[int]) -> str:
        try:
            from flask import current_app, has_app_context

            if has_app_context():
                base = current_app.config["UPLOAD_FOLDER"]
            else:  # pragma: no cover - defensive
                base = tempfile.gettempdir()
        except Exception:  # pragma: no cover - defensive
            base = tempfile.gettempdir()

        root = os.path.join(base, str(user_id or "anonymous"), "browser_downloads")
        os.makedirs(root, exist_ok=True)
        return root

    def download(
        self,
        *,
        user_id: Optional[int] = None,
        selector: Optional[str] = None,
        url: Optional[str] = None,
    ) -> Dict[str, Any]:
        page = self._ensure_page()

        if selector:
            trigger = lambda: page.click(selector)  # noqa: E731
        elif url:
            self._validate_url(url)
            trigger = lambda: page.goto(url)  # noqa: E731
        else:
            raise BrowserActionUnsupported(
                "A selector or URL is required for a download."
            )

        try:
            with page.expect_download() as info:
                trigger()
            download = info.value
        except Exception as error:
            from app.services.browser_service import BrowserError

            raise BrowserError(
                "The download could not be retrieved."
            ) from error

        suggested = os.path.basename(
            download.suggested_filename or "download.bin"
        )[:200]
        extension = os.path.splitext(suggested)[1].lower()

        if extension not in DOWNLOAD_EXTENSIONS:
            raise BrowserActionUnsupported(
                "This download type is not allowed."
            )

        source = download.path()
        size = os.path.getsize(source) if source else 0
        if size > MAX_DOWNLOAD_BYTES:
            raise BrowserActionUnsupported("The download is too large.")
        if size == 0:
            raise BrowserActionUnsupported("The download was empty.")

        stored_name = f"{uuid.uuid4().hex}{extension}"
        target = os.path.join(self._download_root(user_id), stored_name)
        download.save_as(target)

        return {
            "file_name": suggested,
            "stored_name": stored_name,
            "file_path": target,
            "size_bytes": size,
            "extension": extension,
            "stored": True,
        }

    def close(self) -> None:
        for closer in (self._context, self._browser):
            try:
                if closer is not None:
                    closer.close()
            except Exception:  # pragma: no cover - defensive
                pass
        try:
            if self._playwright is not None:
                self._playwright.stop()
        except Exception:  # pragma: no cover - defensive
            pass
        self._playwright = self._browser = self._context = self._page = None


def create_driver(kind: str = "auto", **kwargs) -> BrowserDriver:
    """Return an interactive driver when possible, else the static driver."""
    if kind in ("auto", "playwright") and PlaywrightBrowserDriver.available():
        if kind == "playwright" or kwargs.pop("interactive", False):
            return PlaywrightBrowserDriver(**kwargs)
    return HttpBrowserDriver(
        allowed_domains=kwargs.get("allowed_domains"),
        blocked_domains=kwargs.get("blocked_domains"),
        timeout=kwargs.get("timeout"),
    )


def perform_driver_action(
    driver: BrowserDriver,
    action: str,
    arguments: Dict[str, Any],
) -> Any:
    """Map a validated action to the driver (no persistence side effects).

    Shared by the in-process agent service and the isolated browser worker.
    """
    if action == "navigate":
        return driver.open(arguments["url"])
    if action == "inspect":
        return driver.inspect()
    if action == "click":
        return driver.click(arguments["selector"])
    if action == "type":
        return driver.type_text(
            arguments["selector"],
            arguments["text"],
            submit=bool(arguments.get("submit")),
        )
    if action == "scroll":
        return driver.scroll(
            arguments.get("direction", "down"),
            arguments.get("amount", 500),
        )
    if action == "screenshot":
        data = driver.screenshot()
        if not data:
            raise BrowserActionUnsupported("No screenshot was produced.")
        return {"screenshot": data}
    if action == "wait":
        driver.wait_for(
            arguments["selector"], arguments.get("timeout_ms", 5000)
        )
        return {"waited_for": arguments["selector"]}
    if action == "download":
        return driver.download(
            user_id=arguments.get("user_id"),
            selector=arguments.get("selector"),
            url=arguments.get("url"),
        )
    raise ValueError(f"Unsupported action: {action}")

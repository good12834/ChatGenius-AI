"""Isolated, domain-restricted webpage fetching for the Browser Agent.

Safety model:

* only ``http``/``https`` URLs without embedded credentials,
* the hostname is resolved and every address must be public (no loopback,
  private, link-local or metadata ranges) – protects against SSRF,
* optional allowlist/blocklist domains,
* redirects are followed manually so **every hop** is re-validated,
* bounded response size and timeout, no JavaScript execution,
* downloads are limited to text-like content types and require approval in
  the agent layer.

This is not a full browser sandbox; it never executes page scripts.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import requests
from lxml import html as lxml_html

logger = logging.getLogger(__name__)

MAX_BYTES = 2 * 1024 * 1024
MAX_TEXT_CHARS = 20000
MAX_TABLES = 10
MAX_TABLE_ROWS = 50
MAX_TABLE_COLUMNS = 12
MAX_LINKS = 50
MAX_REDIRECTS = 3
DEFAULT_TIMEOUT = 15
MAX_FORMS = 10
MAX_FORM_FIELDS = 20

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

HTML_TYPES = {"text/html", "application/xhtml+xml"}
TEXT_TYPES = {
    "text/plain",
    "text/csv",
    "text/markdown",
    "application/json",
    "application/xml",
    "text/xml",
}
DOWNLOAD_TYPES = TEXT_TYPES
ALLOWED_CONTENT_TYPES = HTML_TYPES | TEXT_TYPES

_DROP_TAGS = (
    "script",
    "style",
    "noscript",
    "iframe",
    "object",
    "embed",
    "svg",
    "template",
    "form",
    "nav",
    "footer",
    "header",
    "aside",
)


class BrowserError(RuntimeError):
    """The page could not be navigated safely."""


@dataclass
class BrowserPage:
    url: str
    final_url: str = ""
    status: int = 200
    title: str = ""
    content_type: str = ""
    text: str = ""
    article: str = ""
    tables: List[Dict[str, Any]] = field(default_factory=list)
    links: List[Dict[str, str]] = field(default_factory=list)
    forms: List[Dict[str, Any]] = field(default_factory=list)
    accessibility: Dict[str, Any] = field(default_factory=dict)
    bytes_read: int = 0
    truncated: bool = False
    is_download: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "url": self.url,
            "final_url": self.final_url or self.url,
            "status": self.status,
            "title": self.title,
            "content_type": self.content_type,
            "article": self.article,
            "tables": self.tables,
            "links": self.links,
            "forms": self.forms,
            "accessibility": self.accessibility,
            "bytes": self.bytes_read,
            "truncated": self.truncated,
            "is_download": self.is_download,
        }


def _clean(value: Any, limit: int = 500) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def _config_list(key: str) -> List[str]:
    try:
        from flask import current_app, has_app_context

        if not has_app_context():
            return []
        value = current_app.config.get(key) or []
    except Exception:  # pragma: no cover - defensive
        return []
    if isinstance(value, str):
        value = value.split(",")
    return [
        str(item).strip().lower().lstrip(".")
        for item in value
        if str(item).strip()
    ]


def _domain_allowed(hostname: str, domains: List[str]) -> bool:
    hostname = (hostname or "").lower().rstrip(".")
    return any(
        hostname == domain or hostname.endswith("." + domain)
        for domain in domains
    )


class BrowserService:
    # ------------------------------------------------------------------
    # URL validation (SSRF, schemes, domain restrictions)
    # ------------------------------------------------------------------
    @staticmethod
    def _is_public_host(hostname: str) -> bool:
        try:
            infos = socket.getaddrinfo(hostname, None)
        except (socket.gaierror, UnicodeError, OSError):
            return False

        if not infos:
            return False

        for info in infos:
            address = info[4][0]
            try:
                ip = ipaddress.ip_address(address)
            except ValueError:
                return False
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_reserved
                or ip.is_multicast
                or ip.is_unspecified
            ):
                return False

        return True

    @classmethod
    def validate_url(
        cls,
        url: str,
        *,
        allowed_domains: Optional[List[str]] = None,
        blocked_domains: Optional[List[str]] = None,
    ) -> Tuple[str, str]:
        """Return ``(normalized_url, hostname)`` or raise :class:`BrowserError`."""
        if not isinstance(url, str) or not url.strip():
            raise BrowserError("A URL is required.")

        raw = url.strip()
        try:
            parsed = urlparse(raw)
        except ValueError as error:
            raise BrowserError("The URL is invalid.") from error

        if parsed.scheme not in ("http", "https"):
            raise BrowserError("Only http and https URLs are supported.")

        if parsed.username or parsed.password:
            raise BrowserError("URLs with embedded credentials are not allowed.")

        hostname = (parsed.hostname or "").strip().lower()
        if not hostname:
            raise BrowserError("The URL has no hostname.")

        allowlist = (
            allowed_domains
            if allowed_domains is not None
            else _config_list("BROWSER_ALLOWED_DOMAINS")
        )
        blocklist = (
            blocked_domains
            if blocked_domains is not None
            else _config_list("BROWSER_BLOCKED_DOMAINS")
        )

        if allowlist and not _domain_allowed(hostname, allowlist):
            raise BrowserError("This domain is not on the allowed list.")
        if blocklist and _domain_allowed(hostname, blocklist):
            raise BrowserError("This domain is blocked.")

        if not cls._is_public_host(hostname):
            raise BrowserError(
                "This address is private or local and cannot be browsed."
            )

        return raw, hostname

    # ------------------------------------------------------------------
    # Extraction
    # ------------------------------------------------------------------
    @staticmethod
    def _document_text(document) -> str:
        for tag in _DROP_TAGS:
            for node in document.xpath(f"//{tag}"):
                parent = node.getparent()
                if parent is not None:
                    parent.remove(node)
        return _clean(document.text_content(), MAX_TEXT_CHARS)

    @classmethod
    def _extract_tables(cls, document) -> List[Dict[str, Any]]:
        tables: List[Dict[str, Any]] = []

        for table in document.xpath("//table"):
            rows = []
            headers: List[str] = []

            for row_index, row in enumerate(table.xpath(".//tr")):
                if row_index >= MAX_TABLE_ROWS:
                    break
                cells = [
                    _clean(cell.text_content(), 300)
                    for cell in row.xpath("./th|./td")
                ][:MAX_TABLE_COLUMNS]
                if not any(cells):
                    continue
                if not headers and row.xpath("./th"):
                    headers = cells
                else:
                    rows.append(cells)

            if rows or headers:
                tables.append({
                    "headers": headers,
                    "rows": rows,
                    "row_count": len(rows),
                })

            if len(tables) >= MAX_TABLES:
                break

        return tables

    @classmethod
    def _extract_accessibility(
        cls, document, page: "BrowserPage"
    ) -> Dict[str, Any]:
        """A lightweight accessibility outline for static pages."""
        headings = []
        for level in (1, 2, 3):
            for node in document.xpath(f"//h{level}")[:20]:
                text = _clean(node.text_content(), 200)
                if text:
                    headings.append({
                        "level": level,
                        "text": text,
                    })

        landmarks = [
            tag
            for tag in ("header", "nav", "main", "article", "aside", "footer")
            if document.xpath(f"//{tag}")
        ]

        return {
            "title": page.title,
            "headings": headings,
            "landmarks": landmarks,
            "form_count": len(page.forms),
            "link_count": len(page.links),
            "table_count": len(page.tables),
        }

    @classmethod
    def _extract_forms(cls, document) -> List[Dict[str, Any]]:
        forms: List[Dict[str, Any]] = []

        for form in document.xpath("//form")[:MAX_FORMS]:
            inputs = []
            for field in form.xpath(".//input|.//textarea|.//select")[:MAX_FORM_FIELDS]:
                tag = (field.tag or "").lower()
                inputs.append({
                    "tag": tag,
                    "name": _clean(field.get("name"), 80),
                    "type": _clean(field.get("type"), 40)
                    or ("textarea" if tag == "textarea" else tag),
                    "placeholder": _clean(field.get("placeholder"), 120),
                    "required": field.get("required") is not None,
                })
            forms.append({
                "action": _clean(form.get("action"), 300),
                "method": (_clean(form.get("method"), 10) or "get").lower(),
                "inputs": inputs,
            })

        return forms

    @classmethod
    def _extract_links(cls, document, base_url: str) -> List[Dict[str, str]]:
        links: List[Dict[str, str]] = []
        seen = set()

        for anchor in document.xpath("//a[@href]"):
            href = (anchor.get("href") or "").strip()
            if not href or href.startswith(("#", "javascript:", "mailto:")):
                continue
            absolute = urljoin(base_url, href)
            if not absolute.startswith(("http://", "https://")):
                continue
            if absolute in seen:
                continue
            seen.add(absolute)
            links.append({
                "url": absolute,
                "text": _clean(anchor.text_content(), 120),
            })
            if len(links) >= MAX_LINKS:
                break

        return links

    @classmethod
    def parse_page(
        cls,
        content: bytes,
        *,
        url: str,
        content_type: str,
        encoding: Optional[str] = None,
        truncated: bool = False,
        is_download: bool = False,
    ) -> BrowserPage:
        inline = content[:MAX_TEXT_CHARS * 4].decode(
            encoding or "utf-8", errors="replace"
        )

        page = BrowserPage(
            url=url,
            final_url=url,
            content_type=content_type,
            bytes_read=len(content),
            truncated=truncated,
            is_download=is_download,
        )

        if content_type not in HTML_TYPES:
            page.text = inline[:MAX_TEXT_CHARS]
            page.article = page.text
            return page

        try:
            document = lxml_html.fromstring(inline)
        except Exception as error:
            raise BrowserError("The page could not be parsed.") from error

        title_nodes = document.xpath("//title")
        page.title = (
            _clean(title_nodes[0].text_content(), 200)
            if title_nodes
            else ""
        )
        page.links = cls._extract_links(document, url)
        page.tables = cls._extract_tables(document)
        page.forms = cls._extract_forms(document)
        page.accessibility = cls._extract_accessibility(document, page)

        article_nodes = document.xpath("//article")
        if not article_nodes:
            article_nodes = document.xpath("//main")
        source = article_nodes[0] if article_nodes else document
        page.article = cls._document_text(source)
        page.text = cls._document_text(document)
        return page

    # ------------------------------------------------------------------
    # Fetch
    # ------------------------------------------------------------------
    @classmethod
    def fetch(
        cls,
        url: str,
        *,
        download: bool = False,
        timeout: Optional[int] = None,
        max_bytes: Optional[int] = None,
        allowed_domains: Optional[List[str]] = None,
        blocked_domains: Optional[List[str]] = None,
    ) -> BrowserPage:
        try:
            from flask import current_app, has_app_context

            if has_app_context():
                timeout = timeout or current_app.config.get(
                    "BROWSER_TIMEOUT", DEFAULT_TIMEOUT
                )
                max_bytes = max_bytes or current_app.config.get(
                    "BROWSER_MAX_BYTES", MAX_BYTES
                )
        except Exception:  # pragma: no cover - defensive
            pass

        timeout = max(1, int(timeout or DEFAULT_TIMEOUT))
        max_bytes = max(1024, int(max_bytes or MAX_BYTES))

        current_url = url

        for _hop in range(MAX_REDIRECTS + 1):
            current_url, _hostname = cls.validate_url(
                current_url,
                allowed_domains=allowed_domains,
                blocked_domains=blocked_domains,
            )

            try:
                response = requests.get(
                    current_url,
                    headers={
                        "User-Agent": USER_AGENT,
                        "Accept": (
                            "text/html,application/xhtml+xml,text/plain,"
                            "application/json,text/csv;q=0.9,*/*;q=0.5"
                        ),
                    },
                    timeout=timeout,
                    allow_redirects=False,
                    stream=True,
                )
            except requests.RequestException as error:
                raise BrowserError(
                    "The website could not be reached."
                ) from error

            try:
                status = int(response.status_code)

                if status in (301, 302, 303, 307, 308):
                    location = response.headers.get("Location")
                    if not location:
                        raise BrowserError(
                            "The website redirected without a location."
                        )
                    current_url = urljoin(current_url, location)
                    continue

                if status != 200:
                    raise BrowserError(
                        f"The website returned HTTP {status}."
                    )

                content_type = (
                    response.headers.get("Content-Type", "")
                    .split(";")[0]
                    .strip()
                    .lower()
                )
                if content_type not in ALLOWED_CONTENT_TYPES:
                    raise BrowserError(
                        "This content type cannot be browsed."
                    )

                if download and content_type not in DOWNLOAD_TYPES:
                    raise BrowserError(
                        "This file type cannot be retrieved."
                    )

                chunks = []
                total = 0
                truncated = False
                for chunk in response.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    chunks.append(chunk)
                    total += len(chunk)
                    if total >= max_bytes:
                        truncated = True
                        break

                content = b"".join(chunks)[:max_bytes]
                encoding = response.encoding or "utf-8"

                page = cls.parse_page(
                    content,
                    url=current_url,
                    content_type=content_type,
                    encoding=encoding,
                    truncated=truncated,
                    is_download=download,
                )
                page.status = status
                return page
            finally:
                close = getattr(response, "close", None)
                if callable(close):
                    close()

        raise BrowserError("Too many redirects.")

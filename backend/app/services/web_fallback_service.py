import logging
from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote, urlparse

import requests
from lxml import html

from app.services.gemini_service import GeminiService
from app.services.research_service import (
    authoritative_domain_indicator,
    normalize_url,
    quality_label,
)

logger = logging.getLogger(__name__)

DDG_HTML_URL = "https://html.duckduckgo.com/html/"
MAX_RESULTS = 8
MAX_QUERY_CHARS = 300
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


def _extract_current_question(prompt):
    marker = "Current question:\n"
    if marker in prompt:
        return prompt.rsplit(marker, 1)[-1].strip()
    return (prompt or "").strip()


def _unwrap_ddg_url(href):
    if not href:
        return None
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in (parsed.hostname or "") and parsed.path.startswith("/l/"):
        uddg = parse_qs(parsed.query).get("uddg")
        if uddg:
            return normalize_url(unquote(uddg[0]))
    return normalize_url(href)


def _search_duckduckgo(query, timeout=10):
    response = requests.post(
        DDG_HTML_URL,
        data={"q": query[:MAX_QUERY_CHARS]},
        headers={"User-Agent": USER_AGENT},
        timeout=timeout,
    )
    response.raise_for_status()

    doc = html.fromstring(response.text)
    results = []
    seen_urls = set()

    for node in doc.xpath("//div[contains(@class, 'result')]"):
        link_nodes = node.xpath(".//a[contains(@class, 'result__a')]")
        if not link_nodes:
            continue
        link = link_nodes[0]
        url = _unwrap_ddg_url(link.get("href"))
        if not url or url in seen_urls:
            continue

        title = " ".join(link.text_content().split())
        snippet_nodes = node.xpath(".//*[contains(@class, 'result__snippet')]")
        snippet = (
            " ".join(snippet_nodes[0].text_content().split())
            if snippet_nodes
            else ""
        )

        parsed = urlparse(url)
        domain = (parsed.hostname or "").lower()
        if domain.startswith("www."):
            domain = domain[4:]

        seen_urls.add(url)
        results.append({
            "title": title or url,
            "url": url,
            "domain": domain,
            "snippet": snippet,
            "authoritative": authoritative_domain_indicator(domain),
            "quality": quality_label(domain, parsed.scheme == "https"),
        })
        if len(results) >= MAX_RESULTS:
            break

    return results


class WebFallbackService:
    """Free live web search fallback when Google Search grounding is unavailable."""

    @staticmethod
    def search(query, timeout=10):
        """Return DuckDuckGo results for a query (no API key)."""
        return _search_duckduckgo(query, timeout=timeout)

    @staticmethod
    def generate_response(prompt, research_mode=False):
        query = _extract_current_question(prompt)
        if not query:
            raise ValueError("Empty search query.")

        items = _search_duckduckgo(query)
        if not items:
            raise RuntimeError("DuckDuckGo returned no search results.")

        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        evidence_lines = []
        sources = []
        citations = []

        for idx, item in enumerate(items, start=1):
            evidence_lines.append(
                f"[{idx}] {item['title']} ({item['url']})\n"
                f"Snippet: {item['snippet']}"
            )
            sources.append({
                "title": item["title"],
                "url": item["url"],
                "domain": item["domain"],
                "quality": item["quality"],
                "authoritative": item["authoritative"],
            })
            citations.append({
                "source_index": idx,
                "title": item["title"],
                "url": item["url"],
                "domain": item["domain"],
            })

        mode_note = (
            "Provide a thorough, multi-source research synthesis comparing "
            "the sources and citing them like [1], [2]."
            if research_mode
            else "Answer directly and concisely using the live search results "
            "and cite sources like [1], [2]."
        )

        grounded_prompt = (
            f"Current UTC date and time: {now_utc}\n"
            "You have live web search results below. Use them (and the exact "
            "current UTC time above if the user asks for current time/date in "
            "any timezone) to answer accurately.\n"
            f"{mode_note}\n\n"
            "Live web search results:\n"
            + "\n\n".join(evidence_lines)
            + f"\n\nUser request:\n{prompt}"
        )

        plain = GeminiService.generate_response(grounded_prompt)
        return {
            "success": True,
            "provider": "gemini",
            "model": plain["model"],
            "answer": plain["answer"],
            "grounded": True,
            "sources": sources,
            "citations": citations,
            "search_queries": [query],
            "search_provider": "duckduckgo",
        }

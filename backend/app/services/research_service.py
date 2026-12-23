import logging
import time
from dataclasses import replace
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from flask import current_app
from google.genai import types

from app.services.gemini_service import (
    GeminiProviderError,
    GeminiService,
    cache_get,
    cache_set,
    create_client,
    create_resilient_client,
    model_chain,
)
from app.services.provider_resilience import (
    CATEGORY_EMPTY_RESPONSE,
    CATEGORY_UNKNOWN,
    OPERATION_RESEARCH,
    PROVIDER_GEMINI,
    classify_provider_failure,
    get_registry,
    make_failure,
    resolve_gemini_timeout_ms,
    retry_after_failure,
)

logger = logging.getLogger(__name__)

MAX_SOURCES = 12
MAX_CITATIONS = 25
MAX_QUERIES = 10
MAX_SUGGESTION_CHARS = 100000

# Tracking parameters add no identity to a source and would defeat deduping.
TRACKING_PARAMS = {
    "fbclid",
    "gclid",
    "igshid",
    "mc_cid",
    "mc_eid",
    "ref",
    "ref_src",
    "source",
}

# Domains that commonly provide primary or authoritative information.
# This is a heuristic list, not a guarantee that every page is accurate.
TRUSTED_DOMAIN_SUFFIXES = (
    ".gov",
    ".gov.uk",
    ".gov.il",
    ".edu",
    ".ac.uk",
    ".europa.eu",
    ".who.int",
    ".un.org",
    ".nasa.gov",
    ".nature.com",
    ".science.org",
    ".ieee.org",
    ".acm.org",
)

RESEARCH_INSTRUCTION = (
    "You are ChatGenius AI in deep research mode. Use Google Search to "
    "gather multiple sources. Compare what they report, note where they "
    "agree and where they conflict, distinguish established facts from "
    "uncertainty, and cite the sources you used. If sources contradict each "
    "other, state the conflict explicitly instead of picking one silently. "
    "If the retrieved evidence does not support a claim, say the evidence is "
    "insufficient. Do not invent sources, dates, statistics or quotes."
)


def get_field(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _source_domain(url):
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def normalize_url(url):
    """Return a canonical http(s) URL, or None when unusable."""
    if not isinstance(url, str):
        return None

    raw = url.strip()
    if not raw:
        return None

    try:
        parsed = urlparse(raw)
    except ValueError:
        return None

    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return None

    host = (parsed.hostname or "").lower()
    if not host:
        return None

    try:
        port = parsed.port
    except ValueError:
        return None

    if port and not (
        (scheme == "http" and port == 80)
        or (scheme == "https" and port == 443)
    ):
        host = f"{host}:{port}"

    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/")

    try:
        query_pairs = [
            (key, value)
            for key, value in parse_qsl(
                parsed.query, keep_blank_values=True
            )
            if not key.lower().startswith("utm_")
            and key.lower() not in TRACKING_PARAMS
        ]
    except ValueError:
        query_pairs = []

    return urlunparse((
        scheme,
        host,
        path,
        "",
        urlencode(query_pairs),
        "",
    ))


def authoritative_domain_indicator(domain):
    if not domain:
        return False
    return any(
        domain == suffix.lstrip(".") or domain.endswith(suffix)
        for suffix in TRUSTED_DOMAIN_SUFFIXES
    )


def quality_label(domain, https):
    if authoritative_domain_indicator(domain):
        return "authoritative_domain"
    if https:
        return "secure_connection"
    return "unverified_transport"


def _clean_text(value, limit=None):
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    return text[:limit] if limit else text


def _extract_chunk_web(chunks):
    """Yield (chunk, web) pairs that carry a usable URL."""
    entries = []
    for chunk in chunks:
        web = get_field(chunk, "web")
        if not web:
            continue

        url = normalize_url(get_field(web, "uri"))
        if not url:
            continue

        entries.append((chunk, web, url))

    return entries


def _build_sources(entries):
    sources = []
    seen = set()

    for _, web, url in entries:
        if url in seen:
            continue
        seen.add(url)

        domain = _source_domain(url)
        https = url.startswith("https://")
        title = _clean_text(get_field(web, "title"), 300) or url

        sources.append({
            "title": title,
            "url": url,
            "domain": domain,
            "https": https,
            "authoritative_domain_indicator": (
                authoritative_domain_indicator(domain)
            ),
            "quality_label": quality_label(domain, https),
            # Gemini's URL citation annotation does not guarantee a
            # publication date, so it is never invented.
            "publication_date": None,
        })

        if len(sources) >= MAX_SOURCES:
            break

    return sources


def _build_citations(supports, chunks):
    citations = []
    seen = set()

    for support in supports:
        segment = get_field(support, "segment")
        cited_text = _clean_text(get_field(segment, "text"), 500)

        indices = get_field(support, "grounding_chunk_indices") or []

        for index in indices:
            if not isinstance(index, int):
                continue
            if index < 0 or index >= len(chunks):
                continue

            web = get_field(chunks[index], "web")
            url = normalize_url(get_field(web, "uri"))
            if not url:
                continue

            key = (cited_text, url)
            if key in seen:
                continue
            seen.add(key)

            citations.append({
                "cited_text": cited_text or "Supporting citation",
                "title": _clean_text(get_field(web, "title"), 300) or url,
                "url": url,
            })

            if len(citations) >= MAX_CITATIONS:
                return citations

    return citations


def _build_queries(metadata):
    queries = get_field(metadata, "web_search_queries") or []

    cleaned = []
    for query in queries:
        text = _clean_text(query, 300)
        if text and text not in cleaned:
            cleaned.append(text)

    return cleaned[:MAX_QUERIES]


def _build_suggestions(metadata):
    entry_point = get_field(metadata, "search_entry_point")
    rendered = get_field(entry_point, "rendered_content")

    if not isinstance(rendered, str) or not rendered.strip():
        return []

    # Google requires this HTML to be displayed as supplied, so it is passed
    # through unchanged and rendered inside a sandboxed iframe.
    return [rendered[:MAX_SUGGESTION_CHARS]]


def classify_evidence(sources):
    """Count distinct domains, not raw links."""
    domains = {
        source["domain"]
        for source in sources
        if source.get("domain")
    }
    independent_domain_count = len(domains)

    if independent_domain_count >= 3:
        evidence_level = "multiple_domains"
    elif independent_domain_count == 2:
        evidence_level = "two_domains"
    elif independent_domain_count == 1:
        evidence_level = "single_domain"
    else:
        evidence_level = "no_citations"

    return independent_domain_count, evidence_level


def _research_config():
    return types.GenerateContentConfig(
        system_instruction=(
            "You are ChatGenius AI. Answer research questions using Google "
            "Search. Base every factual statement on retrieved sources, and "
            "cite them. Surface disagreements between sources rather than "
            "hiding them. Never fabricate a source, date or quotation."
        ),
        tools=[types.Tool(google_search=types.GoogleSearch())],
    )


class ResearchService:
    @staticmethod
    def _build_result(answer, model, metadata):
        chunks = get_field(metadata, "grounding_chunks") or []
        supports = get_field(metadata, "grounding_supports") or []

        entries = _extract_chunk_web(chunks)
        sources = _build_sources(entries)
        citations = _build_citations(supports, chunks)
        search_queries = _build_queries(metadata)
        search_suggestions = _build_suggestions(metadata)

        independent_domain_count, evidence_level = classify_evidence(sources)

        return {
            "success": True,
            "provider": "gemini",
            "model": model,
            "answer": answer,
            "research_mode": True,
            # Only claim grounding when Gemini actually returned search or
            # citation metadata for this answer.
            "grounded": bool(sources or citations or search_queries),
            "sources": sources,
            "citations": citations,
            "source_count": len(sources),
            "independent_domain_count": independent_domain_count,
            "evidence_level": evidence_level,
            "search_queries": search_queries,
            "search_suggestions": search_suggestions,
            "verification_status": "citation_metadata_reviewed",
        }

    @staticmethod
    def research(prompt):
        """Run one grounded multi-source research request."""
        if not current_app.config.get("GEMINI_ENABLED", False):
            raise RuntimeError("Gemini integration is disabled.")

        api_key = current_app.config.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("Gemini API key is not configured.")

        public_message = "Gemini research is temporarily unavailable."

        cached = cache_get("research", prompt)
        if cached is not None:
            return {**cached, "cached": True}

        timeout_ms = resolve_gemini_timeout_ms(OPERATION_RESEARCH)

        registry = get_registry()
        denied = registry.before_call(PROVIDER_GEMINI, OPERATION_RESEARCH)
        if denied is not None:
            failure = replace(denied, public_message=public_message)
            logger.warning(
                "Gemini research blocked by circuit breaker "
                "(category=%s)",
                failure.category,
            )
            raise GeminiProviderError(
                public_message, failure=failure
            ) from None

        client = create_resilient_client(
            api_key,
            timeout_ms,
            operation=OPERATION_RESEARCH,
            public_message=public_message,
            error_logger=logger,
            client_factory=create_client,
        )
        config = _research_config()
        contents = f"{RESEARCH_INSTRUCTION}\n\nResearch question:\n{prompt}"

        retries_used = 0
        first_call_allowed = True
        last_failure = None
        stop_chain = False

        for model in model_chain():
            while True:
                if first_call_allowed:
                    first_call_allowed = False
                else:
                    denied = registry.before_call(
                        PROVIDER_GEMINI, OPERATION_RESEARCH
                    )
                    if denied is not None:
                        last_failure = denied
                        stop_chain = True
                        break

                started = time.monotonic()
                try:
                    response = client.models.generate_content(
                        model=model,
                        contents=contents,
                        config=config,
                    )
                except Exception as error:
                    info = classify_provider_failure(
                        PROVIDER_GEMINI,
                        error,
                        operation=OPERATION_RESEARCH,
                    )
                    registry.record_failure(
                        PROVIDER_GEMINI,
                        info,
                        latency_ms=(time.monotonic() - started) * 1000,
                    )
                    last_failure = info
                    logger.warning(
                        "Research model %s failed (%s, category=%s); "
                        "trying next attempt",
                        model,
                        type(error).__name__,
                        info.category,
                    )
                    if retry_after_failure(
                        PROVIDER_GEMINI, info, retries_used
                    ):
                        retries_used += 1
                        continue
                    if not info.model_failover:
                        stop_chain = True
                    break

                registry.record_success(
                    PROVIDER_GEMINI,
                    latency_ms=(time.monotonic() - started) * 1000,
                    operation=OPERATION_RESEARCH,
                )
                answer = (getattr(response, "text", None) or "").strip()
                if not answer:
                    info = make_failure(
                        PROVIDER_GEMINI,
                        CATEGORY_EMPTY_RESPONSE,
                        OPERATION_RESEARCH,
                    )
                    registry.record_failure(PROVIDER_GEMINI, info)
                    last_failure = info
                    logger.warning(
                        "Research model %s returned an empty response; "
                        "trying next model",
                        model,
                    )
                    break

                candidates = getattr(response, "candidates", None) or []
                metadata = (
                    getattr(candidates[0], "grounding_metadata", None)
                    if candidates
                    else None
                )

                result = ResearchService._build_result(answer, model, metadata)
                cache_set("research", prompt, result)
                return {**result, "cached": False}

            if stop_chain:
                break

        # Never expose provider error details to the frontend or logs.
        if last_failure is None:
            last_failure = make_failure(
                PROVIDER_GEMINI,
                CATEGORY_UNKNOWN,
                OPERATION_RESEARCH,
                public_message=public_message,
            )
        failure = replace(last_failure, public_message=public_message)
        logger.warning(
            "Research failed on every model (category=%s)",
            failure.category,
        )
        raise GeminiProviderError(public_message, failure=failure) from None

    @staticmethod
    def as_research_report(result, verification_status):
        """Attach research metadata to a non-Gemini evidence source."""
        sources = result.get("sources") or []
        independent_domain_count, evidence_level = classify_evidence(
            sources
        )

        return {
            **result,
            "research_mode": True,
            "citations": result.get("citations") or [],
            "source_count": len(sources),
            "independent_domain_count": independent_domain_count,
            "evidence_level": evidence_level,
            "search_suggestions": result.get("search_suggestions") or [],
            "verification_status": verification_status,
        }

    @staticmethod
    def generate_unverified(prompt):
        """Wrap a plain model answer as an explicitly unverified report.

        Used only when grounded research is unavailable. The report keeps the
        research response shape so the UI still shows the evidence warning.
        """
        plain = GeminiService.generate_response(prompt)

        return {
            **plain,
            "research_mode": True,
            "grounded": False,
            "sources": [],
            "citations": [],
            "source_count": 0,
            "independent_domain_count": 0,
            "evidence_level": "no_citations",
            "search_queries": [],
            "search_suggestions": [],
            "verification_status": "ungrounded_fallback",
            "search_failed": True,
        }

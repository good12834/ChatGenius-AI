"""Centralized provider failure classification and resilience policies.

Phase 12.7.4.  Every AI provider call (Ollama or Gemini) classifies failures
through this module so retry, timeout, rate-limit, circuit-breaker and
fallback decisions stay consistent across services.

Security rule: raw provider errors may be inspected to determine a category,
but they are never returned from this module, logged, or stored in health
state.  Only sanitized categories, bounded metadata and provider-neutral
public messages leave this module.
"""

from __future__ import annotations

import os
import random
import re
import threading
import time
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, Optional

try:  # pragma: no cover - flask is always present in the app runtime
    from flask import current_app, has_app_context
except Exception:  # pragma: no cover
    current_app = None

    def has_app_context():  # type: ignore
        return False


PROVIDER_OLLAMA = "ollama"
PROVIDER_GEMINI = "gemini"
SUPPORTED_PROVIDERS = (PROVIDER_OLLAMA, PROVIDER_GEMINI)

CATEGORY_AUTH = "auth"
CATEGORY_QUOTA_EXHAUSTED = "quota_exhausted"
CATEGORY_RATE_LIMIT = "rate_limit"
CATEGORY_TIMEOUT = "timeout"
CATEGORY_UNAVAILABLE_MODEL = "unavailable_model"
CATEGORY_SERVER_ERROR = "server_error"
CATEGORY_CONNECTION = "connection"
CATEGORY_INVALID_REQUEST = "invalid_request"
CATEGORY_DISABLED = "disabled"
CATEGORY_CONFIGURATION = "configuration"
CATEGORY_EMPTY_RESPONSE = "empty_response"
CATEGORY_STREAM_INTERRUPTED = "stream_interrupted"
CATEGORY_CIRCUIT_OPEN = "circuit_open"
CATEGORY_UNKNOWN = "unknown"

OPERATION_CHAT = "chat"
OPERATION_GENERATE = "generate"
OPERATION_STREAM = "stream"
OPERATION_SEARCH = "search"
OPERATION_RESEARCH = "research"
OPERATION_EMBED = "embed"

# Categories that mean the provider itself is unhealthy (for health state).
_TRANSIENT_CATEGORIES = {
    CATEGORY_RATE_LIMIT,
    CATEGORY_TIMEOUT,
    CATEGORY_SERVER_ERROR,
    CATEGORY_CONNECTION,
}
_RETRYABLE_CATEGORIES = set(_TRANSIENT_CATEGORIES)
_MODEL_FAILOVER_CATEGORIES = {
    CATEGORY_RATE_LIMIT,
    CATEGORY_QUOTA_EXHAUSTED,
    CATEGORY_TIMEOUT,
    CATEGORY_UNAVAILABLE_MODEL,
    CATEGORY_SERVER_ERROR,
    CATEGORY_EMPTY_RESPONSE,
}
_FALLBACK_ELIGIBLE_CATEGORIES = {
    CATEGORY_AUTH,
    CATEGORY_RATE_LIMIT,
    CATEGORY_QUOTA_EXHAUSTED,
    CATEGORY_TIMEOUT,
    CATEGORY_UNAVAILABLE_MODEL,
    CATEGORY_SERVER_ERROR,
    CATEGORY_CONNECTION,
    CATEGORY_EMPTY_RESPONSE,
    CATEGORY_CIRCUIT_OPEN,
    CATEGORY_DISABLED,
    CATEGORY_CONFIGURATION,
}


def _setting(key: str, default: Any = None) -> Any:
    """Read a Flask app config value with an environment fallback."""
    if has_app_context() and current_app is not None:
        value = current_app.config.get(key)
        if value is not None:
            return value
    return os.getenv(key, default)


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _setting_bool(key: str, default: bool = False) -> bool:
    value = _setting(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if value is None:
        return default
    return bool(value)


@dataclass(frozen=True)
class ProviderFailureInfo:
    """Sanitized description of a provider failure."""

    provider: str
    category: str
    public_message: str
    retryable: bool = False
    model_failover: bool = False
    fallback_eligible: bool = False
    status_code: Optional[int] = None
    retry_after_seconds: Optional[float] = None
    partial: bool = False
    operation: str = ""
    attempts: int = 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "category": self.category,
            "retryable": self.retryable,
            "fallback_eligible": self.fallback_eligible,
            "model_failover": self.model_failover,
            "status_code": self.status_code,
            "retry_after_seconds": self.retry_after_seconds,
            "partial": self.partial,
            "operation": self.operation,
            "attempts": self.attempts,
        }


class ProviderCallError(RuntimeError):
    """Sanitized provider error carrying structured failure metadata."""

    def __init__(self, info: ProviderFailureInfo):
        self.failure = info
        super().__init__(info.public_message)


@dataclass(frozen=True)
class ProviderTimeoutPolicy:
    provider: str
    operation: str
    timeout_ms: int
    connect_timeout_seconds: float
    total_timeout_seconds: float


@dataclass(frozen=True)
class ProviderRetryPolicy:
    provider: str
    max_retries: int
    base_delay_seconds: float
    max_delay_seconds: float
    jitter: float
    max_retry_after_seconds: float


def _default_public_message(
    provider: str,
    category: str,
    operation: str = OPERATION_CHAT,
) -> str:
    if provider == PROVIDER_GEMINI:
        if operation == OPERATION_SEARCH:
            return "Gemini search is temporarily unavailable."
        if operation == OPERATION_RESEARCH:
            return "Gemini research is temporarily unavailable."
        if category == CATEGORY_STREAM_INTERRUPTED:
            return "Gemini stream was interrupted."
        return "Gemini is temporarily unavailable."

    if provider == PROVIDER_OLLAMA:
        if category == CATEGORY_TIMEOUT:
            return (
                "Ollama request timed out. The local model is still "
                "thinking; try a shorter question, pick a smaller model, "
                "or increase AI_REQUEST_TIMEOUT."
            )
        if category == CATEGORY_CONNECTION:
            return "Could not connect to Ollama. Make sure Ollama is running."
        if category == CATEGORY_STREAM_INTERRUPTED:
            return "Ollama stream was interrupted."
        if category == CATEGORY_EMPTY_RESPONSE:
            return "Ollama returned an empty response."
        if category == CATEGORY_CIRCUIT_OPEN:
            return "Ollama is temporarily unavailable."
        if category in (
            CATEGORY_UNAVAILABLE_MODEL,
            CATEGORY_SERVER_ERROR,
            CATEGORY_INVALID_REQUEST,
            CATEGORY_AUTH,
            CATEGORY_CONFIGURATION,
        ):
            return (
                "Ollama could not complete the request. Check that the "
                "selected model is installed."
            )
        return "Ollama request failed. Make sure Ollama is running."

    return "The AI provider is temporarily unavailable."


def make_failure(
    provider: str,
    category: str,
    operation: str = OPERATION_CHAT,
    *,
    public_message: Optional[str] = None,
    status_code: Optional[int] = None,
    retry_after_seconds: Optional[float] = None,
    partial: bool = False,
    attempts: int = 1,
) -> ProviderFailureInfo:
    category = category or CATEGORY_UNKNOWN
    if partial and category == CATEGORY_STREAM_INTERRUPTED:
        retryable = False
    else:
        retryable = category in _RETRYABLE_CATEGORIES
    return ProviderFailureInfo(
        provider=provider,
        category=category,
        public_message=public_message
        or _default_public_message(provider, category, operation),
        retryable=retryable,
        model_failover=(
            category in _MODEL_FAILOVER_CATEGORIES
            and not (partial and category == CATEGORY_STREAM_INTERRUPTED)
        ),
        fallback_eligible=category in _FALLBACK_ELIGIBLE_CATEGORIES,
        status_code=status_code,
        retry_after_seconds=retry_after_seconds,
        partial=partial,
        operation=operation,
        attempts=max(1, attempts),
    )


def _status_code_from_error(error: BaseException) -> Optional[int]:
    for attr in ("status_code", "http_status"):
        value = getattr(error, attr, None)
        if isinstance(value, int) and 100 <= value <= 599:
            return value
    response = getattr(error, "response", None)
    if response is not None:
        value = getattr(response, "status_code", None)
        if isinstance(value, int) and 100 <= value <= 599:
            return value
    code = getattr(error, "code", None)
    if isinstance(code, int) and 100 <= code <= 599:
        return code
    if isinstance(code, str):
        try:
            parsed = int(code)
            if 100 <= parsed <= 599:
                return parsed
        except ValueError:
            pass
    # Last-resort bounded scan of the exception text (never returned/logged).
    match = re.search(
        r"(?:http\s*|status(?:\s*code)?[\s:=]+)?([45]\d\d)\b",
        str(error or "")[:1200],
        re.IGNORECASE,
    )
    if match:
        return int(match.group(1))
    return None


def _retry_after_from_error(error: BaseException) -> Optional[float]:
    candidates = []
    headers = getattr(error, "headers", None)
    response = getattr(error, "response", None)
    if headers is None and response is not None:
        headers = getattr(response, "headers", None)
    if headers is not None:
        try:
            value = headers.get("retry-after") or headers.get("Retry-After")
            candidates.append(value)
        except Exception:
            pass

    for attr in ("retry_after", "retry_after_seconds"):
        value = getattr(error, attr, None)
        if value is not None:
            candidates.append(value)

    text = str(error or "")[:1200]
    candidates.extend(
        re.findall(
            r"retry[-_ ]?after[\s:=]+(\d+(?:\.\d+)?)",
            text,
            re.IGNORECASE,
        )
    )
    candidates.extend(
        re.findall(
            r"try again in\s+(\d+(?:\.\d+)?)\s*(?:s|sec|seconds)?",
            text,
            re.IGNORECASE,
        )
    )

    for value in candidates:
        if value is None:
            continue
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            continue
        if seconds >= 0:
            return min(seconds, 300.0)
    return None


def classify_provider_failure(
    provider: str,
    error: BaseException,
    *,
    operation: str = OPERATION_CHAT,
    partial: bool = False,
    status_code: Optional[int] = None,
    attempts: int = 1,
) -> ProviderFailureInfo:
    """Classify an exception into one sanitized provider-failure category."""
    existing = getattr(error, "failure", None)
    if isinstance(existing, ProviderFailureInfo):
        if existing.provider == provider:
            if partial and not existing.partial:
                return replace(
                    existing,
                    category=CATEGORY_STREAM_INTERRUPTED,
                    public_message=_default_public_message(
                        provider, CATEGORY_STREAM_INTERRUPTED, operation
                    ),
                    retryable=False,
                    model_failover=False,
                    fallback_eligible=False,
                    partial=True,
                    operation=operation or existing.operation,
                    attempts=attempts,
                )
            return replace(
                existing,
                public_message=existing.public_message
                or _default_public_message(
                    provider, existing.category, operation
                ),
                operation=operation or existing.operation,
                attempts=max(attempts, existing.attempts),
            )
        return make_failure(
            provider,
            existing.category,
            operation,
            public_message=_default_public_message(
                provider, existing.category, operation
            ),
            status_code=existing.status_code,
            retry_after_seconds=existing.retry_after_seconds,
            partial=existing.partial or partial,
            attempts=max(attempts, existing.attempts),
        )

    error_type = type(error).__name__
    name_lower = error_type.lower()
    text = str(error or "")[:2000].lower()
    status = status_code if status_code is not None else _status_code_from_error(error)
    retry_after = _retry_after_from_error(error)

    # A stream that already delivered tokens must never be retried or
    # transparently switched to another provider.
    if partial:
        return make_failure(
            provider,
            CATEGORY_STREAM_INTERRUPTED,
            operation,
            status_code=status,
            retry_after_seconds=retry_after,
            partial=True,
            attempts=attempts,
        )

    if (
        "integration is disabled" in text
        or "gemini is disabled" in text
        or "provider is disabled" in text
        or name_lower in ("disabledprovidererror",)
    ):
        category = CATEGORY_DISABLED
    elif (
        "api key is not configured" in text
        or "not configured" in text
        or "missing api key" in text
        or "api_key is not set" in text
    ):
        category = CATEGORY_CONFIGURATION
    elif (
        "quota" in text
        or "insufficient_quota" in text
        or "billing" in text
        or "credit balance" in text
    ) and status in (402, 403, 429):
        category = CATEGORY_QUOTA_EXHAUSTED
    elif (
        status in (401, 403)
        or "unauthenticated" in text
        or "unauthorized" in text
        or "invalid api key" in text
        or "api_key_invalid" in text
        or "invalid_api_key" in text
        or "permission_denied" in text
        or "authentication" in text
        or "forbidden" in text
    ):
        category = CATEGORY_AUTH
    elif (
        status == 429
        or "rate limit" in text
        or "rate_limit" in text
        or "ratelimit" in text
        or "too many requests" in text
        or "resource_exhausted" in text
        or "too_many_requests" in text
    ):
        category = CATEGORY_RATE_LIMIT
    elif (
        status == 402
        or "quota" in text
        or "insufficient_quota" in text
        or "billing" in text
    ):
        category = CATEGORY_QUOTA_EXHAUSTED
    elif (
        isinstance(error, TimeoutError)
        or "timeout" in name_lower
        or "timed out" in text
        or "timeout" in text
        or "deadline exceeded" in text
        or "deadlineexceeded" in name_lower
    ):
        category = CATEGORY_TIMEOUT
    elif (
        status == 404
        or "model not found" in text
        or "model_not_found" in text
        or "not found" in text
        or "try pulling" in text
        or "is not installed" in text
        or "does not exist" in text
        or "unknown model" in text
    ):
        category = CATEGORY_UNAVAILABLE_MODEL
    elif (
        status in (500, 502, 503, 504)
        or (status is not None and status >= 500)
        or "service unavailable" in text
        or "serviceunavailable" in name_lower
        or "internal server error" in text
        or "internalservererror" in name_lower
        or "bad gateway" in text
        or "gateway timeout" in text
        or "overloaded" in text
        or "server error" in text
    ):
        category = CATEGORY_SERVER_ERROR
    elif (
        "connect" in name_lower
        or "connection" in text
        or "connection refused" in text
        or "failed to connect" in text
        or "could not connect" in text
        or "name or service not known" in text
        or "network is unreachable" in text
        or "newconnectionerror" in name_lower
    ):
        category = CATEGORY_CONNECTION
    elif (
        status in (400, 405, 409, 415, 422)
        or "invalid argument" in text
        or "invalid_argument" in text
        or "bad request" in text
        or "invalid_request" in text
    ):
        category = CATEGORY_INVALID_REQUEST
    elif "empty response" in text or "returned an empty" in text:
        category = CATEGORY_EMPTY_RESPONSE
    elif error_type == "GeminiProviderError":
        # A sanitized service-level error without metadata still represents a
        # transient provider failure; treat it as retryable for auto fallback.
        category = CATEGORY_SERVER_ERROR
    else:
        category = CATEGORY_UNKNOWN

    return make_failure(
        provider,
        category,
        operation,
        status_code=status,
        retry_after_seconds=retry_after,
        partial=partial,
        attempts=attempts,
    )


class _HTTPStatusFailure(Exception):
    """Bounded HTTP failure carrier used only for classification."""

    def __init__(
        self,
        status_code: int,
        body: str = "",
        headers: Optional[Any] = None,
    ):
        self.status_code = status_code
        self.headers = headers
        super().__init__(body or f"http status {status_code}")


def classify_http_failure(
    provider: str,
    status_code: int,
    *,
    body: str = "",
    headers: Optional[Any] = None,
    operation: str = OPERATION_CHAT,
    public_message: Optional[str] = None,
) -> ProviderFailureInfo:
    """Classify a non-200 HTTP response without exposing its body."""
    failure = _HTTPStatusFailure(
        int(status_code),
        str(body or "")[:2000],
        headers,
    )
    info = classify_provider_failure(
        provider,
        failure,
        operation=operation,
        status_code=int(status_code),
    )
    parsed_retry_after = _retry_after_from_error(failure)
    if parsed_retry_after is not None and info.retry_after_seconds is None:
        info = replace(info, retry_after_seconds=parsed_retry_after)
    if public_message is not None:
        info = replace(info, public_message=public_message)
    return info


def fallback_allowed(
    info: ProviderFailureInfo,
    *,
    allow_fallback: bool,
    fallback_enabled: Optional[bool] = None,
    target_enabled: Optional[bool] = None,
) -> bool:
    """Whether an auto-mode Gemini failure may fall back to local Ollama.

    Explicit provider selections pass ``allow_fallback=False`` and can never
    fall through to another provider. Partial stream failures are never
    eligible because a second provider would duplicate delivered tokens.
    """
    if not allow_fallback or info.partial or not info.fallback_eligible:
        return False
    if info.provider != PROVIDER_GEMINI:
        return False
    if fallback_enabled is None:
        fallback_enabled = _setting_bool("AI_FALLBACK_ENABLED", True)
    if not fallback_enabled:
        return False
    if target_enabled is None:
        target_enabled = _setting_bool("OLLAMA_ENABLED", True)
    return bool(target_enabled)


def get_timeout_policy(
    provider: str,
    operation: str = OPERATION_CHAT,
) -> ProviderTimeoutPolicy:
    """Return the configured, bounded timeout policy for a provider call."""
    provider = (provider or "").lower()
    operation = operation or OPERATION_CHAT

    if provider == PROVIDER_GEMINI:
        explicit_key = (
            "PROVIDER_TIMEOUT_GEMINI_RESEARCH_MS"
            if operation == OPERATION_RESEARCH
            else "PROVIDER_TIMEOUT_GEMINI_MS"
        )
        explicit = _as_int(_setting(explicit_key, 0) or 0, 0)
        if operation == OPERATION_RESEARCH:
            legacy = _as_int(
                _setting("GEMINI_RESEARCH_TIMEOUT_MS", 0) or 0, 0
            )
            if legacy <= 0:
                legacy = _as_int(_setting("GEMINI_TIMEOUT_MS", 60000), 60000)
        else:
            legacy = _as_int(_setting("GEMINI_TIMEOUT_MS", 120000), 120000)
        timeout_ms = explicit if explicit > 0 else legacy
        timeout_ms = int(_clamp(timeout_ms, 100, 600000))
        return ProviderTimeoutPolicy(
            provider=provider,
            operation=operation,
            timeout_ms=timeout_ms,
            connect_timeout_seconds=timeout_ms / 1000.0,
            total_timeout_seconds=timeout_ms / 1000.0,
        )

    if provider == PROVIDER_OLLAMA:
        total_explicit = _as_int(
            _setting("PROVIDER_TIMEOUT_OLLAMA_SECONDS", 0) or 0, 0
        )
        if total_explicit > 0:
            total_seconds = total_explicit
        else:
            total_seconds = _as_int(
                _setting(
                    "AI_REQUEST_TIMEOUT",
                    _setting("OLLAMA_TIMEOUT", 180),
                ),
                180,
            )
        total_seconds = int(_clamp(total_seconds, 1, 3600))
        connect_seconds = _as_float(
            _setting("PROVIDER_TIMEOUT_OLLAMA_CONNECT_SECONDS", 10), 10
        )
        connect_seconds = _clamp(connect_seconds, 0.1, float(total_seconds))
        return ProviderTimeoutPolicy(
            provider=provider,
            operation=operation,
            timeout_ms=total_seconds * 1000,
            connect_timeout_seconds=connect_seconds,
            total_timeout_seconds=float(total_seconds),
        )

    total_seconds = 60.0
    return ProviderTimeoutPolicy(
        provider=provider,
        operation=operation,
        timeout_ms=int(total_seconds * 1000),
        connect_timeout_seconds=min(10.0, total_seconds),
        total_timeout_seconds=total_seconds,
    )


def resolve_gemini_timeout_ms(operation: str = OPERATION_CHAT) -> int:
    return get_timeout_policy(PROVIDER_GEMINI, operation).timeout_ms


def resolve_ollama_timeout_seconds(operation: str = OPERATION_CHAT) -> int:
    return int(get_timeout_policy(PROVIDER_OLLAMA, operation).total_timeout_seconds)


def resolve_ollama_connect_timeout_seconds(
    operation: str = OPERATION_CHAT,
) -> float:
    return get_timeout_policy(PROVIDER_OLLAMA, operation).connect_timeout_seconds


def get_retry_policy(provider: str = "") -> ProviderRetryPolicy:
    enabled = str(_setting("PROVIDER_RETRY_ENABLED", "true")).strip().lower()
    if enabled not in ("1", "true", "yes", "on"):
        max_retries = 0
    else:
        max_retries = _as_int(
            _setting("PROVIDER_RETRY_MAX_RETRIES", 1), 1
        )
        max_retries = int(_clamp(max_retries, 0, 5))

    base_ms = _as_int(
        _setting("PROVIDER_RETRY_BASE_DELAY_MS", 150), 150
    )
    max_ms = _as_int(
        _setting("PROVIDER_RETRY_MAX_DELAY_MS", 1000), 1000
    )
    base_ms = max(0, base_ms)
    max_ms = max(base_ms, max_ms)
    jitter = _as_float(_setting("PROVIDER_RETRY_JITTER", 0.2), 0.2)
    max_retry_after = _as_float(
        _setting("PROVIDER_RETRY_AFTER_MAX_SECONDS", 5), 5
    )
    return ProviderRetryPolicy(
        provider=provider,
        max_retries=max_retries,
        base_delay_seconds=base_ms / 1000.0,
        max_delay_seconds=max_ms / 1000.0,
        jitter=_clamp(jitter, 0.0, 1.0),
        max_retry_after_seconds=max(0.0, max_retry_after),
    )


def can_retry_failure(
    info: ProviderFailureInfo,
    retries_used: int,
    policy: Optional[ProviderRetryPolicy] = None,
) -> bool:
    """Whether a failed provider attempt may be retried."""
    policy = policy or get_retry_policy(info.provider)
    if info.partial or not info.retryable:
        return False
    if retries_used >= policy.max_retries:
        return False
    if (
        info.retry_after_seconds is not None
        and info.retry_after_seconds > policy.max_retry_after_seconds
    ):
        return False
    return True


def retry_delay_seconds(
    info: ProviderFailureInfo,
    retry_number: int,
    policy: Optional[ProviderRetryPolicy] = None,
    *,
    rng: Optional[Callable[[], float]] = None,
) -> float:
    """Compute bounded exponential backoff with jitter.

    ``retry_number`` is 1-based.  A provider supplied ``Retry-After`` value is
    honored only when it is within the configured retry ceiling.
    """
    policy = policy or get_retry_policy(info.provider)
    if info.retry_after_seconds is not None:
        delay = min(
            max(0.0, info.retry_after_seconds),
            policy.max_retry_after_seconds,
        )
        return _clamp(delay, 0.0, policy.max_delay_seconds)

    exponent = max(0, retry_number - 1)
    base = policy.base_delay_seconds * (2 ** exponent)
    base = min(base, policy.max_delay_seconds)
    if policy.jitter > 0 and base > 0:
        random_value = (rng or random.random)()
        random_value = _clamp(float(random_value), 0.0, 1.0)
        spread = base * policy.jitter
        base = base - spread + (2 * spread * random_value)
    return _clamp(base, 0.0, policy.max_delay_seconds)


def retry_after_failure(
    provider: str,
    info: ProviderFailureInfo,
    retries_used: int,
    *,
    rng: Optional[Callable[[], float]] = None,
    sleep_fn: Optional[Callable[[float], Any]] = None,
) -> bool:
    """Sleep once if a retry is allowed; return True when retried."""
    policy = get_retry_policy(provider)
    if not can_retry_failure(info, retries_used, policy):
        return False
    delay = retry_delay_seconds(
        info, retries_used + 1, policy, rng=rng
    )
    get_registry().record_retry(provider)
    if delay > 0:
        (sleep_fn or time.sleep)(delay)
    return True


@dataclass
class _ProviderHealthState:
    provider: str
    circuit_state: str = "closed"
    consecutive_failures: int = 0
    circuit_opens: int = 0
    open_until: float = 0.0
    half_open_probe_in_flight: bool = False
    requests_total: int = 0
    successes: int = 0
    failures: int = 0
    retries: int = 0
    fallbacks: int = 0
    blocked_calls: int = 0
    last_failure_category: Optional[str] = None
    last_success_at: Optional[float] = None
    last_failure_at: Optional[float] = None
    last_latency_ms: Optional[float] = None
    last_operation: Optional[str] = None


class ProviderHealthRegistry:
    """Thread-safe in-memory provider circuit breakers and health counters."""

    def __init__(self):
        self._lock = threading.Lock()
        self._states: Dict[str, _ProviderHealthState] = {
            provider: _ProviderHealthState(provider=provider)
            for provider in SUPPORTED_PROVIDERS
        }

    def _state(self, provider: str) -> _ProviderHealthState:
        provider = (provider or "").lower()
        state = self._states.get(provider)
        if state is None:
            state = _ProviderHealthState(provider=provider)
            self._states[provider] = state
        return state

    @staticmethod
    def _circuit_settings() -> tuple:
        threshold = int(
            _clamp(
                _as_int(
                    _setting("PROVIDER_CIRCUIT_FAILURE_THRESHOLD", 3), 3
                ),
                1,
                100,
            )
        )
        cooldown = _clamp(
            _as_float(
                _setting("PROVIDER_CIRCUIT_COOLDOWN_SECONDS", 30), 30
            ),
            0.1,
            3600.0,
        )
        return threshold, cooldown

    def before_call(
        self,
        provider: str,
        operation: str = OPERATION_CHAT,
    ) -> Optional[ProviderFailureInfo]:
        """Check the circuit. Returns failure info when the call is blocked."""
        provider = (provider or "").lower()
        threshold, cooldown = self._circuit_settings()
        now = time.monotonic()
        with self._lock:
            state = self._state(provider)
            state.last_operation = operation
            if state.circuit_state == "open":
                if now < state.open_until:
                    state.blocked_calls += 1
                    remaining = max(0.0, state.open_until - now)
                    return make_failure(
                        provider,
                        CATEGORY_CIRCUIT_OPEN,
                        operation,
                        retry_after_seconds=round(remaining, 3),
                    )
                # Cooldown elapsed: allow one half-open probe.
                state.circuit_state = "half_open"
                state.half_open_probe_in_flight = True
            elif state.circuit_state == "half_open":
                if state.half_open_probe_in_flight:
                    state.blocked_calls += 1
                    return make_failure(
                        provider,
                        CATEGORY_CIRCUIT_OPEN,
                        operation,
                        retry_after_seconds=cooldown,
                    )
                state.half_open_probe_in_flight = True
            state.requests_total += 1
        return None

    def record_success(
        self,
        provider: str,
        *,
        latency_ms: Optional[float] = None,
        operation: str = OPERATION_CHAT,
    ) -> None:
        provider = (provider or "").lower()
        with self._lock:
            state = self._state(provider)
            state.successes += 1
            state.consecutive_failures = 0
            state.circuit_state = "closed"
            state.open_until = 0.0
            state.half_open_probe_in_flight = False
            state.last_success_at = time.time()
            state.last_operation = operation
            if latency_ms is not None:
                state.last_latency_ms = round(max(0.0, latency_ms), 2)

    def record_failure(
        self,
        provider: str,
        info: ProviderFailureInfo,
        *,
        latency_ms: Optional[float] = None,
    ) -> None:
        provider = (provider or "").lower()
        threshold, cooldown = self._circuit_settings()
        now = time.monotonic()
        with self._lock:
            state = self._state(provider)
            state.failures += 1
            state.consecutive_failures += 1
            state.last_failure_category = info.category
            state.last_failure_at = time.time()
            state.last_operation = info.operation or state.last_operation
            if latency_ms is not None:
                state.last_latency_ms = round(max(0.0, latency_ms), 2)
            if state.circuit_state == "half_open" or (
                state.consecutive_failures >= threshold
            ):
                if state.circuit_state != "open":
                    state.circuit_opens += 1
                state.circuit_state = "open"
                state.open_until = now + cooldown
                state.half_open_probe_in_flight = False

    def record_retry(self, provider: str) -> None:
        provider = (provider or "").lower()
        with self._lock:
            self._state(provider).retries += 1

    def record_fallback(
        self,
        source_provider: str,
        target_provider: str,
        category: str = "",
    ) -> None:
        source_provider = (source_provider or "").lower()
        with self._lock:
            self._state(source_provider).fallbacks += 1

    def reset(self, provider: Optional[str] = None) -> None:
        with self._lock:
            if provider:
                key = provider.lower()
                self._states[key] = _ProviderHealthState(provider=key)
            else:
                for key in list(self._states.keys()):
                    self._states[key] = _ProviderHealthState(provider=key)

    def provider_snapshot(self, provider: str) -> Dict[str, Any]:
        provider = (provider or "").lower()
        threshold, cooldown = self._circuit_settings()
        now = time.monotonic()
        with self._lock:
            state = self._state(provider)
            if state.circuit_state == "open":
                retry_after = max(0.0, state.open_until - now)
            else:
                retry_after = 0.0
            completed = state.successes + state.failures
            success_rate = (
                round(state.successes / completed, 4)
                if completed
                else None
            )
            if state.circuit_state == "open":
                status = "circuit_open"
            elif state.circuit_state == "half_open":
                status = "recovering"
            elif state.consecutive_failures > 0:
                status = "degraded"
            elif state.successes:
                status = "healthy"
            else:
                status = "unknown"
            return {
                "provider": provider,
                "status": status,
                "circuit": {
                    "state": state.circuit_state,
                    "consecutive_failures": state.consecutive_failures,
                    "failure_threshold": threshold,
                    "cooldown_seconds": cooldown,
                    "retry_after_seconds": round(retry_after, 3),
                    "open_count": state.circuit_opens,
                },
                "requests": {
                    "total": state.requests_total,
                    "success": state.successes,
                    "failure": state.failures,
                    "retries": state.retries,
                    "fallbacks": state.fallbacks,
                    "blocked_by_circuit": state.blocked_calls,
                },
                "success_rate": success_rate,
                "last_failure_category": state.last_failure_category,
                "last_latency_ms": state.last_latency_ms,
                "last_success_at": state.last_success_at,
                "last_failure_at": state.last_failure_at,
                "last_operation": state.last_operation,
            }

    def snapshot(self) -> Dict[str, Any]:
        return {
            provider: self.provider_snapshot(provider)
            for provider in SUPPORTED_PROVIDERS
        }


_default_registry = ProviderHealthRegistry()


def init_provider_resilience(app) -> ProviderHealthRegistry:
    """Attach a fresh, app-local registry to a Flask application."""
    registry = ProviderHealthRegistry()
    app.extensions["provider_resilience"] = registry
    return registry


def get_registry() -> ProviderHealthRegistry:
    if has_app_context() and current_app is not None:
        registry = current_app.extensions.get("provider_resilience")
        if registry is None:
            registry = ProviderHealthRegistry()
            current_app.extensions["provider_resilience"] = registry
        return registry
    return _default_registry


def reset_provider_resilience(provider: Optional[str] = None) -> None:
    get_registry().reset(provider)


def get_reliability_snapshot() -> Dict[str, Any]:
    """Sanitized provider health and policy snapshot for the dashboard."""
    registry = get_registry()
    providers = registry.snapshot()
    gemini_timeout = resolve_gemini_timeout_ms(OPERATION_CHAT)
    research_timeout = resolve_gemini_timeout_ms(OPERATION_RESEARCH)
    ollama_timeout = resolve_ollama_timeout_seconds(OPERATION_CHAT)
    retry_policy = get_retry_policy()
    threshold, cooldown = ProviderHealthRegistry._circuit_settings()
    return {
        "providers": providers,
        "policy": {
            "retry": {
                "enabled": retry_policy.max_retries > 0,
                "max_retries": retry_policy.max_retries,
                "base_delay_ms": round(
                    retry_policy.base_delay_seconds * 1000, 2
                ),
                "max_delay_ms": round(
                    retry_policy.max_delay_seconds * 1000, 2
                ),
                "jitter": retry_policy.jitter,
                "max_retry_after_seconds": (
                    retry_policy.max_retry_after_seconds
                ),
            },
            "circuit_breaker": {
                "failure_threshold": threshold,
                "cooldown_seconds": cooldown,
            },
            "timeouts": {
                "gemini_chat_ms": gemini_timeout,
                "gemini_research_ms": research_timeout,
                "ollama_seconds": ollama_timeout,
                "ollama_connect_seconds": (
                    resolve_ollama_connect_timeout_seconds(OPERATION_CHAT)
                ),
            },
            "routing": {
                "gemini_enabled": _setting_bool("GEMINI_ENABLED", False),
                "ollama_enabled": _setting_bool("OLLAMA_ENABLED", True),
                "auto_fallback_enabled": _setting_bool(
                    "AI_FALLBACK_ENABLED", True
                ),
                "explicit_provider_isolation": True,
            },
        },
    }


def sanitized_public_error(
    provider: str,
    error: BaseException,
    *,
    operation: str = OPERATION_CHAT,
    partial: bool = False,
    public_message: Optional[str] = None,
) -> ProviderFailureInfo:
    """Classify an exception and optionally override its safe message."""
    info = classify_provider_failure(
        provider,
        error,
        operation=operation,
        partial=partial,
    )
    if public_message is not None:
        info = replace(info, public_message=public_message)
    return info

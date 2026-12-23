"""Phase 12.7.4 provider fallback, timeout, retry and circuit breaker tests."""

import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import requests
from flask_jwt_extended import create_access_token

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.agents.ai_router import UnifiedAIRouter  # noqa: E402
from app.agents.provider_runtime import ProviderRuntime  # noqa: E402
from app.extensions import db  # noqa: E402
from app.services import ollama_service  # noqa: E402
from app.services.chat_response_service import ChatResponseService  # noqa: E402
from app.services.gemini_service import (  # noqa: E402
    GeminiProviderError,
    GeminiService,
)
from app.services.provider_resilience import (  # noqa: E402
    CATEGORY_AUTH,
    CATEGORY_CIRCUIT_OPEN,
    CATEGORY_CONNECTION,
    CATEGORY_DISABLED,
    CATEGORY_EMPTY_RESPONSE,
    CATEGORY_INVALID_REQUEST,
    CATEGORY_QUOTA_EXHAUSTED,
    CATEGORY_RATE_LIMIT,
    CATEGORY_SERVER_ERROR,
    CATEGORY_STREAM_INTERRUPTED,
    CATEGORY_TIMEOUT,
    CATEGORY_UNAVAILABLE_MODEL,
    OPERATION_CHAT,
    OPERATION_RESEARCH,
    PROVIDER_GEMINI,
    PROVIDER_OLLAMA,
    ProviderCallError,
    can_retry_failure,
    classify_http_failure,
    classify_provider_failure,
    fallback_allowed,
    get_registry,
    get_reliability_snapshot,
    get_retry_policy,
    get_timeout_policy,
    make_failure,
    resolve_gemini_timeout_ms,
    resolve_ollama_connect_timeout_seconds,
    resolve_ollama_timeout_seconds,
    retry_after_failure,
    retry_delay_seconds,
)

RAW_SECRET = "AIzaFAKE_SECRET_KEY"
GEMINI_CLASSIFICATION = {
    "intent": "general",
    "provider": "gemini",
    "web_search": False,
    "research": False,
    "reason": "Resilience test route.",
}


class ResilienceAppTestCase(unittest.TestCase):
    config_overrides = {}

    def setUp(self):
        self.app = create_app()
        config = {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "JWT_SECRET_KEY": "test-jwt-secret-key-for-unit-tests",
            "SECRET_KEY": "test-secret-key",
            "OLLAMA_ENABLED": True,
            "GEMINI_ENABLED": True,
            "GEMINI_API_KEY": RAW_SECRET,
            "OLLAMA_HOST": "http://127.0.0.1:9999",
            "OLLAMA_BASE_URL": "http://127.0.0.1:9999",
            "OLLAMA_DEFAULT_MODEL": "configured-chat-model",
            "OLLAMA_DEFAULT_CHAT_MODEL": "configured-chat-model",
            "OLLAMA_CONTEXT_LENGTH": 1024,
            "AI_REQUEST_TIMEOUT": 42,
            "GEMINI_MODEL": "configured-gemini-model",
            "GEMINI_FALLBACK_MODELS": [],
            "GEMINI_TIMEOUT_MS": 12345,
            "GEMINI_RESEARCH_TIMEOUT_MS": 60000,
            "GEMINI_CACHE_TTL_MS": 0,
            "AI_FALLBACK_ENABLED": True,
            "PROVIDER_TIMEOUT_GEMINI_MS": 0,
            "PROVIDER_TIMEOUT_GEMINI_RESEARCH_MS": 0,
            "PROVIDER_TIMEOUT_OLLAMA_SECONDS": 0,
            "PROVIDER_TIMEOUT_OLLAMA_CONNECT_SECONDS": 10.0,
            "PROVIDER_RETRY_ENABLED": True,
            "PROVIDER_RETRY_MAX_RETRIES": 1,
            "PROVIDER_RETRY_BASE_DELAY_MS": 150,
            "PROVIDER_RETRY_MAX_DELAY_MS": 1000,
            "PROVIDER_RETRY_JITTER": 0.2,
            "PROVIDER_RETRY_AFTER_MAX_SECONDS": 5.0,
            "PROVIDER_CIRCUIT_FAILURE_THRESHOLD": 3,
            "PROVIDER_CIRCUIT_COOLDOWN_SECONDS": 30.0,
        }
        config.update(self.config_overrides)
        self.app.config.update(config)
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        self.ctx.pop()


class ProviderFailureClassificationTests(unittest.TestCase):
    def test_http_status_classification_categories(self):
        cases = [
            (401, "UNAUTHENTICATED", CATEGORY_AUTH),
            (403, "PERMISSION_DENIED", CATEGORY_AUTH),
            (400, "BAD_REQUEST", CATEGORY_INVALID_REQUEST),
            (404, "NOT_FOUND", CATEGORY_UNAVAILABLE_MODEL),
            (429, "RESOURCE_EXHAUSTED rate limit", CATEGORY_RATE_LIMIT),
            (429, "insufficient_quota billing", CATEGORY_QUOTA_EXHAUSTED),
            (402, "quota exhausted", CATEGORY_QUOTA_EXHAUSTED),
            (500, "internal error", CATEGORY_SERVER_ERROR),
            (503, "service unavailable", CATEGORY_SERVER_ERROR),
        ]
        for status, body, expected in cases:
            with self.subTest(status=status, body=body):
                info = classify_http_failure(
                    PROVIDER_GEMINI, status, body=body
                )
                self.assertEqual(info.category, expected)
                self.assertNotIn(body, info.public_message)
                self.assertNotIn(RAW_SECRET, info.public_message)
                self.assertEqual(info.status_code, status)

    def test_classification_flags_retry_and_fallback(self):
        auth = classify_provider_failure(
            PROVIDER_GEMINI, RuntimeError("401 UNAUTHENTICATED raw")
        )
        self.assertEqual(auth.category, CATEGORY_AUTH)
        self.assertFalse(auth.retryable)
        self.assertTrue(auth.fallback_eligible)

        rate_limit = classify_provider_failure(
            PROVIDER_GEMINI, RuntimeError("429 Rate limit exceeded")
        )
        self.assertEqual(rate_limit.category, CATEGORY_RATE_LIMIT)
        self.assertTrue(rate_limit.retryable)
        self.assertTrue(rate_limit.fallback_eligible)

        quota = classify_provider_failure(
            PROVIDER_GEMINI,
            RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded"),
        )
        self.assertEqual(quota.category, CATEGORY_QUOTA_EXHAUSTED)
        self.assertFalse(quota.retryable)
        self.assertTrue(quota.fallback_eligible)

        timeout = classify_provider_failure(
            PROVIDER_GEMINI, TimeoutError("request timed out")
        )
        self.assertEqual(timeout.category, CATEGORY_TIMEOUT)
        self.assertTrue(timeout.retryable)

        server = classify_provider_failure(
            PROVIDER_GEMINI, RuntimeError("503 Service Unavailable")
        )
        self.assertEqual(server.category, CATEGORY_SERVER_ERROR)
        self.assertTrue(server.retryable)

        connection = classify_provider_failure(
            PROVIDER_OLLAMA, RuntimeError("connection refused")
        )
        self.assertEqual(connection.category, CATEGORY_CONNECTION)
        self.assertTrue(connection.retryable)

        invalid = classify_provider_failure(
            PROVIDER_GEMINI, RuntimeError("400 INVALID_ARGUMENT")
        )
        self.assertEqual(invalid.category, CATEGORY_INVALID_REQUEST)
        self.assertFalse(invalid.retryable)

        disabled = classify_provider_failure(
            PROVIDER_GEMINI, RuntimeError("Gemini integration is disabled.")
        )
        self.assertEqual(disabled.category, CATEGORY_DISABLED)
        self.assertFalse(disabled.retryable)

        empty = make_failure(
            PROVIDER_GEMINI, CATEGORY_EMPTY_RESPONSE, OPERATION_CHAT
        )
        self.assertTrue(empty.model_failover)
        self.assertFalse(empty.retryable)

    def test_partial_stream_failure_is_never_retryable_or_fallback(self):
        info = classify_provider_failure(
            PROVIDER_GEMINI,
            RuntimeError("raw stream failure AIzaFAKE_SECRET_KEY"),
            partial=True,
        )
        self.assertEqual(info.category, CATEGORY_STREAM_INTERRUPTED)
        self.assertTrue(info.partial)
        self.assertFalse(info.retryable)
        self.assertFalse(info.fallback_eligible)
        self.assertFalse(info.model_failover)
        self.assertNotIn(RAW_SECRET, info.public_message)

    def test_http_failure_parses_retry_after_and_hides_raw_body(self):
        info = classify_http_failure(
            PROVIDER_GEMINI,
            429,
            body="RESOURCE_EXHAUSTED raw body AIzaFAKE_SECRET_KEY",
            headers={"Retry-After": "2"},
        )
        self.assertEqual(info.category, CATEGORY_RATE_LIMIT)
        self.assertEqual(info.retry_after_seconds, 2.0)
        payload = json.dumps(info.to_dict())
        self.assertNotIn(RAW_SECRET, payload)
        self.assertNotIn("raw body", payload)
        self.assertNotIn(RAW_SECRET, info.public_message)


class ProviderTimeoutPolicyTests(ResilienceAppTestCase):
    def test_gemini_timeout_policy_uses_provider_then_legacy_values(self):
        self.assertEqual(
            get_timeout_policy(PROVIDER_GEMINI, OPERATION_CHAT).timeout_ms,
            12345,
        )
        self.assertEqual(
            get_timeout_policy(
                PROVIDER_GEMINI, OPERATION_RESEARCH
            ).timeout_ms,
            60000,
        )

        self.app.config.update(
            PROVIDER_TIMEOUT_GEMINI_MS=7777,
            PROVIDER_TIMEOUT_GEMINI_RESEARCH_MS=8888,
            GEMINI_TIMEOUT_MS=12345,
            GEMINI_RESEARCH_TIMEOUT_MS=60000,
        )
        chat_policy = get_timeout_policy(PROVIDER_GEMINI, OPERATION_CHAT)
        research_policy = get_timeout_policy(
            PROVIDER_GEMINI, OPERATION_RESEARCH
        )
        self.assertEqual(chat_policy.timeout_ms, 7777)
        self.assertEqual(research_policy.timeout_ms, 8888)
        self.assertEqual(chat_policy.connect_timeout_seconds, 7.777)
        self.assertEqual(
            resolve_gemini_timeout_ms(OPERATION_RESEARCH), 8888
        )

        self.app.config["PROVIDER_TIMEOUT_GEMINI_MS"] = 10
        self.assertEqual(
            resolve_gemini_timeout_ms(OPERATION_CHAT), 100
        )
        self.app.config["PROVIDER_TIMEOUT_GEMINI_MS"] = 9999999
        self.assertEqual(
            resolve_gemini_timeout_ms(OPERATION_CHAT), 600000
        )

    def test_ollama_timeout_policy_is_bounded_and_uses_legacy_timeout(self):
        policy = get_timeout_policy(PROVIDER_OLLAMA, OPERATION_CHAT)
        self.assertEqual(policy.total_timeout_seconds, 42.0)
        self.assertEqual(policy.connect_timeout_seconds, 10.0)
        self.assertEqual(resolve_ollama_timeout_seconds(), 42)
        self.assertEqual(resolve_ollama_connect_timeout_seconds(), 10.0)

        self.app.config.update(
            PROVIDER_TIMEOUT_OLLAMA_SECONDS=17,
            PROVIDER_TIMEOUT_OLLAMA_CONNECT_SECONDS=999,
        )
        policy = get_timeout_policy(PROVIDER_OLLAMA, OPERATION_CHAT)
        self.assertEqual(policy.total_timeout_seconds, 17.0)
        self.assertEqual(policy.connect_timeout_seconds, 17.0)

        self.app.config.update(
            PROVIDER_TIMEOUT_OLLAMA_SECONDS=0,
            PROVIDER_TIMEOUT_OLLAMA_CONNECT_SECONDS=0.01,
        )
        policy = get_timeout_policy(PROVIDER_OLLAMA, OPERATION_CHAT)
        self.assertEqual(policy.total_timeout_seconds, 42.0)
        self.assertEqual(policy.connect_timeout_seconds, 0.1)


class ProviderRetryPolicyTests(ResilienceAppTestCase):
    def test_retry_policy_clamps_and_can_be_disabled(self):
        policy = get_retry_policy(PROVIDER_GEMINI)
        self.assertEqual(policy.max_retries, 1)
        self.assertEqual(policy.base_delay_seconds, 0.15)
        self.assertEqual(policy.max_delay_seconds, 1.0)
        self.assertEqual(policy.jitter, 0.2)

        self.app.config["PROVIDER_RETRY_MAX_RETRIES"] = 99
        self.assertEqual(get_retry_policy().max_retries, 5)
        self.app.config["PROVIDER_RETRY_MAX_RETRIES"] = -3
        self.assertEqual(get_retry_policy().max_retries, 0)

        self.app.config.update(
            PROVIDER_RETRY_ENABLED=False,
            PROVIDER_RETRY_MAX_RETRIES=4,
        )
        self.assertEqual(get_retry_policy().max_retries, 0)

    def test_exponential_backoff_with_jitter_is_bounded(self):
        self.app.config.update(
            PROVIDER_RETRY_BASE_DELAY_MS=100,
            PROVIDER_RETRY_MAX_DELAY_MS=500,
            PROVIDER_RETRY_JITTER=0.2,
        )
        policy = get_retry_policy(PROVIDER_GEMINI)
        info = make_failure(PROVIDER_GEMINI, CATEGORY_TIMEOUT)

        self.assertAlmostEqual(
            retry_delay_seconds(info, 1, policy, rng=lambda: 0.0), 0.08
        )
        self.assertAlmostEqual(
            retry_delay_seconds(info, 1, policy, rng=lambda: 1.0), 0.12
        )
        self.assertAlmostEqual(
            retry_delay_seconds(info, 2, policy, rng=lambda: 0.0), 0.16
        )
        self.assertAlmostEqual(
            retry_delay_seconds(info, 4, policy, rng=lambda: 1.0), 0.5
        )
        # Random jitter can never push a delay beyond the configured cap.
        delay = retry_delay_seconds(info, 4, policy, rng=lambda: 0.5)
        self.assertLessEqual(delay, policy.max_delay_seconds)

    def test_retry_after_is_honored_but_capped(self):
        self.app.config.update(
            PROVIDER_RETRY_MAX_DELAY_MS=5000,
            PROVIDER_RETRY_AFTER_MAX_SECONDS=5,
        )
        policy = get_retry_policy(PROVIDER_GEMINI)
        info = make_failure(
            PROVIDER_GEMINI, CATEGORY_RATE_LIMIT, retry_after_seconds=2.0
        )
        self.assertTrue(can_retry_failure(info, 0, policy))
        self.assertAlmostEqual(
            retry_delay_seconds(info, 1, policy), 2.0
        )

        long_wait = make_failure(
            PROVIDER_GEMINI, CATEGORY_RATE_LIMIT, retry_after_seconds=30.0
        )
        self.assertFalse(can_retry_failure(long_wait, 0, policy))
        self.assertAlmostEqual(
            retry_delay_seconds(long_wait, 1, policy), 5.0
        )

    def test_non_retryable_failures_do_not_sleep_or_count_retries(self):
        self.app.config.update(
            PROVIDER_RETRY_BASE_DELAY_MS=0,
            PROVIDER_RETRY_MAX_DELAY_MS=0,
        )
        sleeps = []
        auth = make_failure(PROVIDER_GEMINI, CATEGORY_AUTH)
        self.assertFalse(
            retry_after_failure(
                PROVIDER_GEMINI,
                auth,
                0,
                sleep_fn=sleeps.append,
            )
        )
        self.assertEqual(sleeps, [])
        snapshot = get_registry().provider_snapshot(PROVIDER_GEMINI)
        self.assertEqual(snapshot["requests"]["retries"], 0)

        timeout = make_failure(PROVIDER_GEMINI, CATEGORY_TIMEOUT)
        self.assertTrue(
            retry_after_failure(
                PROVIDER_GEMINI,
                timeout,
                0,
                sleep_fn=sleeps.append,
            )
        )
        self.assertFalse(
            retry_after_failure(
                PROVIDER_GEMINI,
                timeout,
                1,
                sleep_fn=sleeps.append,
            )
        )
        self.assertEqual(get_registry().provider_snapshot(
            PROVIDER_GEMINI
        )["requests"]["retries"], 1)


class ProviderCircuitBreakerTests(ResilienceAppTestCase):
    config_overrides = {
        "PROVIDER_CIRCUIT_FAILURE_THRESHOLD": 3,
        "PROVIDER_CIRCUIT_COOLDOWN_SECONDS": 30.0,
    }

    def test_circuit_opens_after_threshold_and_blocks_repeated_calls(self):
        registry = get_registry()
        info = make_failure(PROVIDER_GEMINI, CATEGORY_TIMEOUT)
        for _ in range(3):
            self.assertIsNone(registry.before_call(PROVIDER_GEMINI))
            registry.record_failure(PROVIDER_GEMINI, info)

        blocked = registry.before_call(PROVIDER_GEMINI)
        self.assertIsNotNone(blocked)
        self.assertEqual(blocked.category, CATEGORY_CIRCUIT_OPEN)
        self.assertFalse(blocked.retryable)
        self.assertTrue(blocked.fallback_eligible)

        snapshot = registry.provider_snapshot(PROVIDER_GEMINI)
        self.assertEqual(snapshot["status"], "circuit_open")
        self.assertEqual(snapshot["circuit"]["state"], "open")
        self.assertEqual(snapshot["requests"]["blocked_by_circuit"], 1)
        self.assertEqual(snapshot["requests"]["failure"], 3)
        self.assertEqual(snapshot["last_failure_category"], CATEGORY_TIMEOUT)

    def test_half_open_allows_one_probe_then_recovers(self):
        registry = get_registry()
        info = make_failure(PROVIDER_GEMINI, CATEGORY_TIMEOUT)
        clock = {"now": 1000.0}
        with patch(
            "app.services.provider_resilience.time.monotonic",
            side_effect=lambda: clock["now"],
        ):
            for _ in range(3):
                self.assertIsNone(registry.before_call(PROVIDER_GEMINI))
                registry.record_failure(PROVIDER_GEMINI, info)

            clock["now"] += 30.5
            self.assertIsNone(registry.before_call(PROVIDER_GEMINI))
            self.assertEqual(
                registry.provider_snapshot(PROVIDER_GEMINI)["circuit"][
                    "state"
                ],
                "half_open",
            )

            second = registry.before_call(PROVIDER_GEMINI)
            self.assertIsNotNone(second)
            self.assertEqual(second.category, CATEGORY_CIRCUIT_OPEN)

            registry.record_success(PROVIDER_GEMINI, latency_ms=12.5)
            snapshot = registry.provider_snapshot(PROVIDER_GEMINI)
            self.assertEqual(snapshot["status"], "healthy")
            self.assertEqual(snapshot["circuit"]["state"], "closed")
            self.assertEqual(snapshot["circuit"]["consecutive_failures"], 0)
            self.assertEqual(snapshot["last_latency_ms"], 12.5)
            self.assertEqual(snapshot["success_rate"], 0.25)

    def test_failed_half_open_probe_reopens_circuit(self):
        registry = get_registry()
        info = make_failure(PROVIDER_GEMINI, CATEGORY_SERVER_ERROR)
        clock = {"now": 500.0}
        with patch(
            "app.services.provider_resilience.time.monotonic",
            side_effect=lambda: clock["now"],
        ):
            for _ in range(3):
                registry.before_call(PROVIDER_GEMINI)
                registry.record_failure(PROVIDER_GEMINI, info)
            clock["now"] += 31.0
            self.assertIsNone(registry.before_call(PROVIDER_GEMINI))
            registry.record_failure(PROVIDER_GEMINI, info)
            snapshot = registry.provider_snapshot(PROVIDER_GEMINI)
            self.assertEqual(snapshot["circuit"]["state"], "open")
            self.assertEqual(snapshot["circuit"]["open_count"], 2)
            self.assertIsNotNone(registry.before_call(PROVIDER_GEMINI))

    def test_reliability_snapshot_contains_only_sanitized_health_data(self):
        registry = get_registry()
        registry.before_call(PROVIDER_GEMINI)
        registry.record_failure(
            PROVIDER_GEMINI,
            make_failure(PROVIDER_GEMINI, CATEGORY_AUTH, OPERATION_CHAT),
            latency_ms=22.0,
        )
        registry.record_retry(PROVIDER_GEMINI)
        registry.record_fallback(PROVIDER_GEMINI, PROVIDER_OLLAMA, "auth")

        snapshot = get_reliability_snapshot()
        encoded = json.dumps(snapshot)
        self.assertNotIn(RAW_SECRET, encoded)
        self.assertNotIn("Authorization", encoded)
        self.assertNotIn("raw provider", encoded)
        self.assertIn(PROVIDER_OLLAMA, snapshot["providers"])
        self.assertIn(PROVIDER_GEMINI, snapshot["providers"])
        gemini = snapshot["providers"][PROVIDER_GEMINI]
        self.assertEqual(gemini["requests"]["retries"], 1)
        self.assertEqual(gemini["requests"]["fallbacks"], 1)
        self.assertEqual(gemini["last_failure_category"], CATEGORY_AUTH)
        self.assertTrue(
            snapshot["policy"]["routing"]["explicit_provider_isolation"]
        )


class ProviderFallbackPolicyTests(ResilienceAppTestCase):
    def test_fallback_gate_requires_auto_and_healthy_target(self):
        timeout = make_failure(PROVIDER_GEMINI, CATEGORY_TIMEOUT)
        self.assertTrue(
            fallback_allowed(timeout, allow_fallback=True)
        )
        self.assertFalse(
            fallback_allowed(timeout, allow_fallback=False)
        )

        partial = make_failure(
            PROVIDER_GEMINI,
            CATEGORY_STREAM_INTERRUPTED,
            partial=True,
        )
        self.assertFalse(
            fallback_allowed(partial, allow_fallback=True)
        )

        self.app.config["AI_FALLBACK_ENABLED"] = False
        self.assertFalse(
            fallback_allowed(timeout, allow_fallback=True)
        )
        self.app.config.update(
            AI_FALLBACK_ENABLED=True,
            OLLAMA_ENABLED=False,
        )
        self.assertFalse(
            fallback_allowed(timeout, allow_fallback=True)
        )
        self.app.config["OLLAMA_ENABLED"] = True

        ollama_failure = make_failure(PROVIDER_OLLAMA, CATEGORY_TIMEOUT)
        self.assertFalse(
            fallback_allowed(ollama_failure, allow_fallback=True)
        )

        auth = make_failure(PROVIDER_GEMINI, CATEGORY_AUTH)
        self.assertTrue(fallback_allowed(auth, allow_fallback=True))


class ProviderFallbackRoutingTests(ResilienceAppTestCase):
    config_overrides = {
        "PROVIDER_RETRY_BASE_DELAY_MS": 0,
        "PROVIDER_RETRY_MAX_DELAY_MS": 0,
    }

    def _gemini_timeout_error(self):
        failure = make_failure(PROVIDER_GEMINI, CATEGORY_TIMEOUT)
        return GeminiProviderError(
            "Gemini is temporarily unavailable.", failure=failure
        )

    def test_auto_gemini_timeout_falls_back_to_ollama(self):
        local_result = {
            "success": True,
            "provider": "ollama",
            "model": "configured-chat-model",
            "answer": "local answer",
        }
        with patch(
            "app.agents.intelligence_router.QueryClassifier.classify",
            return_value=dict(GEMINI_CLASSIFICATION),
        ), patch(
            "app.agents.intelligence_router.GeminiService.generate_response",
            side_effect=self._gemini_timeout_error(),
        ), patch(
            "app.agents.intelligence_router.OllamaService.generate_response",
            return_value=local_result,
        ) as ollama, self.assertLogs(
            "app.agents.intelligence_router", level="WARNING"
        ) as logs:
            result = UnifiedAIRouter.generate("hello", "auto")

        self.assertEqual(result["provider"], "ollama")
        self.assertEqual(result["answer"], "local answer")
        self.assertTrue(result["classification"]["fallback_used"])
        self.assertEqual(
            result["classification"]["fallback_from"], PROVIDER_GEMINI
        )
        self.assertEqual(
            result["classification"]["fallback_reason"], CATEGORY_TIMEOUT
        )
        ollama.assert_called_once()
        self.assertNotIn(RAW_SECRET, "\n".join(logs.output))
        snapshot = get_reliability_snapshot()
        self.assertEqual(
            snapshot["providers"][PROVIDER_GEMINI]["requests"]["fallbacks"], 1
        )

    def test_explicit_gemini_timeout_never_calls_ollama(self):
        self.app.config["GEMINI_FALLBACK_MODELS"] = []
        class FailingModels:
            def generate_content(self, **kwargs):
                raise TimeoutError(
                    f"request timed out raw {RAW_SECRET} Authorization: Bearer raw"
                )

        fake_client = SimpleNamespace(models=FailingModels())
        for selection in ("gemini", "cloud"):
            with self.subTest(selection=selection):
                self.app.extensions.pop("provider_resilience", None)
                with patch(
                    "app.agents.intelligence_router.QueryClassifier.classify",
                    return_value=dict(GEMINI_CLASSIFICATION),
                ), patch(
                    "app.services.gemini_service.create_client",
                    return_value=fake_client,
                ), patch(
                    "app.agents.intelligence_router.OllamaService.generate_response",
                    side_effect=AssertionError(
                        "Ollama called for explicit Gemini"
                    ),
                ), self.assertLogs("app", level="WARNING") as logs:
                    with self.assertRaises(RuntimeError) as raised:
                        UnifiedAIRouter.generate("hello", selection)

                self.assertEqual(
                    str(raised.exception),
                    "Gemini is temporarily unavailable.",
                )
                self.assertNotIn(RAW_SECRET, str(raised.exception))
                output = "\n".join(logs.output)
                self.assertNotIn(RAW_SECRET, output)
                self.assertNotIn("Authorization", output)
                snapshot = get_reliability_snapshot()
                self.assertEqual(
                    snapshot["providers"][PROVIDER_GEMINI]["requests"][
                        "fallbacks"
                    ],
                    0,
                )

    def test_explicit_ollama_never_calls_gemini(self):
        with patch(
            "app.agents.intelligence_router.GeminiService.generate_response",
            side_effect=AssertionError("Gemini called for explicit Ollama"),
        ), patch(
            "app.agents.intelligence_router.OllamaService.generate_response",
            side_effect=RuntimeError(
                "Ollama request timed out. The local model is still thinking."
            ),
        ):
            with self.assertRaises(RuntimeError):
                UnifiedAIRouter.generate("hello", "local")

    def test_auto_fallback_disabled_by_config_does_not_call_ollama(self):
        self.app.config["AI_FALLBACK_ENABLED"] = False
        with patch(
            "app.agents.intelligence_router.QueryClassifier.classify",
            return_value=dict(GEMINI_CLASSIFICATION),
        ), patch(
            "app.agents.intelligence_router.GeminiService.generate_response",
            side_effect=self._gemini_timeout_error(),
        ), patch(
            "app.agents.intelligence_router.OllamaService.generate_response",
            side_effect=AssertionError("Ollama called with fallback disabled"),
        ):
            with self.assertRaises(RuntimeError) as raised:
                UnifiedAIRouter.generate("hello", "auto")
        self.assertEqual(
            str(raised.exception), "Gemini is temporarily unavailable."
        )

    def test_explicit_web_never_falls_back_to_ollama(self):
        self.app.config.update(
            WEATHER_FALLBACK_ENABLED=False,
            NEWS_FALLBACK_ENABLED=False,
        )
        with patch(
            "app.agents.intelligence_router.QueryClassifier.classify",
            return_value={
                **GEMINI_CLASSIFICATION,
                "web_search": True,
                "research": False,
            },
        ), patch(
            "app.agents.intelligence_router.GeminiSearchService.generate_response",
            side_effect=self._gemini_timeout_error(),
        ), patch(
            "app.agents.intelligence_router.WeatherFallbackService.generate_response",
            side_effect=RuntimeError("weather unavailable"),
        ), patch(
            "app.agents.intelligence_router.NewsFallbackService.generate_response",
            side_effect=RuntimeError("news unavailable"),
        ), patch(
            "app.agents.intelligence_router.WebFallbackService.generate_response",
            side_effect=RuntimeError("web unavailable"),
        ), patch(
            "app.agents.intelligence_router.GeminiService.generate_response",
            side_effect=self._gemini_timeout_error(),
        ), patch(
            "app.agents.intelligence_router.OllamaService.generate_response",
            side_effect=AssertionError("Ollama called for explicit web"),
        ):
            with self.assertRaises(RuntimeError) as raised:
                UnifiedAIRouter.generate("latest exchange rate", "web")
        self.assertEqual(
            str(raised.exception), "Gemini is temporarily unavailable."
        )


class GeminiResilienceTests(ResilienceAppTestCase):
    config_overrides = {
        "PROVIDER_RETRY_BASE_DELAY_MS": 0,
        "PROVIDER_RETRY_MAX_DELAY_MS": 0,
        "PROVIDER_RETRY_JITTER": 0.0,
    }

    def test_rate_limit_retries_are_bounded(self):
        self.app.config.update(
            PROVIDER_RETRY_MAX_RETRIES=1,
            GEMINI_FALLBACK_MODELS=[],
        )
        calls = {"count": 0}

        class FakeModels:
            def generate_content(self, **kwargs):
                calls["count"] += 1
                raise RuntimeError(
                    "429 RESOURCE_EXHAUSTED rate limit exceeded "
                    f"{RAW_SECRET} Authorization: Bearer raw"
                )

        fake_client = SimpleNamespace(models=FakeModels())
        with patch(
            "app.services.gemini_service.create_client",
            return_value=fake_client,
        ) as create_client, self.assertLogs(
            "app.services.gemini_service", level="WARNING"
        ) as logs:
            with self.assertRaises(GeminiProviderError) as raised:
                GeminiService.generate_response("hello")

        self.assertEqual(calls["count"], 2)
        self.assertEqual(create_client.call_count, 1)
        self.assertEqual(
            str(raised.exception), "Gemini is temporarily unavailable."
        )
        snapshot = get_registry().provider_snapshot(PROVIDER_GEMINI)
        self.assertEqual(snapshot["requests"]["retries"], 1)
        self.assertEqual(snapshot["requests"]["failure"], 2)
        self.assertEqual(snapshot["last_failure_category"], CATEGORY_RATE_LIMIT)
        output = "\n".join(logs.output)
        self.assertNotIn(RAW_SECRET, output)
        self.assertNotIn("Authorization", output)
        self.assertNotIn("RESOURCE_EXHAUSTED", output)

    def test_quota_exhaustion_tries_each_model_once_without_retry_loop(self):
        self.app.config.update(
            PROVIDER_RETRY_MAX_RETRIES=4,
            GEMINI_MODEL="primary-model",
            GEMINI_FALLBACK_MODELS=["fallback-model"],
        )
        seen_models = []

        class FakeModels:
            def generate_content(self, **kwargs):
                seen_models.append(kwargs["model"])
                raise RuntimeError(
                    "429 RESOURCE_EXHAUSTED insufficient_quota billing "
                    f"{RAW_SECRET}"
                )

        fake_client = SimpleNamespace(models=FakeModels())
        with patch(
            "app.services.gemini_service.create_client",
            return_value=fake_client,
        ):
            with self.assertRaises(GeminiProviderError) as raised:
                GeminiService.generate_response("hello")

        self.assertEqual(
            seen_models, ["primary-model", "fallback-model"]
        )
        self.assertEqual(
            str(raised.exception), "Gemini is temporarily unavailable."
        )
        snapshot = get_registry().provider_snapshot(PROVIDER_GEMINI)
        self.assertEqual(snapshot["requests"]["retries"], 0)
        self.assertEqual(
            snapshot["last_failure_category"], CATEGORY_QUOTA_EXHAUSTED
        )

    def test_quota_fallback_only_applies_to_auto_requests(self):
        self.app.config.update(
            PROVIDER_RETRY_MAX_RETRIES=4,
            GEMINI_MODEL="primary-model",
            GEMINI_FALLBACK_MODELS=["fallback-model"],
        )
        seen_models = []

        class FakeModels:
            def generate_content(self, **kwargs):
                seen_models.append(kwargs["model"])
                raise RuntimeError(
                    "429 RESOURCE_EXHAUSTED quota billing " + RAW_SECRET
                )

        fake_client = SimpleNamespace(models=FakeModels())
        local_result = {
            "success": True,
            "provider": "ollama",
            "model": "configured-chat-model",
            "answer": "local quota fallback",
        }
        with patch(
            "app.agents.intelligence_router.QueryClassifier.classify",
            return_value=dict(GEMINI_CLASSIFICATION),
        ), patch(
            "app.services.gemini_service.create_client",
            return_value=fake_client,
        ), patch(
            "app.agents.intelligence_router.OllamaService.generate_response",
            return_value=local_result,
        ) as ollama:
            result = UnifiedAIRouter.generate("hello", "auto")

        self.assertEqual(seen_models, ["primary-model", "fallback-model"])
        self.assertEqual(result["provider"], "ollama")
        self.assertEqual(result["answer"], "local quota fallback")
        self.assertEqual(
            result["classification"]["fallback_reason"],
            CATEGORY_QUOTA_EXHAUSTED,
        )
        ollama.assert_called_once()
        snapshot = get_registry().provider_snapshot(PROVIDER_GEMINI)
        self.assertEqual(snapshot["requests"]["retries"], 0)
        self.assertEqual(
            snapshot["requests"]["fallbacks"], 1
        )

    def test_explicit_gemini_quota_never_falls_back_to_ollama(self):
        self.app.config.update(
            PROVIDER_RETRY_MAX_RETRIES=4,
            GEMINI_MODEL="primary-model",
            GEMINI_FALLBACK_MODELS=["fallback-model"],
        )
        seen_models = []

        class FakeModels:
            def generate_content(self, **kwargs):
                seen_models.append(kwargs["model"])
                raise RuntimeError(
                    "429 RESOURCE_EXHAUSTED quota billing " + RAW_SECRET
                )

        fake_client = SimpleNamespace(models=FakeModels())
        with patch(
            "app.agents.intelligence_router.QueryClassifier.classify",
            return_value=dict(GEMINI_CLASSIFICATION),
        ), patch(
            "app.services.gemini_service.create_client",
            return_value=fake_client,
        ), patch(
            "app.agents.intelligence_router.OllamaService.generate_response",
            side_effect=AssertionError(
                "Ollama called for explicit Gemini quota failure"
            ),
        ):
            with self.assertRaises(RuntimeError) as raised:
                UnifiedAIRouter.generate("hello", "gemini")

        self.assertEqual(seen_models, ["primary-model", "fallback-model"])
        self.assertEqual(
            str(raised.exception), "Gemini is temporarily unavailable."
        )
        snapshot = get_registry().provider_snapshot(PROVIDER_GEMINI)
        self.assertEqual(snapshot["requests"]["retries"], 0)
        self.assertEqual(snapshot["requests"]["fallbacks"], 0)

    def test_auth_failure_is_not_retried_or_failed_over(self):
        self.app.config.update(
            PROVIDER_RETRY_MAX_RETRIES=4,
            GEMINI_MODEL="primary-model",
            GEMINI_FALLBACK_MODELS=["fallback-model"],
        )
        calls = {"count": 0}

        class FakeModels:
            def generate_content(self, **kwargs):
                calls["count"] += 1
                raise RuntimeError(
                    "401 UNAUTHENTICATED invalid api key " + RAW_SECRET
                )

        fake_client = SimpleNamespace(models=FakeModels())
        with patch(
            "app.services.gemini_service.create_client",
            return_value=fake_client,
        ), self.assertLogs(
            "app.services.gemini_service", level="WARNING"
        ) as logs:
            with self.assertRaises(GeminiProviderError) as raised:
                GeminiService.generate_response("hello")

        self.assertEqual(calls["count"], 1)
        self.assertEqual(
            str(raised.exception), "Gemini is temporarily unavailable."
        )
        snapshot = get_registry().provider_snapshot(PROVIDER_GEMINI)
        self.assertEqual(snapshot["requests"]["retries"], 0)
        self.assertEqual(snapshot["last_failure_category"], CATEGORY_AUTH)
        self.assertNotIn(RAW_SECRET, "\n".join(logs.output))

    def test_auto_auth_failure_falls_back_without_provider_retries(self):
        self.app.config.update(
            PROVIDER_RETRY_MAX_RETRIES=4,
            GEMINI_MODEL="primary-model",
            GEMINI_FALLBACK_MODELS=["fallback-model"],
        )
        calls = {"count": 0}

        class FakeModels:
            def generate_content(self, **kwargs):
                calls["count"] += 1
                raise RuntimeError(
                    "401 UNAUTHENTICATED invalid api key " + RAW_SECRET
                )

        fake_client = SimpleNamespace(models=FakeModels())
        local_result = {
            "success": True,
            "provider": "ollama",
            "model": "configured-chat-model",
            "answer": "local auth fallback",
        }
        with patch(
            "app.agents.intelligence_router.QueryClassifier.classify",
            return_value=dict(GEMINI_CLASSIFICATION),
        ), patch(
            "app.services.gemini_service.create_client",
            return_value=fake_client,
        ), patch(
            "app.agents.intelligence_router.OllamaService.generate_response",
            return_value=local_result,
        ) as ollama:
            result = UnifiedAIRouter.generate("hello", "auto")

        self.assertEqual(calls["count"], 1)
        self.assertEqual(result["provider"], "ollama")
        self.assertEqual(result["answer"], "local auth fallback")
        ollama.assert_called_once()
        snapshot = get_registry().provider_snapshot(PROVIDER_GEMINI)
        self.assertEqual(snapshot["requests"]["retries"], 0)
        self.assertEqual(snapshot["last_failure_category"], CATEGORY_AUTH)

    def test_gemini_circuit_breaker_stops_repeated_unhealthy_calls(self):
        self.app.config.update(
            PROVIDER_RETRY_MAX_RETRIES=0,
            PROVIDER_CIRCUIT_FAILURE_THRESHOLD=2,
            PROVIDER_CIRCUIT_COOLDOWN_SECONDS=30,
            GEMINI_MODEL="primary-model",
            GEMINI_FALLBACK_MODELS=[],
        )
        model_calls = {"count": 0}

        class FailingModels:
            def generate_content(self, **kwargs):
                model_calls["count"] += 1
                raise TimeoutError(
                    "request timed out raw " + RAW_SECRET
                )

        fake_client = SimpleNamespace(models=FailingModels())
        with patch(
            "app.services.gemini_service.create_client",
            return_value=fake_client,
        ) as create_client, self.assertLogs(
            "app.services.gemini_service", level="WARNING"
        ) as logs:
            for _ in range(2):
                with self.assertRaises(GeminiProviderError):
                    GeminiService.generate_response("hello")
            self.assertEqual(model_calls["count"], 2)
            self.assertEqual(create_client.call_count, 2)

            with self.assertRaises(GeminiProviderError) as raised:
                GeminiService.generate_response("hello")

        self.assertEqual(model_calls["count"], 2)
        self.assertEqual(create_client.call_count, 2)
        self.assertEqual(
            str(raised.exception), "Gemini is temporarily unavailable."
        )
        snapshot = get_registry().provider_snapshot(PROVIDER_GEMINI)
        self.assertEqual(snapshot["circuit"]["state"], "open")
        self.assertEqual(snapshot["requests"]["blocked_by_circuit"], 1)
        output = "\n".join(logs.output)
        self.assertNotIn(RAW_SECRET, output)


class OllamaResilienceTests(ResilienceAppTestCase):
    config_overrides = {
        "PROVIDER_RETRY_BASE_DELAY_MS": 0,
        "PROVIDER_RETRY_MAX_DELAY_MS": 0,
        "PROVIDER_RETRY_JITTER": 0.0,
    }

    def test_ollama_circuit_breaker_stops_repeated_unhealthy_requests(self):
        self.app.config.update(
            PROVIDER_RETRY_MAX_RETRIES=0,
            PROVIDER_CIRCUIT_FAILURE_THRESHOLD=2,
            PROVIDER_CIRCUIT_COOLDOWN_SECONDS=30,
        )
        service = ChatResponseService()
        failure = requests.Timeout(
            f"raw timeout {RAW_SECRET} Authorization: Bearer raw"
        )
        with patch(
            "app.services.chat_response_service.requests.post",
            side_effect=failure,
        ) as post, self.assertLogs(
            "app.services.chat_response_service", level="WARNING"
        ) as logs:
            self.assertEqual(service.ask_ollama("hello"), "")
            self.assertEqual(service.ask_ollama("hello"), "")
            self.assertEqual(service.ask_ollama("hello"), "")

        self.assertEqual(post.call_count, 2)
        snapshot = get_registry().provider_snapshot(PROVIDER_OLLAMA)
        self.assertEqual(snapshot["circuit"]["state"], "open")
        self.assertEqual(snapshot["requests"]["blocked_by_circuit"], 1)
        self.assertEqual(snapshot["last_failure_category"], CATEGORY_TIMEOUT)
        output = "\n".join(logs.output)
        self.assertNotIn(RAW_SECRET, output)
        self.assertNotIn("Authorization", output)
        self.assertNotIn("raw timeout", output)

    def test_ollama_retry_is_bounded_for_timeouts(self):
        self.app.config["PROVIDER_RETRY_MAX_RETRIES"] = 1
        replies = [
            SimpleNamespace(
                status_code=503,
                text="service unavailable raw secret",
                headers={},
            ),
            SimpleNamespace(
                status_code=200,
                json=lambda: {"message": {"content": "recovered"}},
            ),
        ]
        with patch(
            "app.services.chat_response_service.requests.post",
            side_effect=replies,
        ) as post:
            answer = ChatResponseService().ask_ollama("hello")

        self.assertEqual(answer, "recovered")
        self.assertEqual(post.call_count, 2)
        snapshot = get_registry().provider_snapshot(PROVIDER_OLLAMA)
        self.assertEqual(snapshot["requests"]["retries"], 1)

    def test_ollama_stream_partial_failure_never_retries(self):
        self.app.config["PROVIDER_RETRY_MAX_RETRIES"] = 2

        class FailingStreamResponse:
            status_code = 200
            headers = {}
            text = ""

            def __init__(self):
                self.closed = False

            def raise_for_status(self):
                return None

            def iter_lines(self):
                yield b'{"message":{"content":"first"},"done":false}'
                raise RuntimeError(
                    f"raw stream failure {RAW_SECRET}"
                )

            def close(self):
                self.closed = True

        fake = FailingStreamResponse()
        chunks = []
        with patch(
            "app.services.chat_response_service.requests.post",
            return_value=fake,
        ) as post:
            with self.assertRaises(ProviderCallError) as raised:
                for chunk in ChatResponseService().stream_ollama("hi"):
                    chunks.append(chunk)

        self.assertEqual(chunks, ["first"])
        self.assertTrue(fake.closed)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(
            str(raised.exception), "Ollama stream was interrupted."
        )
        self.assertTrue(raised.exception.failure.partial)
        snapshot = get_registry().provider_snapshot(PROVIDER_OLLAMA)
        self.assertEqual(snapshot["requests"]["retries"], 0)
        self.assertEqual(
            snapshot["last_failure_category"], CATEGORY_STREAM_INTERRUPTED
        )


class ProviderStreamingFailureTests(ResilienceAppTestCase):
    config_overrides = {
        "PROVIDER_RETRY_BASE_DELAY_MS": 0,
        "PROVIDER_RETRY_MAX_DELAY_MS": 0,
        "PROVIDER_RETRY_JITTER": 0.0,
    }

    def test_partial_gemini_stream_raises_without_retry_or_fallback(self):
        self.app.config.update(
            PROVIDER_RETRY_MAX_RETRIES=2,
            GEMINI_MODEL="primary-model",
            GEMINI_FALLBACK_MODELS=["fallback-model"],
        )
        calls = {"count": 0}

        class FakeModels:
            def generate_content_stream(self, **kwargs):
                calls["count"] += 1
                yield SimpleNamespace(text="Delivered ")
                raise RuntimeError(
                    f"raw stream failure {RAW_SECRET}"
                )

        fake_client = SimpleNamespace(models=FakeModels())
        runtime = ProviderRuntime()
        chunks = []
        with patch(
            "app.services.gemini_service.create_client",
            return_value=fake_client,
        ), patch(
            "app.services.ollama_service.stream_response",
            side_effect=AssertionError(
                "Ollama stream called after partial Gemini delivery"
            ),
        ), self.assertLogs("app", level="WARNING") as logs:
            stream = runtime.stream_messages(
                [{"role": "user", "content": "hello"}],
                provider="gemini",
                model="primary-model",
                allow_fallback=True,
            )
            with self.assertRaises(ProviderCallError) as raised:
                for chunk in stream:
                    chunks.append(chunk)

        self.assertEqual(chunks, ["Delivered "])
        self.assertEqual(calls["count"], 1)
        self.assertEqual(
            str(raised.exception), "Gemini stream was interrupted."
        )
        self.assertTrue(raised.exception.failure.partial)
        self.assertFalse(raised.exception.failure.retryable)
        snapshot = get_registry().provider_snapshot(PROVIDER_GEMINI)
        self.assertEqual(snapshot["requests"]["retries"], 0)
        self.assertEqual(snapshot["requests"]["fallbacks"], 0)
        self.assertNotIn(RAW_SECRET, "\n".join(logs.output))

    def test_gemini_stream_before_first_token_retries_once(self):
        self.app.config.update(
            PROVIDER_RETRY_MAX_RETRIES=1,
            GEMINI_MODEL="primary-model",
            GEMINI_FALLBACK_MODELS=[],
        )
        calls = {"count": 0}

        class FakeModels:
            def generate_content_stream(self, **kwargs):
                calls["count"] += 1
                if calls["count"] == 1:
                    raise RuntimeError(
                        "503 Service Unavailable " + RAW_SECRET
                    )
                yield SimpleNamespace(text="ok")

        fake_client = SimpleNamespace(models=FakeModels())
        with patch(
            "app.services.chat_response_service.create_client",
            return_value=fake_client,
        ):
            chunks = list(
                ChatResponseService().stream_gemini("hello")
            )

        self.assertEqual(chunks, ["ok"])
        self.assertEqual(calls["count"], 2)
        snapshot = get_registry().provider_snapshot(PROVIDER_GEMINI)
        self.assertEqual(snapshot["requests"]["retries"], 1)

    def test_partial_gemini_stream_in_chat_service_is_not_retried(self):
        self.app.config["PROVIDER_RETRY_MAX_RETRIES"] = 2
        calls = {"count": 0}

        class FakeModels:
            def generate_content_stream(self, **kwargs):
                calls["count"] += 1
                yield SimpleNamespace(text="part")
                raise RuntimeError("raw failure " + RAW_SECRET)

        fake_client = SimpleNamespace(models=FakeModels())
        chunks = []
        with patch(
            "app.services.chat_response_service.create_client",
            return_value=fake_client,
        ):
            with self.assertRaises(GeminiProviderError) as raised:
                for chunk in ChatResponseService().stream_gemini("hello"):
                    chunks.append(chunk)

        self.assertEqual(chunks, ["part"])
        self.assertEqual(calls["count"], 1)
        self.assertEqual(
            str(raised.exception), "Gemini stream was interrupted."
        )
        snapshot = get_registry().provider_snapshot(PROVIDER_GEMINI)
        self.assertEqual(snapshot["requests"]["retries"], 0)


class ProviderHealthEndpointTests(ResilienceAppTestCase):
    def tearDown(self):
        db.session.remove()
        db.drop_all()
        super().tearDown()

    def test_provider_health_endpoint_requires_auth_and_is_sanitized(self):
        db.create_all()
        registry = get_registry()
        registry.before_call(PROVIDER_GEMINI)
        registry.record_failure(
            PROVIDER_GEMINI,
            make_failure(PROVIDER_GEMINI, CATEGORY_TIMEOUT, OPERATION_CHAT),
        )
        headers = {
            "Authorization": "Bearer "
            + create_access_token(identity="1")
        }
        client = self.app.test_client()

        unauthorized = client.get("/api/health/providers")
        self.assertEqual(unauthorized.status_code, 401)

        response = client.get("/api/health/providers", headers=headers)
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        body = response.get_data(as_text=True)
        self.assertTrue(payload["success"])
        self.assertIn(PROVIDER_OLLAMA, payload["providers"])
        self.assertIn(PROVIDER_GEMINI, payload["providers"])
        self.assertEqual(
            payload["providers"][PROVIDER_GEMINI]["last_failure_category"],
            CATEGORY_TIMEOUT,
        )
        policy = payload["policy"]
        self.assertEqual(policy["timeouts"]["gemini_chat_ms"], 12345)
        self.assertEqual(policy["timeouts"]["ollama_seconds"], 42)
        self.assertEqual(policy["retry"]["max_retries"], 1)
        self.assertEqual(policy["circuit_breaker"]["failure_threshold"], 3)
        self.assertTrue(policy["routing"]["gemini_enabled"])
        self.assertTrue(policy["routing"]["ollama_enabled"])
        self.assertTrue(policy["routing"]["auto_fallback_enabled"])
        self.assertTrue(policy["routing"]["explicit_provider_isolation"])
        self.assertNotIn(RAW_SECRET, body)
        self.assertNotIn("Authorization", body)
        self.assertNotIn("Gemini API key", body)


if __name__ == "__main__":
    unittest.main()

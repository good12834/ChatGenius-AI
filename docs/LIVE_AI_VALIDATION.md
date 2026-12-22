# Live AI Validation

This document tracks Phase 12.7 production-readiness validation against live
providers. Each section distinguishes what was implemented, what was verified
live, and what remains pending.

## Phase 12.7.2 — Live Ollama integration testing

Status: **implemented and verified live for local text, streaming, embeddings,
routing, chat APIs, Agent Core, and a bounded unified workflow**. Vision live
validation remains pending because the configured vision model is not installed.

### Environment

- Ollama endpoint: `http://127.0.0.1:11434`
- Configured chat model: `llama3.2:1b`
- Configured code model: `llama3.2:latest`
- Configured embedding model: `nomic-embed-text`
- Configured vision/image model: `llava:7b` (**not installed in local Ollama**)
- `GEMINI_ENABLED=true` during the live run, with every Gemini entry point
  patched to raise on call. This proves explicit local requests never fall
  through to the cloud provider.

### How to run

```powershell
Set-Location C:/Users/goodp/ChatGenius-AI/backend
$env:RUN_LIVE_OLLAMA_TESTS = "1"
python -m pytest tests/test_live_ollama.py -q
```

Without `RUN_LIVE_OLLAMA_TESTS=1`, the live test module is skipped so the
default backend suite stays offline.

### Verified live results

Command run on 2026-12-22:

```text
tests/test_live_ollama.py ..s........
10 passed, 1 skipped in 214.42s
```

The one skipped test is the configured vision-model diagnostic
(`llava:7b` is not installed).

Live paths exercised through the application code:

- Ollama connectivity, model inventory, and configured chat/embedding models
- `OllamaService.generate_response` and `UnifiedAIRouter` local/explicit-model
  routes
- `ProviderRuntime` local route resolution, non-streaming messages, and
  streaming messages
- `embedding_service.create_embedding` / `create_embeddings`
- `ChatResponseService` local generation and native NDJSON streaming
- `POST /api/chat` non-streaming and SSE streaming with local mode
- Legacy `POST /api/chat/stream` SSE streaming with a seeded local `AIModel`
- `AgentOrchestrator.run` in Agent Core with a local model
- Bounded `UnifiedWorkflowService` run executing data + coding agents locally
- Missing-model error handling against the live Ollama server (sanitized
  `RuntimeError`, no raw provider error leaked)

### Bugs found and fixed during live validation

- `ChatResponseService` read provider settings only from environment variables
  and ignored Flask app config. It now reads app config inside an app context
  with environment fallback, applies `num_ctx`/timeouts consistently, and
  parses Ollama's native NDJSON stream in addition to SSE-framed lines.
- `ChatOrchestrator.stream` replayed tokens from the function-calling loop and
  then streamed the final answer a second time, duplicating tokens and making
  a second Ollama call. It now streams the answer once, with a fallback token
  emission path only when the loop produced no token events.
- `OllamaService.generate_response` forwarded raw Ollama `ResponseError` and
  request error details. It now raises sanitized user-facing `RuntimeError`
  messages.
- Added `OLLAMA_CONTEXT_LENGTH` to `Config` so context-length configuration is
  available through app config consistently.

Offline regression coverage for these fixes lives in
`backend/tests/test_chat_provider_paths.py` (expanded to 25 tests in Phase
12.7.3).

### Full backend regression

Default offline suite after Phase 12.7.2 changes:

```text
596 passed, 22 skipped, 2 warnings in 175.65s
```

Skipped tests are 11 interactive browser-driver tests (unavailable in the
backend Python environment) and 11 opt-in live Ollama tests (module-level skip
when `RUN_LIVE_OLLAMA_TESTS` is unset). The 2 warnings are pre-existing
SQLAlchemy `LegacyAPIWarning`s in `test_agent_platform_api.py`.

## Phase 12.7.3 — Live Gemini integration testing

Status: **implemented and verified live for plain Gemini text, streaming,
routing, chat APIs, Agent Core, and a bounded unified workflow**. Gemini
grounded-search live acceptance remains pending (see below).

### Environment

- Gemini endpoint: official `google-genai` SDK using `GEMINI_API_KEY` from
  `backend/.env` (never printed or logged by the tests).
- Configured primary model: `gemini-3.5-flash-lite`
- Configured fallback chain: `gemini-3.5-flash,gemini-2.5-flash,gemini-3.8-flash`
- `GEMINI_ENABLED=true`, `GEMINI_TIMEOUT_MS=15000`, `GEMINI_CACHE_TTL_MS=0`
  during the live run.
- Every Ollama entry point is patched to raise in the Gemini tests, proving
  explicit Gemini/cloud requests never fall through to the local provider.
  The separate explicit-local test patches every Gemini entry point to raise,
  proving explicit Ollama requests stay local.

### How to run

```powershell
Set-Location C:/Users/goodp/ChatGenius-AI/backend
$env:RUN_LIVE_GEMINI_TESTS = "1"
python -m pytest tests/test_live_gemini.py -q
```

Without `RUN_LIVE_GEMINI_TESTS=1`, the module is skipped so the default backend
suite stays offline. Credentials come only from environment variables / the
gitignored `.env` loaded through Flask config.

### Verified live results

Command run on 2026-12-22:

```text
tests/test_live_gemini.py ............
12 passed in 40.25s
```

A second consecutive run also passed:

```text
12 passed in 51.09s
```

Live paths exercised through the application code:

- API-key/model configuration without exposing credentials or full auth headers
- Gemini connectivity and configured model availability via
  `create_client(...).models.get(...)`
- `GeminiService.generate_response` and `GeminiService.stream_response`
- `UnifiedAIRouter.generate` with explicit `cloud` and `gemini` selections
- `ProviderRuntime.resolve_route`, `generate_messages`, and `stream_messages`
  on Gemini
- `ChatResponseService.generate` and `stream_generate` on cloud/Gemini
- `POST /api/chat` non-streaming (cloud) and SSE streaming (explicit Gemini)
- `AgentOrchestrator.run` and `AgentOrchestrator.stream` with Gemini
- Bounded `UnifiedWorkflowService` run executing data + coding agents with
  `requested_model="gemini"` (code execution disabled in this live workflow
  test so it does not pause for human approval)
- Unavailable-model error against the live API returns the sanitized
  `GeminiProviderError("Gemini is temporarily unavailable.")`
- Simulated authentication, quota (`429 RESOURCE_EXHAUSTED`), and timeout
  errors stay sanitized through `GeminiService`, `ChatResponseService`, and
  `POST /api/chat`; API key, Authorization header, and raw provider status text
  never appear in messages or logs

Note: during live probing the free-tier API intermittently returned `503`/`504`
on some models and `gemini-2.5-flash` occasionally returned a client error.
The model failover chain recovered in all accepted runs; the live workflow test
performs one bounded retry to tolerate transient provider 5xx responses.

### Bugs found and fixed during live validation

- `ChatResponseService` now reads `GEMINI_API_KEY`, `GEMINI_MODEL`, and
  `GEMINI_TIMEOUT_MS` from Flask app config with environment fallback, uses the
  shared `create_client(api_key, timeout_ms)`, and returns/raises sanitized
  errors without logging raw provider details.
- `create_client` now sets `http_options.retry_options={"attempts": 1}` so the
  SDK's hidden multi-attempt retries cannot consume the whole request timeout;
  bounded model failover is owned by the service layer.
- `GeminiService`, `GeminiSearchService`, and `ResearchService` wrap client
  initialization failures and final failures with sanitized
  `GeminiProviderError` messages, log only exception types, and raise
  `from None` so raw provider errors/keys are not chained into logs.
- `ProviderRuntime.resolve_route` no longer rewrites explicit `gemini`/`cloud`
  selections to local Ollama when `GEMINI_ENABLED=false`; explicit cloud routes
  stay on Gemini and fail with a sanitized disabled error. Only `auto` mode may
  fall back to local Ollama.
- Specialized agents (`DataAgent`, `DocumentAgent`, `KnowledgeAgent`,
  `MemoryAgent`; `CodingAgent` already did) propagate `context.requested_model`
  instead of hardcoding `"auto"`, so a Gemini workflow really uses Gemini.
- `AIFunctionCaller` provider-failure messages are provider-neutral
  ("Check that the selected AI provider is configured and running.") instead
  of claiming Ollama is down.
- `ChatOrchestrator.stream` search failures emit a generic error message and
  log only the exception type.

Offline regression coverage for these fixes lives in
`backend/tests/test_chat_provider_paths.py` (25 tests, all passing).

### Full backend regression

Default offline suite after Phase 12.7.3 changes:

```text
609 passed, 34 skipped, 2 warnings in 125.59s
```

Skipped tests are 11 interactive browser-driver tests (unavailable in the
backend Python environment), 11 opt-in live Ollama tests, and 12 opt-in live
Gemini tests. The 2 warnings are pre-existing SQLAlchemy `LegacyAPIWarning`s in
`test_agent_platform_api.py`.

### Pending / partial for Phase 12.7

- **Vision live validation**: pending. `llava:7b` is configured as the image
  model but is not installed locally; `test_configured_vision_model_diagnostic`
  skips until it is available.
- **Gemini grounded search live acceptance**: pending. Google Search grounding
  returns a project-wide `429 RESOURCE_EXHAUSTED` on the current key/project
  (no billing). Plain Gemini and the non-grounded fallback paths are validated;
  grounded search must be re-tested with a billed/new key or keyed search
  provider.
- **Provider fallback/timeout/rate-limit handling**: pending Phase 12.7.4.
- **Real multi-agent workflow acceptance**: pending Phase 12.7.5. The bounded
  data + coding workflow in Phase 12.7.2 only proves a local Ollama multi-agent
  run; the Phase 12.7.3 Gemini workflow run is a bounded cloud-provider check.
- **Persistence/crash recovery, security/ownership/approval audit,
  performance/concurrency, deployment readiness/observability, final report**:
  pending Phases 12.7.6–12.7.10.
- **Phase 10.2 browser isolation certification**: remains a separate mandatory
  release gate at **0/8**; no browser isolation claim is made here.
- `.env.example` still documents older example defaults (for example
  `gemma4:e4b`, `OLLAMA_TIMEOUT=120`, `OLLAMA_CONTEXT_LENGTH=8192`) that differ
  from the local `.env`; deployment-readiness work should reconcile examples.

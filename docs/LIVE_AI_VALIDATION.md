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
`backend/tests/test_chat_provider_paths.py` (12 tests).

### Full backend regression

Default offline suite after Phase 12.7.2 changes:

```text
596 passed, 22 skipped, 2 warnings in 175.65s
```

Skipped tests are 11 interactive browser-driver tests (unavailable in the
backend Python environment) and 11 opt-in live Ollama tests (module-level skip
when `RUN_LIVE_OLLAMA_TESTS` is unset). The 2 warnings are pre-existing
SQLAlchemy `LegacyAPIWarning`s in `test_agent_platform_api.py`.

### Pending / partial for Phase 12.7

- **Vision live validation**: pending. `llava:7b` is configured as the image
  model but is not installed locally; `test_configured_vision_model_diagnostic`
  skips until it is available.
- **Live Gemini validation**: pending Phase 12.7.3.
- **Provider fallback/timeout/rate-limit handling**: pending Phase 12.7.4.
- **Real multi-agent workflow acceptance**: pending Phase 12.7.5. The bounded
  data + coding workflow above only proves a local Ollama multi-agent run.
- **Persistence/crash recovery, security/ownership/approval audit,
  performance/concurrency, deployment readiness/observability, final report**:
  pending Phases 12.7.6–12.7.10.
- **Phase 10.2 browser isolation certification**: remains a separate mandatory
  release gate at **0/8**; no browser isolation claim is made here.
- `.env.example` still documents older example defaults (for example
  `gemma4:e4b`, `OLLAMA_TIMEOUT=120`, `OLLAMA_CONTEXT_LENGTH=8192`) that differ
  from the local `.env`; deployment-readiness work should reconcile examples.

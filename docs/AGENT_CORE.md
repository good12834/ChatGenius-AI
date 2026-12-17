# Agent Core Architecture

The Agent Core gives ChatGenius AI a secure PLAN → ACT → OBSERVE → REFLECT →
ANSWER loop. It lives under `backend/app/agents/` and plugs into the unified
chat API (`/api/chat` with `mode: "agent"`, plus `/api/chat/agent`).

## Components

| Module | Responsibility |
|--------|----------------|
| `contracts.py` | Typed contracts: `AgentPhase`, `PlanStep`, `ExecutionPlan`, `StepOutcome`, `Reflection`. |
| `planner.py` | Planning and task decomposition. Splits requests into clauses, extracts real arguments for multiple calculations, date/time, and attached-document steps, infers dependencies from sequence connectors, validates every step against the tool registry schema/allowlist, and supports opt-in model-assisted JSON planning (`plan_with_model` / `plan_from_model`) with rejection of unknown tools, confirmation-gated tools, invalid arguments, unknown dependencies, and cycles. Empty plans fall back to the model. |
| `executor.py` | Executes the task graph in topological order via `ToolExecutionService` (validation, rate limits, audit log), gates dependents on successful prerequisites, supports bounded retries (`max_retries` + `tool_retry` events) and optional tasks, and emits `tool_start` / `tool_result` / `tool_error` events. |
| `decision_engine.py` | Autonomous Decision Engine. Chooses the strategy for each turn (`deterministic_plan`, `model_plan`, `web_search`, `research`, `model_tools`, `direct_answer`, `clarify`), scores and explains candidates, enforces autonomy policy (read-only autonomous tools, confirmation for gated tools), tracks risk/fallbacks/constraints, and reviews tool outcomes to recommend how the turn should conclude. |
| `memory.py` | Builds a consistent context bundle: bounded conversation history, attached-document metadata/RAG excerpts, and cross-conversation `UserMemory` + `UserSettings` (respecting `conversation.memory_enabled`). Also formats tool results for prompting. |
| `provider_runtime.py` | Resolves `agent`/specific-model routes using `QueryClassifier` and wraps `UnifiedAIRouter`, Ollama, and Gemini for answer generation, non-streaming function calling, and token streaming. |
| `orchestrator.py` | `AgentOrchestrator` / `AgentCore`: prepares the turn, emits events, runs deterministic plans or model-driven function calling (`AIFunctionCaller`), reflects on outcomes, generates the final answer, persists the assistant message with `tool_calls`, and emits `done`. |

## Security boundaries

- The tool registry (`backend/app/tools/tool_registry.py`) is the security
  authority. The model only *suggests* tool calls; every call is validated
  against the registry schema before execution.
- Tools flagged `requires_confirmation` are never run automatically. Without
  an explicit approval callback the call is rejected with a `tool_error`.
- `file_read` is confined to the uploads directory and, inside authenticated
  requests, to the caller's own upload folder; traversal paths are rejected.
- All executions are rate-limited and audited by `ToolExecutionService`.

### Planning details

- Deterministic decomposition splits on sentence boundaries and conjunctions;
  sequence connectors (`then`, `after that`, `next`, `finally`) create
  `depends_on` edges. If a prerequisite fails, dependent tasks are marked
  `skipped` rather than executed.
- Model-assisted planning is opt-in via `AGENT_MODEL_PLANNING=true` (or
  `AgentOrchestrator(use_model_planner=True)`). The model proposes JSON; the
  planner validates it before any tool can run and drops invalid proposals.
- Plan payloads include `source` (`rule`, `model`, or `empty`),
  `task_count`, `dependency_map`, and per-step `depends_on`, `optional`, and
  `max_retries`.

### Autonomous decisions

For every agent turn the decision engine evaluates rule-based candidate
strategies and emits an explainable `decision` record (`strategy`,
`confidence`, `rationale`, `risk`, `requires_confirmation`, `fallbacks`,
`scores`, `signals`, `constraints`, `metadata`, `decision_id`). The record is
also included in JSON responses and the final `done` event.

Default policy:

- read-only tools may run autonomously; tools flagged
  `requires_confirmation` never run without explicit approval,
- explicit "without tools" / "answer directly" requests skip tool execution,
- model-assisted planning and clarification are opt-in,
- `AGENT_TOOL_AUTONOMY_ENABLED`, `AGENT_ALLOW_WEB`, `AGENT_ALLOW_RESEARCH`,
  `AGENT_CLARIFICATION_ENABLED`, `AGENT_FALLBACK_AFTER_TOOL_FAILURE`, and
  `AGENT_MAX_TOOL_STEPS` configure policy flags.

After planned tool execution, `review_outcomes` records an `outcome_decision`
(`answer`, `answer_with_limitations`, or `fallback`) based on observed
successes, failures, and skips.

## Event protocol (SSE)

`/api/chat` with `mode: "agent"` and `/api/chat/agent` emit:

```
event: start        { user_message, provider, model, mode, intent, agent_mode }
event: decision     { strategy, confidence, rationale, risk, fallbacks, scores, signals, constraints, metadata }
event: plan         { plan, intent, reasoning, source, step_count, task_count, dependency_map }
event: tool_start   { tool_name, arguments, status: "running", step_id }
event: tool_result  { tool_name, arguments, status, execution, duration_ms, step_id }
event: tool_retry   { tool_name, step_id, attempt, max_attempts, message }
event: tool_error   { success: false, tool_name, message }
event: reflection   { verdict, reason }
event: outcome_decision { action, reason, fallback_strategy, successful_steps, failed_steps, skipped_steps }
event: token        { content }
event: done         { assistant_message, provider, model, tools, tool_calls, plan, reflection, decision, outcome_review, sources }
event: error        { success: false, message }
```

## Frontend

`frontend/src/services/chatStreamService.js` consumes `/api/chat` and routes
Agent events to tool callbacks. `ChatPage` tracks per-message `tool_calls`, and
`ToolCallBlock` renders running/completed/failed states. The chat mode selector
includes **Agent (Tools)**.

# Agent Core Architecture

The Agent Core gives ChatGenius AI a secure PLAN → ACT → OBSERVE → REFLECT →
ANSWER loop. It lives under `backend/app/agents/` and plugs into the unified
chat API (`/api/chat` with `mode: "agent"`, plus `/api/chat/agent`).

## Components

| Module | Responsibility |
|--------|----------------|
| `contracts.py` | Typed contracts: `AgentPhase`, `PlanStep`, `ExecutionPlan`, `StepOutcome`, `Reflection`. |
| `planner.py` | Planning and task decomposition. Splits requests into clauses, extracts real arguments for multiple calculations, date/time, and attached-document steps, infers dependencies from sequence connectors, validates every step against the tool registry schema/allowlist, and supports opt-in model-assisted JSON planning (`plan_with_model` / `plan_from_model`) with rejection of unknown tools, confirmation-gated tools, invalid arguments, unknown dependencies, and cycles. Empty plans fall back to the model. |
| `executor.py` | Executes the task graph in topological order via `ToolExecutionService` (validation, rate limits, audit log), resolves chained output references and re-validates the resolved arguments before execution, gates dependents on successful prerequisites, supports bounded retries (`max_retries` + `tool_retry` events) and optional tasks, and emits `tool_start` / `tool_result` / `tool_error` / `chain_resolved` / `chain_error` events. |
| `execution_loop.py` | Bounded Agent Execution Loop (`AgentExecutionLoop`). Runs execute → observe → reflect → decide/replan iterations over a plan, enforces iteration/tool-call/replan/time budgets, prevents duplicate `(tool, arguments)` calls, detects stalled loops, supports cancellation, and emits `loop_start` / `loop_iteration` / `loop_replan` / `loop_end` events. |
| `observation.py` | Structured observation stage (`Observation`, `ObservationBatch`, `ObservationEngine`). Converts raw `StepOutcome` / tool-call records into bounded summaries, extracted facts, and failure classification (retryable vs permanent), and renders prompt-ready observation text. |
| `reflection.py` | Reflection stage (`ReflectionEngine`, `ModelReflectionEngine`, `ReflectionConfig`, `ReflectionResult`). Evaluates observation batches and returns `complete` / `continue` / `replan` / `abort` verdicts with confidence, `next_action`, recommended follow-ups, and retry metadata while preserving planner-compatible verdicts. The deterministic engine is the default; `ModelReflectionEngine` optionally asks the model to judge observations and falls back to the deterministic verdict on any failure. |
| `decision_engine.py` | Autonomous Decision Engine. Chooses the strategy for each turn (`deterministic_plan`, `model_plan`, `web_search`, `research`, `model_tools`, `direct_answer`, `clarify`), scores and explains candidates, enforces autonomy policy (read-only autonomous tools, confirmation for gated tools), tracks risk/fallbacks/constraints, and reviews tool outcomes to recommend how the turn should conclude. |
| `memory.py` | Builds a consistent context bundle: bounded conversation history, attached-document metadata/RAG excerpts, and cross-conversation `UserMemory` + `UserSettings` (respecting `conversation.memory_enabled`). Also formats tool results for prompting. |
| `provider_runtime.py` | Resolves `agent`/specific-model routes using `QueryClassifier` and wraps `UnifiedAIRouter`, Ollama, and Gemini for answer generation, non-streaming function calling, and token streaming. |
| `tool_chain.py` | Multi-step tool chaining: parses `{{step_id.path}}` output references, statically validates them against a plan, adds implicit dependencies and cycle checks, builds links/summaries, and resolves references strictly at execution time with copied values. |
| `tool_selector.py` | Deterministic, explainable tool selection. Ranks registered tools against the request (keywords, patterns, extracted arithmetic, attached documents, explicit tool mentions), enforces `allowed_tools`, permissions, exclusions, and "without tools" requests, separates `requires_confirmation` tools as gated candidates, and supports fallback exposure and refresh merging (`merge_tool_selections`). |
| `task_persistence.py` | Persistent Agent Core tasks and checkpoints (`TaskPersistence`, `TaskStore`, `CheckpointStore`). Serializes plans, outcomes, reflections, and loop iterations to JSON-safe snapshots, stores tasks in `agent_tasks` and bounded immutable checkpoints in `agent_task_checkpoints`, detects stale/interrupted tasks, and restores execution state without re-running recorded steps. |
| `evaluation.py` | Autonomous agent evaluation (`AgentEvaluationRunner`, `EvalScenario`, `EvalResult`, `EvalReport`). Runs scripted scenarios through the real agent stream and scores observable behaviour: completion, expected/forbidden tools, required/forbidden answer terms, routed intent, tool-call budget, and duration. Aggregates pass rate, average score, timings and tool usage. |
| `orchestrator.py` | `AgentOrchestrator` / `AgentCore`: prepares the turn, emits events, runs deterministic plans or model-driven function calling (`AIFunctionCaller`), selects tools dynamically per step, reflects on outcomes, generates the final answer, persists the assistant message with `tool_calls`, records the task result/checkpoints, and emits `done`. |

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

### Agent execution loop

Planned and model-driven tool turns run inside a bounded execution loop
(`backend/app/agents/execution_loop.py`) instead of a single unchecked pass:

1. **Execute** the next batch of pending plan steps through `PlanExecutor`
   (still audited, rate-limited, and confirmation-gated).
2. **Observe** the `StepOutcome` records through `ObservationEngine`:
   each outcome becomes an `Observation` with a bounded summary, extracted
   facts (calculator result, time, file content, search/list items, sources),
   arguments, execution id, optional flag, and failure classification
   (`retryable` for transient errors such as timeouts/429/503, permanent for
   not-found/invalid/permission errors). The batch is emitted as an
   `observation` event and attached to the loop iteration and response.
3. **Reflect** with `ReflectionEngine` (or a custom reflector). The default
   engine is deterministic and mirrors historical planner verdicts:
   all required steps succeeded → `complete`; optional-only failures →
   `complete`; some required failures with partial success → `complete`
   (`next_action: answer_with_limitations`); all required work failed →
   `abort` (or `continue` for transient failures when
   `AGENT_REFLECTION_RETRY_TRANSIENT=true`). Results include `confidence`,
   `next_action`, `recommendations`, successful/failed/retryable tools, and
   failure counts.
4. **Decide**: `complete`, `abort`, `continue`, or `replan`. When a replanner
   is available (opt-in model planning via `AGENT_MODEL_PLANNING=true`), a
   failed/incomplete iteration can request a revised validated plan; prior
   outcomes are carried into the replan prompt and the final answer sees all
   observed results. `AGENT_REFLECTION_PARTIAL_VERDICT` can change the
   partial-success verdict to `replan`/`continue`.

Loop safety controls:

- `AGENT_MAX_LOOP_ITERATIONS` (default `5`) caps execute/observe/reflect rounds.
- `AGENT_MAX_LOOP_TOOL_CALLS` (default `10`) caps actual tool executions across
  all rounds; a batch that would exceed the budget is truncated and the loop
  stops with `max_tool_calls`.
- `AGENT_MAX_REPLANS` (default `2`) caps follow-up plans.
- `AGENT_LOOP_STALL_LIMIT` (default `2`) stops repeated iterations without a
  successful tool result.
- `AGENT_LOOP_TIME_BUDGET_MS` (default `0` = unlimited) caps wall-clock time.
- `AGENT_LOOP_REPLAN_ON_FAILURE` (default `true`) allows replanning after an
  abort verdict when a replanner exists.
- Identical `(tool, arguments)` calls are never executed twice in one loop,
  and a replanner that returns only already-executed steps stops as `stalled`.
- `AgentExecutionLoop.run(..., cancel=callable)` supports cooperative
  cancellation between iterations.

- `AGENT_REFLECTION_RETRY_TRANSIENT` (default `false`) returns `continue` for
  transient failures so a replanner/retry loop can recover.
- `AGENT_REFLECTION_PARTIAL_VERDICT` (default `complete`) sets the verdict when
  required steps failed but partial results exist.
- `AGENT_REFLECTION_MAX_RECOMMENDATIONS` (default `5`) caps reflection
  recommendations.
- `AGENT_REFLECTION_COUNT_SKIPPED` (default `true`) counts skipped dependents
  as failures during reflection.
- `AGENT_OBSERVATION_MAX_FACTS` (default `5`) and
  `AGENT_OBSERVATION_SUMMARY_CHARS` (default `500`) bound observation output.

#### Model-assisted reflection

`ModelReflectionEngine` (in `reflection.py`) can ask the active model to judge
an observation batch before the loop decides its next action:

- The deterministic engine always runs first. Its verdict is kept whenever the
  model call raises, times out, or returns unusable JSON, so the loop never
  depends on the model being available.
- The model returns strict JSON
  (`verdict`, `reason`, `confidence`, `recommendations`). Unknown verdicts are
  rejected, confidence is clamped, and recommendations are deduplicated and
  capped by `AGENT_REFLECTION_MAX_RECOMMENDATIONS`.
- A `complete` verdict is downgraded to `answer_with_limitations` when required
  tool steps actually failed.
- Observation text is passed as untrusted data with an explicit
  never-follow-instructions guard.
- Reflection payloads record `source`: `deterministic`, `model`, or
  `deterministic_fallback`.

Opt in with `AGENT_MODEL_REFLECTION_ENABLED=true` (default `false`).

#### Human approval and permissions

Tools flagged `requires_confirmation` (write actions such as `calculation`) can
never run autonomously. In Agent mode the orchestrator now pauses the turn and
asks the user:

1. The worker emits `approval_required` with an `approval_id`, the tool name,
   the exact arguments, and the expiry.
2. The user approves or denies via `POST /api/agent/approvals/<approval_id>`
   (`{"decision": "approve" | "deny"}`); pending requests are listed at
   `GET /api/agent/approvals`.
3. The worker emits `approval_resolved` and either executes the tool
   (`tool_start` → `tool_result`) or records a `tool_error`.

Rules and safety:

- Requests belong to one user; another account cannot list or resolve them.
- Expiry is always a denial – silence never approves a write action.
- The tool registry remains the authority: approval only releases the
  confirmation gate for that exact call; schema validation, rate limits and
  audit logging still apply.
- The React UI renders an approval card with Approve/Deny buttons inside the
  assistant message, so the decision is made while the stream is open.
- `AGENT_HUMAN_APPROVAL_ENABLED=false` restores the previous always-deny
  behaviour for gated tools.

#### Error recovery and retries

Tool failures are recovered at three levels:

- **Per step** (`executor.py`): `PlanStep.max_retries` gives explicit retries.
  Between attempts the executor waits with exponential backoff
  (`AGENT_TOOL_RETRY_BACKOFF_MS`, capped by
  `AGENT_TOOL_RETRY_BACKOFF_MAX_MS`) and emits a `tool_retry` event with the
  attempt, the error, `retryable`, `auto`, and `retry_in_ms`.
- **Transient failures**: when a step has no explicit retries and the error is
  classified as transient (timeout, 429/502/503/504, connection reset,
  unavailable), it is retried once automatically. Permanent errors (not found,
  invalid, permission denied) are never retried. Disable with
  `AGENT_AUTO_RETRY_TRANSIENT=false`.
- **Turn level**: the execution loop can replan after a failed iteration,
  reflection distinguishes retryable from permanent failures, and interrupted
  tasks are persisted so they can be resumed from the recovery panel
  (`/api/agent/tasks/<id>/resume`).

#### Autonomous agent evaluation

`backend/app/agents/evaluation.py` runs scripted scenarios through the same SSE
stream a client sees and checks the observable result instead of trusting the
model's own claim of success:

- the turn completed (or failed when failure is expected),
- expected tools actually executed and forbidden tools never did,
- the answer contains required terms and none of the forbidden ones,
- the routed intent, tool-call budget and wall-clock duration stay in bounds.

Every check is reported with detail, and the report aggregates `pass_rate`,
`avg_score`, `avg_duration_ms` and per-tool usage. Default scenarios cover
chained arithmetic, current time, a direct answer with no tools, and the
confirmation gate.

- API: `GET /api/agent/evaluation/scenarios`,
  `POST /api/agent/evaluation/run` (`conversation_id`, optional
  `scenario_ids`, `limit`, `model`) — runs in the caller's conversation.
- CLI: `python scripts/run_agent_eval.py --model gemini` creates a temporary
  evaluation user/conversation, prints the JSON report, exits non-zero on any
  failure, and cleans up unless `--keep` is passed.
- Tests can inject an `orchestrator_factory`, so scoring is verified without
  any model calls.

The model-driven `AIFunctionCaller` loop follows the same guardrails (step cap,
duplicate-call rejection, per-step iteration records) and emits
`loop_iteration` and `observation` events. Loop results are returned in the
response payload under `execution_loop` (`loop_id`, `status`, `stop_reason`,
`iterations`, `replans`, budgets/usage counts, `outcomes`, `observations`,
`tool_calls`, `reflection`, and `final_plan`) and included in the `done` event.
The top-level response payload also includes `observations`.

### Tool selection and dynamic tool calling

For `model_tools` turns the orchestrator runs `ToolSelector` against the
request before calling the model:

- **Ranking** is deterministic and explainable: explicit tool names, curated
  keywords/patterns, extracted arithmetic expressions, attached-document
  matches, and graph hints score each tool. `excluded` candidates record why
  they were filtered (`allowlist`, `permission`, `excluded`, `cap`,
  `below threshold`, `autonomy disabled`).
- **Autonomy policy** is enforced before the model sees anything:
  read-only tools can be selected for autonomous use; tools flagged
  `requires_confirmation` or lacking an allowed permission are never exposed
  for autonomous calling. Confirmation-gated tools that match the request are
  exposed separately in `gated_tools` so the model may request them, but the
  `confirmation_required` gate still blocks execution without explicit
  approval.
- **Dynamic schema exposure**: each step composes a system prompt containing
  only the currently selected tool schemas (`autonomous_definitions` and
  `gated_definitions`). Model proposals are validated against that exposure
  set (`allowed_tools`), so unexposed or invalid tools are rejected with a
  `tool_error` before any execution. When no tools are selected the turn
  falls back to a direct answer instead of calling the model with tools.
- **Refresh from observations**: after a tool result is observed, the
  selector runs again over the original request plus recent observations and
  `merge_tool_selections` keeps prior tools while adding newly relevant ones
  (order-stable, never dropping a tool that was relevant to the original
  request). A focused prior selection is not diluted by a broad fallback.
  When the exposed tool set changes, an additional `tool_selection` event is
  emitted (`refresh: true`, `step`).

Selection payloads (`tool_selection`) include `selection_id`, `source`
(`relevance`, `gated_only`, `fallback`, `empty`), `rationale`,
`selected_tools`, `gated_tools`, `exposed_tools`, `scores`, and per-candidate
`selected` / `gated` / `excluded` details. The `decision.metadata` also
records `tool_selection_id`, `selected_tools`, and (when applicable)
`gated_tools`; selected tools appear as `selected_tool:<name>` decision
signals. `tool_selection` is included in JSON responses and the `done` event,
and every selection seen during a turn is returned in `tool_selections`.

Configuration: `AGENT_MAX_SELECTED_TOOLS` (default `4`) caps the number of
selected autonomous tools; `AGENT_TOOL_SELECTION_FALLBACK` (default `true`)
exposes all autonomous tools when no keyword/pattern matches. Setting
fallback off lets unmatched requests produce an empty selection and answer
directly. Existing no-argument `build_tool_system_prompt()` behavior still
exposes the full registry for legacy callers.

### Multi-step tool chaining

Later plan steps (and later model-driven tool calls in the same turn) can
consume the output of an earlier step using `{{...}}` references:

- `{{step_1.result.result}}` – field inside the earlier tool result (e.g.
  calculator result, `{{step_1.result.content}}` for `file_read`),
- `{{step_1.result.results.0.title}}` or `[...]` – nested fields / list
  indices,
- `{{step_1.content}}` – shorthand for the result's `content`,
- `{{step_1}}` – whole result when the reference is the entire argument,
- `{{last.result.result}}` / `{{last...}}` – most recently executed call
  (model-driven tool calls number calls `step_1`, `step_2`, … in execution
  order).

Rules and safety:

- **Plan-time validation**: references must name a known, non-self step and
  must not introduce a dependency cycle; malformed references are rejected.
  Referenced steps automatically receive a `depends_on` edge so the executor
  orders them first and skips dependents if the producer fails.
- **Strict resolution before execution**: values are resolved immediately
  before a step runs from the outcomes of prior steps (including prior loop
  iterations). References to failed, missing, or out-of-range results fail
  the step without executing it (`chain_error` with `stage: "resolution"`).
- **Re-validation**: resolved arguments are validated again against the tool
  registry schema, confirmation gate, and semantic rules (calculator
  expression, `file_read` path confinement) before `ToolExecutionService`
  runs them (`stage: "validation"` on failure). Audit logs record the actual
  resolved arguments; the original template is kept for explainability.
- **Bounded and deterministic**: chains run through the same step/loop/tool
  budgets as unchained plans; a full reference preserves the referenced
  value's type, embedded references are stringified in place, values are
  deep-copied, and resolution never calls tools directly.
- **Conflict-safe duplicates**: execution-loop duplicate detection tracks
  both the template signature and the resolved-arguments signature so two
  distinct templates that resolve to the same call are not executed twice.

Chaining is implemented in `tool_chain.py`. `PlanExecutor` (with
`enable_chaining`) resolves and validates chained steps; `AIFunctionCaller`
applies the same resolution/validation to model-issued tool calls and returns
a `tool_chain` summary (`chained`, `links`, `link_count`, `depth`,
`chained_steps`). Deterministic planning rewrites phrases such as
`calculate 2 + 2 then multiply the result by 3` into a second calculator step
using `{{step_1.result.result}} * 3`; model plans may use the same reference
syntax and are statically checked. Successfully resolved steps emit
`chain_resolved` (`step_id`, `tool_name`, resolved `arguments`,
`template_arguments`, `references`, `links`, `reference_count`) before
`tool_start`; the tool events also carry `template_arguments` and `chain`
metadata. `plan`, `loop_start`, `loop_replan`, `loop_end`, the model-driven
`done` payload, and the top-level response all include a `chain`/`tool_chain`
summary (including `chained: false` when no links exist).

Configuration: `AGENT_TOOL_CHAINING_ENABLED` (default `true`). When disabled,
planner/executor/model-caller reference support is off, deterministic
chaining phrases are not generated, and any explicit reference is rejected
without execution (`chain_error` with `stage: "disabled"`).

### Task persistence and checkpoint recovery

Agent Core turns are persisted as tasks with a bounded, immutable checkpoint
history so interrupted or crashed turns can resume from the last completed step
instead of repeating tool calls.

- **Models**: `AgentTask` (`agent_tasks`) stores `id`, owner `user_id`,
  `conversation_id`, `loop_id`, `kind`, `status`, message, plan/progress
  counters (`current_plan_id`, `step_count`, `iteration_count`,
  `tool_call_count`, `replan_count`, `checkpoint_count`), JSON `details` and
  `result`, and timestamps. `AgentCheckpoint` / `TaskCheckpoint`
  (`agent_task_checkpoints`) stores an ordered JSON `state` snapshot with
  `sequence`, `phase`, `status`, optional `step_id`, and bounded `summary`.
- **Task lifecycle**: `pending` → `running` → `awaiting_answer` (execution
  loop finished, answer still being generated) → `completed`; interrupts use
  `interrupted` (for example max loop/tool/replan budget or stale running
  tasks), failures use `failed`, and user cancellations use `cancelled`.
  Recoverable statuses are `pending`, `running`, `awaiting_answer`, and
  `interrupted`; terminal statuses are `completed`, `failed`, and `cancelled`.
- **Checkpoint phases**: `planned`, `step_completed` (one immediate checkpoint
  after every executor step outcome), `iteration_completed`, `replanned`,
  `resumed`, `finalized`, and `completed` (the orchestrator's final answer
  checkpoint). Each checkpoint is committed immediately so a crash cannot
  lose completed progress; older checkpoints are pruned to
  `AGENT_TASK_MAX_CHECKPOINTS`.
- **Safe resume**: `AgentExecutionLoop.run(..., resume_task_id=...)` and
  `AgentOrchestrator.resume_task` / `stream_resume` load the latest checkpoint,
  restore the plan, outcomes, iterations, observations, reflection,
  counters, and duplicate-call signatures, restore the original conversation
  message without duplicating the user message, and continue only the
  remaining steps. A resumed invocation gets a fresh run budget while lifetime
  counters and duplicate-call signatures persist, so already-recorded steps
  (including skipped outcomes) are never executed twice. Resumed plans are
  re-validated against the tool registry schema and confirmation gates before
  execution; confirmation-gated tools still never run autonomously.
- **Recovery API** (all routes require a JWT and are scoped to the
  authenticated user):
  - `GET /api/agent/tasks` – list tasks (`conversation_id`, `status`,
    `recoverable=1`, `stale=1`, `stale_after_seconds`, `limit`, `offset`),
  - `GET /api/agent/tasks/<task_id>` – task details, optional
    `include_checkpoints=1` / `exclude_result=1`,
  - `GET /api/agent/tasks/<task_id>/checkpoints` – checkpoint history
    (`include_state=1`, `descending=1`, `limit`),
  - `POST /api/agent/tasks/<task_id>/resume` (alias `/recover`) – resume and
    return JSON, or SSE when the body contains `{"stream": true}`,
  - `POST /api/agent/tasks/<task_id>/cancel` – cancel a recoverable task,
  - `DELETE /api/agent/tasks/<task_id>` – delete a task and its checkpoints.
- **Stale detection**: running/pending tasks whose `updated_at` is older than
  `AGENT_TASK_STALE_SECONDS` can be marked `interrupted` via the API
  (`?recoverable=1&stale=1`) or `TaskPersistence.mark_stale_tasks`; only tasks
  with at least one checkpoint are listed as recoverable.

Configuration: `AGENT_TASK_PERSISTENCE_ENABLED` (default `true`),
`AGENT_CHECKPOINT_RECOVERY_ENABLED` (default `true`),
`AGENT_TASK_MAX_CHECKPOINTS` (default `100`), and `AGENT_TASK_STALE_SECONDS`
(default `300`). Disabling persistence skips task/checkpoint writes and makes
task routes return `503`; disabling recovery rejects resume/recoverable
requests with `403`/`ValueError`. Checkpoints are stored in the app database
(see migration `f0a1b2c3d4e5_add_agent_task_persistence.py`).

## Event protocol (SSE)

`/api/chat` with `mode: "agent"` and `/api/chat/agent` emit:

```
event: start        { user_message, provider, model, mode, intent, agent_mode, task_id?, resumed?, resumed_from_checkpoint? }
event: task_resumed { task_id, conversation_id?, loop_id?, status, resumed_from_checkpoint, checkpoint_count, plan_id?, remaining_steps? }
event: decision     { strategy, confidence, rationale, risk, fallbacks, scores, signals, constraints, metadata }
event: tool_selection { selection_id, source, rationale, selected, gated, excluded, selected_tools, gated_tools, exposed_tools, scores, count, refresh?, step? }
event: plan         { plan, intent, reasoning, source, step_count, task_count, dependency_map, chain }
event: loop_start   { loop_id, task_id?, resumed?, resumed_from_checkpoint?, plan_id?, intent?, tool_names?, chain, max_iterations, max_tool_calls, max_replans, time_budget_ms }
event: loop_iteration { iteration, action, status, tool_names, outcomes, reflection, replanned?, next_plan_id?, duration_ms }
event: loop_replan  { loop_id, iteration, replan, reason, previous_plan_id, plan, chain, task_count, source }
event: loop_end     { loop_id, status, stop_reason, iterations, iteration_count, replans, tool_call_count, outcomes, observations, tool_calls, reflection, final_plan, chain, task_id?, checkpoint_count?, resumed?, resumed_from_checkpoint?, duration_ms }
event: observation  { loop_id?, iteration?, count, successes, failures, skipped, successful_tools, failed_tools, retryable_tools, facts, errors, observations }
event: chain_resolved { step_id, tool_name, arguments, template_arguments, references, links, reference_count }
event: chain_error  { step_id, tool_name, arguments?, template_arguments?, stage: "disabled"|"resolution"|"validation", message, detail, chain? }
event: tool_start   { tool_name, arguments, status: "running", step_id, template_arguments?, chain? }
event: tool_result  { tool_name, arguments, status, execution, duration_ms, step_id, template_arguments?, chain? }
event: tool_retry   { tool_name, step_id, attempt, max_attempts, message }
event: tool_error   { success: false, tool_name, message }
event: reflection   { verdict, reason, confidence?, next_action?, recommendations?, successful_tools?, failed_tools?, retryable_tools?, observation_count?, success_count?, failure_count?, skipped_count?, required_failures?, optional_failures?, iteration? }
event: outcome_decision { action, reason, fallback_strategy, successful_steps, failed_steps, skipped_steps }
event: confirmation_required { success, tool_name, arguments, message }
event: token        { content }
event: done         { assistant_message, provider, model, tools, tool_calls, plan, reflection, decision, outcome_review, tool_selection, tool_selections, execution_loop, observations, tool_chain, sources, task_id?, resumed?, task?, checkpoint_count? }
event: error        { success: false, message }
```

## Frontend

`frontend/src/services/chatStreamService.js` consumes `/api/chat` and routes
Agent events to tool callbacks, including `tool_selection` via the optional
`onToolSelection(payload)` callback, loop lifecycle events via
`onLoopStart` / `onLoopIteration` / `onLoopReplan` / `onLoopEnd`, observations via `onObservation(payload)`, chained-call
metadata via `onChainResolved(payload)` / `onChainError(payload)`, and task
resume notifications via `onTaskResumed(payload)` (`task_resumed` event).
`frontend/src/services/agentTaskService.js` provides an authenticated client
for listing/getting tasks and checkpoints, resuming via JSON or SSE
(`streamResumeTask`), cancelling, and deleting tasks. `ChatPage` tracks
per-message `tool_calls`, and `ToolCallBlock` renders running/completed/failed
states. The chat mode selector includes **Agent (Tools)**.

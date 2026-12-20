# Multi-Agent Core

The Multi-Agent Core coordinates several specialized agents for one chat
request. It is a **coordination layer**: every agent delegates to an existing
ChatGenius service instead of duplicating an AI capability.

Location: `backend/app/agents/multi_agent/`

## Layout

```
multi_agent/
├── __init__.py
├── base_agent.py            # BaseAgent: can_handle() + run() with error isolation
├── agent_registry.py        # AgentRegistry: register/get/best_match/select
├── agent_config.py          # AgentConfig: identity, capabilities, limits
├── agent_context.py         # AgentContext: request data + shared blackboard
├── agent_message.py         # AgentMessage: request/response/event envelopes
├── agent_result.py          # AgentResult: answer, data, error, events, children
├── agent_dispatcher.py      # AgentDispatcher: select one agent and run it
├── agent_supervisor.py      # AgentSupervisor: plan → delegate → validate → aggregate
├── agent_coordinator.py     # AgentCoordinator: delegation and fan-out
├── agent_communication.py   # AgentCommunicationBus: mailboxes + pub/sub
├── agent_validator.py       # AgentValidator: structural + credential/source checks
└── specialized/
    ├── research_agent.py
    ├── coding_agent.py
    ├── data_agent.py
    ├── document_agent.py
    ├── browser_agent.py
    ├── planning_agent.py
    ├── knowledge_agent.py
    └── memory_agent.py
```

Tests live with the rest of the backend suite:
`tests/test_agent_registry.py`, `test_agent_dispatcher.py`,
`test_agent_communication.py`, `test_agent_supervisor.py`.

## Supervisor

`AgentSupervisor` is the central coordinator for a multi-agent turn:

1. **Understand** the request through the planning agent.
2. **Identify capabilities** with word-boundary keyword rules.
3. **Select agents** from the registry (unknown names are dropped).
4. **Assign tasks**: each `SupervisorStep` carries an agent plus a concrete
   task; the same agent may appear more than once (for example, extract a PDF,
   then write the final report).
5. **Monitor execution** by emitting `multi_agent_plan`, `agent_started`,
   `agent_retry`, `agent_completed` / `agent_failed`, `supervisor_verification`
   and `supervisor_completed`, and recording per-step status, attempts and
   duration.
6. **Handle failures** with bounded retries (`max_agent_retries`, default 1)
   and by continuing with the remaining steps.
7. **Collect results**, appending prior findings to later steps' context so
   agents can build on each other.
8. **Verify completeness**: required steps are counted and the run is marked
   `complete`, `partial` or `failed`.
9. **Produce the final response**: a deterministic evidence report by default,
   or a model-synthesized answer when a `synthesis_fn` is supplied.

Example request:

> "Analyze this PDF, research the latest information about its topic,
> compare the findings, and create a report."

The planner produces an ordered step list (document extraction → research →
planning/organization), the supervisor runs each step, retries failures,
collects findings and verifies the required steps before returning the report.

## Specialized agent registry

Every agent registers its identity, capabilities, supported tools and
permissions through `AgentConfig`. `AgentRegistry.catalog()` returns the
declarative registry:

```python
build_default_registry().catalog()
# {
#   "research": {
#     "agent": "research",
#     "name": "Research Agent",
#     "role": "specialist",
#     "description": "Researches topics using current web sources …",
#     "capabilities": ["web_search", "source_extraction",
#                      "fact_verification", "multi_source_research"],
#     "supported_tools": ["gemini_search", "web_search"],
#     "permissions": ["web", "model"],
#     "priority": 5, "enabled": True, "class": "ResearchAgent"
#   },
#   ...
# }
```

- **capabilities** are stable identifiers used for discovery
  (`find_by_capability`).
- **match_keywords** drive dispatcher relevance scoring; when omitted they
  fall back to capabilities.
- **supported_tools** mirror the existing services each agent calls.
- **permissions** come from a fixed set (`read`, `write`, `web`, `model`,
  `memory`, `documents`, `knowledge`, `tools`), are deduplicated and filtered
  on registration, and can be queried with `find_by_permission`. Tool-level
  read/write enforcement stays in the tool registry.

## Agent-to-agent communication

Messages use one standardized envelope (`AgentMessage`):

```python
AgentMessage.create(
    sender="dispatcher",
    recipient="research",
    task_id="task_ab12",
    message_type="task_assignment",
    content="Research the latest AI news.",
    user_id=7,
)
```

Supported message types: `task_assignment`, `task_started`,
`task_completed`, `task_failed`, `result_ready`, `request_information`,
`approval_required`. Legacy `kind` values (`request`, `response`, `event`,
`error`, `handoff`) still work and map onto the standard types.

- **Validation**: unknown types/kinds, empty endpoints, invalid user ids and
  over-long task ids or content are rejected at construction.
- **Scoping**: `AgentCommunicationBus.bind_scope(user_id, task_id)` makes the
  bus reject any message for another user or task (`AgentScopeError`).
  `AgentSupervisor.run(..., task_id=...)` binds the scope and stamps each
  step with it; the dispatcher sends `task_assignment` and the agent replies
  with `task_completed` or `task_failed`.
- **Persistence**: task-scoped messages can be stored in
  `agent_task_messages` via `AgentMessageStore` (`save`, `history`,
  `available`). The supervisor wires the store automatically inside the app
  when `AGENT_MESSAGE_PERSISTENCE_ENABLED` is true (default) and the table
  exists; a failing store never breaks a turn.

## Parallel execution

Independent steps run concurrently through asyncio (`AgentSupervisor.run_async`;
`run` is the synchronous wrapper). Each agent executes in a worker thread with
its own app context because the underlying services are synchronous.

- **Maximum concurrency**: `max_concurrency` / `AGENT_MAX_CONCURRENT_AGENTS`
  (default 3, capped at 10).
- **Per-agent timeout**: `agent_timeout_seconds` /
  `AGENT_AGENT_TIMEOUT_SECONDS` (default 120). A timed-out step is a failure.
- **Retries**: `max_agent_retries` (default 1) per step.
- **Cancellation**: pass a `threading.Event` as `cancel_event`; pending steps
  are skipped and running tasks are cancelled.
- **Shared budget**: `time_budget_ms` / `AGENT_TIME_BUDGET_MS` (0 = unlimited)
  stops new work once the wall-clock budget is spent.
- **Dependencies**: steps carry `depends_on` step ids; a step starts only after
  its dependencies complete, and is skipped if a dependency failed. Repeated
  agents and planner steps automatically wait for prior steps.

Dependency graph example:

```
             Supervisor
                  |
          ┌───────┼───────┐
          |       |       |
       Research  Data  Knowledge     <- run in parallel
          |       |       |
          └───────┼───────┘
                  |
             Aggregator              <- depends on all three
```

Threads cannot be force-killed by Python: on timeout or cancellation the
supervisor stops waiting for the agent and records the failure, but the worker
thread finishes its current call in the background.

## Result aggregation & verification

`agent_aggregation.py` (`ResultAggregator`) checks agent output before it is
trusted:

1. required-step completion (`verification.completeness`)
2. output schema validation (`schema_issues`)
3. citation markers vs. returned sources, URL validity, duplicates
   (`citation_issues`)
4. potentially conflicting findings across agents (`conflicts`, a labelled
   negation-contrast heuristic)
5. duplicate information removal (`duplicates_removed`)
6. a bounded correction round: an incomplete agent is asked once to fix its
   result (`agent_correction` / `agent_corrected`)
7. the final response, with conflicts listed when detected

Aggregation metadata is returned under `aggregation` in the supervisor result.

## Multi-agent evaluation

`multi_agent/evaluation.py` (`MultiAgentEvaluation`) runs deterministic
scenarios against the real planning/supervisor stack with fake agents and
reports pass rate, score, timings and tool usage through the shared
`EvalReport` type.

| Scenario | Expected result |
|---|---|
| General question | Supervisor answers without unnecessary delegation |
| Research request | Research Agent is selected |
| Coding request | Coding Agent is selected |
| CSV analysis | Data Agent is selected |
| PDF question | Document Agent is selected |
| Complex request | Multiple agents collaborate |
| Agent failure | Supervisor handles the failure |
| Parallel tasks | Independent tasks execute concurrently |
| Unauthorized action | Permission system blocks execution |
| Cancellation | Remaining tasks stop safely |

```python
report = MultiAgentEvaluation(user=user, conversation_id=conversation.id).run()
report.metrics  # {"total": 10, "passed": 10, "pass_rate": 1.0, ...}
```

## Platform persistence and API

Multi-agent runs are persisted in MySQL (migration-managed):

| Table | Model | Purpose |
|---|---|---|
| `agents` | `AgentDefinition` | Agent definitions/configuration overrides |
| `agent_runs` | `AgentRun` | One overall multi-agent execution (status, counts, result) |
| `agent_run_tasks` | `AgentRunTask` | Tasks assigned to agents inside a run |
| `agent_task_messages` | `AgentMessageRecord` | Agent-to-agent messages (now linked to runs) |
| `agent_results` | `AgentResultRecord` | Stored agent output |
| `agent_executions` | `AgentExecutionRecord` | Per-attempt execution history/audit |

`AgentRunTask` lives in `agent_run.py` because `agent_task.py` already holds
the Agent Core task used by checkpoint recovery. Every row carries `user_id`,
child rows cascade with the run, and history is pruned by
`AgentRunStore.prune()` using `AGENT_RUN_RETENTION_DAYS` (default 30).

`agent_routes.py` exposes (JWT required, user-scoped, rate-limited):

| Method | Endpoint |
|---|---|
| POST | `/api/agents/chat` |
| GET | `/api/agents` |
| GET | `/api/agents/runs` |
| GET | `/api/agents/runs/<id>` |
| GET | `/api/agents/runs/<id>/tasks` |
| POST | `/api/agents/runs/<id>/cancel` |
| POST | `/api/agents/runs/cancel` (by client task id, for in-flight runs) |
| POST | `/api/agents/runs/<id>/resume` |
| POST | `/api/agents/tasks/<id>/retry` |
| GET | `/api/agents/runs/<id>/events` (SSE replay) |
| GET | `/api/agents/reports/<id>` (PDF download) |

The React workspace lives in `frontend/src/components/agents/` with
`pages/AgentsPage.jsx` (`/agents`) and `pages/AgentHistoryPage.jsx`
(`/agents/history`). It shows selected agents, the live task timeline, stored
communication events, the combined result and approval prompts.

## End-to-end workflow and PDF generation

`POST /api/agents/workflow` runs a supervisor turn and returns a downloadable
PDF report:

- `knowledge_base_id` (optional) is validated for ownership before the run;
  an unattached knowledge base is reported as skipped, never invented,
- attached Excel/CSV/JSON files are analyzed by the Data Agent,
- findings are verified by the Result Aggregator (completeness, citations,
  conflicts),
- `DocumentGenerationService` builds the report document,
  `ReportTemplateService` styles it and `PdfGenerationService` writes the PDF
  under `REPORT_FOLDER/<user_id>/`,
- the PDF is stored as a `GeneratedReport` (`report_type="multi_agent"`) and
  served by `GET /api/agents/reports/<id>` with ownership checks.

The existing analytics `pdf_report_service` is untouched.

Known limitation: the knowledge step fails cleanly when the attached
knowledge base has no indexed content, and the run is then marked `partial`.

## Browser-level tests

`frontend/tests/e2e/` (Playwright, `npm run e2e` from `frontend/`) drives the
running Vite app against the Flask API:

| Spec | Covers |
|---|---|
| `agent-workflow.spec.js` | Excel-to-PDF workflow + PDF download verification, empty knowledge base → partial run |
| `agent-cancellation.spec.js` | In-flight cancel (confirm dialog) and persisted cancelled status |
| `agent-resume.spec.js` | Resume from history; completed tasks are not re-executed |
| `pdf-failure.spec.js` | PDF failure keeps findings, shows the error, retry succeeds |
| `agent-authorization.spec.js` | Cross-user run/report isolation |

Cancellation uses a client-generated task id so the UI can cancel a run whose
response has not returned yet; resume re-executes only unfinished tasks behind
an atomic status claim and an optional idempotency key. Test users and files
are removed by a global teardown.

## Reliability hardening (Phase 9.5)

- **PDF content verification**: reports use stable sections (Request,
  Executive Summary, per-agent titled sections, Knowledge Base, Verification &
  Conflicts, Sources & Citations, Conclusion). `pypdf` extracts the text in
  both the pytest suite and the Playwright download test, so the report is
  checked for content, not just a `%PDF` signature.
- **Persistent execution context**: each `agent_run_tasks` row stores
  `execution_context` (task description, assigned agent, agent snapshot,
  input payload, knowledge base id, uploaded file ids, tool permissions for
  audit, dependency results, execution status, retry count).
- **Reliable resume**: resume restores that context but revalidates current
  ownership of the knowledge base and files; stale grants are never restored.
  Each retry is claimed with an idempotency key before execution, so a crash
  cannot silently repeat an external action.
- **Cancellation**: a cancel request is recorded (`cancel_requested_at`); the
  run is not reported cancelled until the worker has finished the active step.
  Pending tasks are skipped, running agents are awaited (never abandoned
  mid-operation), and the `cancel_event` is propagated to agents, which check
  it before tool invocations.
- **Interrupted worker recovery**: runs left `running` past
  `AGENT_RUN_STALE_SECONDS` are marked `interrupted` when the user lists runs,
  making them resumable.
- **External-action idempotency**: `agent_actions` records each consequential
  action with the key `f"{run_id}:{task_id}:{action_name}"` and the states
  `pending` / `executing` / `succeeded` / `failed` / `unknown`. A retry of a
  succeeded action replays its stored result; an action found `executing`
  after a crash becomes `unknown` and is never retried blindly.
  `POST /api/agents/actions/<id>/reconcile` lets the owner resolve it after
  checking the external system. Reconciliation requires explicit confirmation
  (`confirm: true`), is an atomic compare-and-set (concurrent reconciliations
  cannot both win), and appends an audit entry (who, when, decision, note) to
  `reconciliation_log`. Reconciling to `failed` records that the action did
  not execute and authorizes a later retry; the original action and its
  idempotency key are always preserved.
- **Current permissions on resume**: the agent must still exist and be
  enabled; recorded tool permissions are kept for audit only and the current
  registry/approval gates always apply. Knowledge bases and files are
  re-checked for ownership at resume time.

## Flow

1. **AgentSupervisor.run(context)** asks the **planning** agent for an ordered
   list of specialists (`plan_agents` uses word-boundary keyword rules).
2. Each step goes through **AgentCoordinator.delegate**, which uses
   **AgentDispatcher.select** (explicit name or best `can_handle` score).
3. The dispatcher records a `request` on the **AgentCommunicationBus**, runs
   the agent through **BaseAgent.run** (exceptions become a safe failed
   result), records the `response`, and attaches **AgentValidator** issues.
4. The supervisor aggregates usable results: answers, deduplicated sources
   and tools. If nothing specialized matches, it answers through the existing
   `UnifiedAIRouter` instead of failing.

`AgentContext` carries the request, recent history, document context, the
requested model and a shared `shared_state` blackboard that child contexts
reuse.

## Reuse of existing services

| Agent | Existing service |
|---|---|
| Research | `ResearchService` (Gemini search + fallbacks), then the existing `IntelligenceRouter` research chain |
| Coding | `UnifiedAIRouter` (model routing) |
| Data | `DataAnalysisService` (CSV/JSON/XLSX, stats, cleaning, charts, reports) and `ToolExecutionService` (`calculator`), then `UnifiedAIRouter` |
| Document | document RAG (`build_conversation_document_context`), `compare_documents`, `extract_entities_and_relationships`, then the model router |
| Browser | `WebFallbackService` |
| Planning | deterministic rules over the agent registry |
| Knowledge | `search_knowledge_base_advanced`, `search_entities` / `get_entity_connections`, document RAG and entity extraction |
| Memory | `get_user_memories_prompt` + conversation history |

Supervision builds on the existing Agent Core: tool-heavy work still runs
through `ToolExecutionService` and the autonomous execution engine, and task
state can be persisted by `TaskPersistence`.

## Security and limits

- Agents never execute tools directly; the tool registry stays the authority
  and confirmation-gated tools still require human approval.
- `AgentValidator` rejects results that leak credential-shaped strings, carry
  invalid source URLs or exceed size limits; the supervisor excludes invalid
  results from the final answer.
- Plans are capped (`max_agents`, default 4), messages are bounded, and the
  message bus keeps a bounded history.
- Errors are sanitized: callers see "The X agent could not complete the
  request." rather than provider internals.

## Example

```python
from app.agents.multi_agent import AgentContext, AgentSupervisor

supervisor = AgentSupervisor()
result = supervisor.run(
    AgentContext(
        user_id=user.id,
        conversation_id=conversation.id,
        message="calculate 12 * 12",
        requested_model="gemini",
    )
)
# result.agent == "supervisor"
# result.answer == "12 * 12 = 144"
# result.tools_used == ["calculator"]
```

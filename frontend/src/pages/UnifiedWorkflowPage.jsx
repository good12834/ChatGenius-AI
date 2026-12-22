import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  Ban,
  Bot,
  CheckCircle2,
  Clock,
  FileText,
  GitBranch,
  History,
  Loader2,
  Paperclip,
  Play,
  ShieldAlert,
  X,
} from "lucide-react";

import AgentApprovalModal from "../components/agents/AgentApprovalModal";
import AgentResultCard from "../components/agents/AgentResultCard";
import AgentStatusBadge from "../components/agents/AgentStatusBadge";
import AgentTaskTimeline from "../components/agents/AgentTaskTimeline";
import ConfirmDialog from "../components/common/ConfirmDialog";
import {
  cancelRunByTask,
  chatWithAgents,
} from "../services/agentService";
import { listPendingApprovals } from "../services/approvalService";
import { createConversation } from "../services/conversationApi";
import { uploadFile } from "../services/uploadApi";
import {
  getWorkflowStatus,
  previewWorkflow,
} from "../services/unifiedWorkflowService";

const EVENT_LABELS = {
  multi_agent_plan: "Plan created",
  multi_agent_replan: "Plan revised",
  agent_started: "Agent started",
  agent_completed: "Agent completed",
  agent_failed: "Agent failed",
  agent_retry: "Retry",
  agent_delegated: "Delegated",
  agent_delegation_rejected: "Delegation rejected",
  agent_conflict_detected: "Conflict detected",
  agent_conflict_flagged: "Conflict flagged for review",
  agent_evidence_requested: "Evidence requested",
  artifact_published: "Artifact published",
  artifact_handoff: "Artifact handoff",
  workflow_approval_required: "Approval required",
  workflow_progress: "Progress updated",
  supervisor_completed: "Workflow completed",
  supervisor_verification: "Verification complete",
};

function newTaskId() {
  return typeof crypto !== "undefined" && crypto.randomUUID
    ? crypto.randomUUID()
    : `task_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

function describeEvent(event) {
  const parts = [];
  const label = EVENT_LABELS[event.event] || event.event;
  if (event.agent) parts.push(event.agent);
  if (event.source_agent && event.target_agent) {
    parts.push(`${event.source_agent} → ${event.target_agent}`);
  }
  if (event.artifact_id) parts.push(event.artifact_id);
  if (event.error) parts.push(String(event.error).slice(0, 160));
  if (event.progress !== undefined && event.event === "workflow_progress") {
    parts.push(`${event.progress}%`);
  }
  return parts.length ? `${label}: ${parts.join(" · ")}` : label;
}

export default function UnifiedWorkflowPage() {
  const [message, setMessage] = useState("");
  const [preview, setPreview] = useState(null);
  const [previewing, setPreviewing] = useState(false);
  const [reviewed, setReviewed] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [response, setResponse] = useState(null);
  const [monitor, setMonitor] = useState(null);
  const [activeTaskId, setActiveTaskId] = useState(null);
  const [cancelRequested, setCancelRequested] = useState(false);
  const [confirmCancelOpen, setConfirmCancelOpen] = useState(false);
  const [pendingApproval, setPendingApproval] = useState(null);
  const [conversationId, setConversationId] = useState(null);
  const [file, setFile] = useState(null);
  const [fileId, setFileId] = useState(null);
  const [uploading, setUploading] = useState(false);

  const plan = preview?.plan;
  const steps = useMemo(() => plan?.steps || [], [plan]);
  const stepAgents = useMemo(() => {
    const map = {};
    for (const step of steps) {
      if (step.step_id) map[step.step_id] = step.agent;
    }
    return map;
  }, [steps]);

  const approvalRequired = Boolean(
    plan?.approval_required || plan?.requires_approval
  );
  const canRun = Boolean(
    preview && message.trim() && !running && (!approvalRequired || reviewed)
  );

  const refreshMonitor = useCallback(async (taskId) => {
    try {
      const data = await getWorkflowStatus(taskId);
      if (data?.workflow) setMonitor(data.workflow);
    } catch {
      // Live session may not be registered yet; keep polling silently.
    }
  }, []);

  // Surface approvals while the synchronous workflow request is in flight.
  useEffect(() => {
    if (!running) return undefined;

    let active = true;
    const poll = () => {
      listPendingApprovals()
        .then((data) => {
          if (active) setPendingApproval((data.approvals || [])[0] || null);
        })
        .catch(() => {});
    };

    poll();
    const timer = setInterval(poll, 2000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [running]);

  const requestPreview = async () => {
    const prompt = message.trim();
    if (!prompt || previewing) return;
    setPreviewing(true);
    setError("");
    setResponse(null);
    setMonitor(null);
    setReviewed(false);
    try {
      const data = await previewWorkflow(prompt);
      setPreview(data);
    } catch (err) {
      setPreview(null);
      setError(
        err.response?.data?.message ||
          err.message ||
          "Could not generate a workflow plan."
      );
    } finally {
      setPreviewing(false);
    }
  };

  const requestCancel = async () => {
    setConfirmCancelOpen(false);
    if (!activeTaskId) return;
    try {
      try {
        await cancelRunByTask(activeTaskId);
      } catch (err) {
        if (err.response?.status !== 404) throw err;
        await new Promise((resolve) => setTimeout(resolve, 600));
        await cancelRunByTask(activeTaskId);
      }
      setCancelRequested(true);
    } catch (err) {
      setError(
        err.response?.data?.message || "The run could not be cancelled."
      );
    }
  };

  const runWorkflow = async () => {
    const prompt = message.trim();
    if (!canRun) return;

    setRunning(true);
    setError("");
    setResponse(null);
    setPendingApproval(null);
    setCancelRequested(false);
    setMonitor({
      status: "starting",
      active_agents: [],
      events: [],
      steps: [],
      conflicts: [],
      verification_requests: [],
      decisions: [],
      artifacts: [],
    });

    const clientTaskId = newTaskId();
    setActiveTaskId(clientTaskId);

    let pollTimer = null;
    try {
      let id = conversationId;
      if (!id) {
        const conversation = await createConversation(prompt.slice(0, 50));
        id = conversation.id;
        setConversationId(id);
      }

      let attachedFileId = fileId;
      if (file && !attachedFileId) {
        setUploading(true);
        try {
          const uploaded = await uploadFile(file, id);
          attachedFileId = uploaded.id;
          setFileId(uploaded.id);
        } finally {
          setUploading(false);
        }
      }

      pollTimer = setInterval(() => {
        refreshMonitor(clientTaskId);
      }, 700);
      refreshMonitor(clientTaskId);

      const data = await chatWithAgents({
        conversationId: id,
        message: prompt,
        fileIds: attachedFileId ? [attachedFileId] : [],
        taskId: clientTaskId,
        model: "auto",
      });

      setResponse(data);
      await refreshMonitor(clientTaskId);
    } catch (err) {
      const failure = err.response?.data;
      setError(
        failure?.message || err.message || "The unified workflow failed."
      );
    } finally {
      if (pollTimer) clearInterval(pollTimer);
      setRunning(false);
      setActiveTaskId(null);
    }
  };

  const liveSteps = monitor?.steps?.length
    ? monitor.steps
    : monitor?.plan || [];
  const liveEvents = (monitor?.events || []).slice(-40).reverse();
  const liveArtifacts = monitor?.artifacts?.length
    ? monitor.artifacts
    : response?.artifacts || [];

  return (
    <main className="min-h-screen bg-gray-950 px-4 py-8 text-white">
      <div className="mx-auto max-w-5xl space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="flex items-center gap-2 text-2xl font-bold">
              <Activity size={22} className="text-violet-400" />
              Unified Workflow
            </h1>
            <p className="mt-1 text-sm text-gray-400">
              Plan a multi-domain request, review the agents and approvals,
              then execute and monitor it end to end.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Link
              to="/agents"
              className="flex items-center gap-1.5 rounded-xl border border-gray-700 px-3 py-2 text-sm text-gray-300 hover:bg-gray-900"
            >
              <Bot size={15} />
              Multi-Agent Workspace
            </Link>
            <Link
              to="/agents/history"
              className="flex items-center gap-1.5 rounded-xl border border-gray-700 px-3 py-2 text-sm text-gray-300 hover:bg-gray-900"
            >
              <History size={15} />
              Run history
            </Link>
          </div>
        </header>

        <section className="space-y-3 rounded-2xl border border-gray-800 bg-gray-900/60 p-4">
          <label
            htmlFor="unified-workflow-request"
            className="text-sm font-semibold text-white"
          >
            Request
          </label>
          <textarea
            id="unified-workflow-request"
            value={message}
            onChange={(event) => {
              setMessage(event.target.value);
              if (preview) setPreview(null);
            }}
            rows={3}
            maxLength={50000}
            disabled={running}
            placeholder="Analyze the uploaded sales Excel file, research the market and prepare a report…"
            className="w-full resize-none rounded-xl border border-gray-700 bg-gray-900 p-3 text-sm text-white outline-none focus:border-violet-500 disabled:opacity-50"
          />

          <div className="flex flex-wrap items-center gap-3 text-xs text-gray-400">
            <label className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-gray-700 px-2.5 py-1.5 hover:bg-gray-900">
              <Paperclip size={12} />
              {file ? file.name : "Attach data file"}
              <input
                type="file"
                className="hidden"
                accept=".csv,.json,.xlsx,.pdf,.txt,.docx"
                disabled={running || uploading}
                onChange={(event) => {
                  setFile(event.target.files?.[0] || null);
                  setFileId(null);
                  if (preview) setPreview(null);
                }}
              />
            </label>
            {file && (
              <button
                type="button"
                onClick={() => {
                  setFile(null);
                  setFileId(null);
                }}
                disabled={running}
                className="flex items-center gap-1 text-gray-500 hover:text-white disabled:opacity-40"
              >
                <X size={12} />
                Remove
              </button>
            )}
            {uploading && (
              <span className="flex items-center gap-1">
                <Loader2 size={11} className="animate-spin" />
                Uploading…
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={requestPreview}
              disabled={previewing || running || !message.trim()}
              className="flex items-center gap-1.5 rounded-xl border border-violet-500/50 bg-violet-500/10 px-4 py-2 text-sm font-medium text-violet-200 hover:bg-violet-500/20 disabled:opacity-40"
            >
              {previewing ? (
                <Loader2 size={14} className="animate-spin" />
              ) : (
                <GitBranch size={14} />
              )}
              Preview plan
            </button>
            {preview && (
              <button
                type="button"
                onClick={runWorkflow}
                disabled={!canRun}
                className="flex items-center gap-1.5 rounded-xl bg-violet-600 px-4 py-2 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-40"
              >
                {running ? (
                  <Loader2 size={14} className="animate-spin" />
                ) : (
                  <Play size={14} />
                )}
                {running ? "Workflow running…" : "Confirm & run workflow"}
              </button>
            )}
            {running && (
              <>
                <span className="flex items-center gap-1.5 text-sm text-violet-300">
                  <Bot size={15} className="animate-bounce" />
                  Agents are working…
                </span>
                {cancelRequested ? (
                  <span className="text-xs text-amber-300">
                    Cancel requested…
                  </span>
                ) : (
                  <button
                    type="button"
                    onClick={() => setConfirmCancelOpen(true)}
                    className="flex items-center gap-1 rounded-lg border border-red-500/40 px-2.5 py-1 text-xs text-red-300 hover:bg-red-500/10"
                  >
                    <Ban size={12} />
                    Cancel run
                  </button>
                )}
              </>
            )}
          </div>
        </section>

        {error && (
          <p
            role="alert"
            className="rounded-xl border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-300"
          >
            {error}
          </p>
        )}

        {plan && (
          <section className="space-y-4 rounded-2xl border border-gray-800 bg-gray-900/60 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-1.5 text-lg font-semibold">
                <GitBranch size={17} className="text-violet-400" />
                Workflow plan preview
              </h2>
              <span className="text-xs text-gray-400">
                Task kind: {preview.classification?.task_kind || plan.task_kind}
                {" · "}
                Domains:{" "}
                {(preview.classification?.domains || plan.domains || []).join(
                  ", "
                ) || "general"}
              </span>
            </div>

            {steps.length === 0 ? (
              <p className="text-sm text-gray-400">
                No specialist steps were selected; the general assistant will
                answer the request.
              </p>
            ) : (
              <ol className="space-y-2">
                {steps.map((step) => (
                  <li
                    key={step.step_id || step.order}
                    className="rounded-xl border border-gray-700 bg-gray-900 p-3"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="flex h-6 w-6 items-center justify-center rounded-full bg-violet-500/20 text-xs font-semibold text-violet-300">
                        {step.order}
                      </span>
                      <span className="text-sm font-semibold text-white">
                        {step.agent}
                      </span>
                      <span className="text-xs text-gray-500">
                        {step.step_id}
                      </span>
                      {step.requires_approval && (
                        <span className="flex items-center gap-1 rounded-full border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[11px] text-amber-300">
                          <ShieldAlert size={11} />
                          Approval required
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-xs text-gray-400">
                      {step.task}
                    </p>
                    {(step.depends_on || []).length > 0 && (
                      <p className="mt-1 text-[11px] text-gray-500">
                        Depends on:{" "}
                        {step.depends_on
                          .map((dep) => stepAgents[dep] || dep)
                          .join(", ")}
                      </p>
                    )}
                  </li>
                ))}
              </ol>
            )}

            {approvalRequired && (
              <div className="space-y-2 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3">
                <p className="flex items-center gap-1.5 text-sm font-medium text-amber-300">
                  <ShieldAlert size={14} />
                  Approval requirements
                </p>
                <p className="text-xs text-amber-100/80">
                  Steps marked below require human approval before
                  consequential actions run. Nothing is auto-approved.
                </p>
                <ul className="list-disc space-y-1 pl-5 text-xs text-amber-100/90">
                  {(plan.approval_steps || []).map((step) => (
                    <li key={step.step_id}>
                      {step.agent} ({step.step_id}): {step.task}
                    </li>
                  ))}
                </ul>
                <label className="flex items-center gap-2 text-xs text-amber-100">
                  <input
                    type="checkbox"
                    checked={reviewed}
                    onChange={(event) => setReviewed(event.target.checked)}
                    disabled={running}
                    className="accent-amber-500"
                  />
                  I reviewed the plan and approval requirements
                </label>
              </div>
            )}
          </section>
        )}

        {(monitor || response) && (
          <section className="space-y-4 rounded-2xl border border-gray-800 bg-gray-900/60 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-1.5 text-lg font-semibold">
                <Activity size={17} className="text-emerald-400" />
                Live workflow monitoring
              </h2>
              <span className="flex items-center gap-2 text-xs text-gray-400">
                <AgentStatusBadge
                  status={
                    response?.cancelled
                      ? "cancelled"
                      : monitor?.status || response?.completeness
                  }
                />
                {activeTaskId && (
                  <span className="truncate">Task {activeTaskId}</span>
                )}
              </span>
            </div>

            <div className="grid gap-3 md:grid-cols-2">
              <div className="rounded-xl border border-gray-700 bg-gray-900 p-3">
                <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-gray-400">
                  <Bot size={12} />
                  Active agents
                </h3>
                {(monitor?.active_agents || []).length ? (
                  <ul className="space-y-1 text-xs text-violet-200">
                    {monitor.active_agents.map((item, index) => (
                      <li
                        key={`${item.agent}-${item.step_id}-${index}`}
                        className="flex items-center gap-1.5"
                      >
                        <Loader2 size={11} className="animate-spin" />
                        {item.agent}
                        {item.step_id ? ` · ${item.step_id}` : ""}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-gray-500">
                    {running ? "No agent is active right now." : "No active agents."}
                  </p>
                )}
              </div>

              <div className="rounded-xl border border-gray-700 bg-gray-900 p-3">
                <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-gray-400">
                  <Clock size={12} />
                  Execution timeline
                </h3>
                {liveEvents.length ? (
                  <ul className="max-h-48 space-y-1 overflow-y-auto text-xs text-gray-300">
                    {liveEvents.map((event, index) => (
                      <li
                        key={`${event.event}-${event.elapsed_ms}-${index}`}
                      >
                        {describeEvent(event)}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-gray-500">
                    Waiting for workflow events…
                  </p>
                )}
              </div>
            </div>

            {liveSteps.length > 0 && (
              <div className="rounded-xl border border-gray-700 bg-gray-900 p-3">
                <h3 className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-400">
                  Workflow steps
                </h3>
                <AgentTaskTimeline steps={liveSteps} />
              </div>
            )}

            <div className="grid gap-3 md:grid-cols-3">
              <div className="rounded-xl border border-amber-500/20 bg-gray-900 p-3">
                <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-amber-300">
                  <AlertTriangle size={12} />
                  Conflicts & verification requests
                </h3>
                {[
                  ...(monitor?.conflicts || []),
                  ...(monitor?.verification_requests || []),
                ].length ? (
                  <ul className="space-y-1 text-xs text-amber-100/90">
                    {[
                      ...(monitor?.conflicts || []),
                      ...(monitor?.verification_requests || []),
                    ].map((item, index) => (
                      <li key={index}>
                        {item.agents?.join(" vs ") || item.agent || "Conflict"}
                        {item.reason ? `: ${item.reason}` : ""}
                        {item.left ? ` — "${item.left}" / "${item.right}"` : ""}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-gray-500">
                    No conflicts or verification requests.
                  </p>
                )}
              </div>

              <div className="rounded-xl border border-gray-700 bg-gray-900 p-3">
                <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-gray-400">
                  <ShieldAlert size={12} />
                  Failures & recovery decisions
                </h3>
                {(monitor?.decisions || []).length ? (
                  <ul className="max-h-40 space-y-1 overflow-y-auto text-xs text-gray-300">
                    {monitor.decisions.map((decision, index) => (
                      <li key={index}>
                        {decision.action}
                        {decision.agent ? ` · ${decision.agent}` : ""}
                        {decision.reason ? ` — ${decision.reason}` : ""}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-gray-500">
                    No recovery decisions yet.
                  </p>
                )}
              </div>

              <div className="rounded-xl border border-gray-700 bg-gray-900 p-3">
                <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-gray-400">
                  <FileText size={12} />
                  Artifacts
                </h3>
                {liveArtifacts.length ? (
                  <ul className="space-y-1 text-xs text-gray-300">
                    {liveArtifacts.map((artifact, index) => (
                      <li key={artifact.artifact_id || index}>
                        {artifact.kind} from {artifact.source_agent}
                        {artifact.source_step_id
                          ? ` (${artifact.source_step_id})`
                          : ""}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-gray-500">No artifacts yet.</p>
                )}
              </div>
            </div>
          </section>
        )}

        {response && (
          <section className="space-y-4">
            <div className="flex flex-wrap items-center gap-2 text-xs text-gray-400">
              <CheckCircle2 size={14} className="text-emerald-400" />
              <AgentStatusBadge
                status={response.cancelled ? "cancelled" : response.completeness}
              />
              <span>Run #{response.run_id}</span>
              <span>· {response.agents?.join(", ") || "no agents"}</span>
            </div>

            <AgentResultCard
              result={response}
              completeness={response.completeness}
            />

            {(response.artifact_handoffs || []).length > 0 && (
              <div className="rounded-2xl border border-gray-700 bg-gray-900 p-4">
                <h3 className="mb-2 text-sm font-semibold text-white">
                  Artifact handoffs
                </h3>
                <ul className="space-y-1 text-xs text-gray-300">
                  {response.artifact_handoffs.map((handoff, index) => (
                    <li key={index}>
                      {handoff.source_agent} → {handoff.target_agent}:{" "}
                      {handoff.kind} ({handoff.artifact_id})
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="rounded-2xl border border-gray-700 bg-gray-900 p-4">
              <h3 className="mb-3 text-sm font-semibold text-white">
                Task timeline
              </h3>
              <AgentTaskTimeline steps={response.steps || []} />
            </div>
          </section>
        )}

        {pendingApproval && (
          <AgentApprovalModal
            approval={pendingApproval}
            onClose={() => setPendingApproval(null)}
            onResolved={() => setPendingApproval(null)}
          />
        )}

        <ConfirmDialog
          open={confirmCancelOpen}
          title="Cancel this workflow?"
          message="Pending tasks stop and running agents are cancelled. Partial results and artifacts are kept."
          confirmLabel="Yes, cancel"
          danger
          onConfirm={requestCancel}
          onCancel={() => setConfirmCancelOpen(false)}
        />
      </div>
    </main>
  );
}

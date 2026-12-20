import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Ban, History, Loader2, RotateCcw } from "lucide-react";

import AgentCommunicationLog from "../components/agents/AgentCommunicationLog";
import AgentStatusBadge from "../components/agents/AgentStatusBadge";
import AgentTaskTimeline from "../components/agents/AgentTaskTimeline";
import {
  cancelRun,
  getRun,
  listRuns,
  resumeRun,
  retryTask,
} from "../services/agentService";

const PAGE_SIZE = 20;

function toTimelineStep(task) {
  return {
    step_id: task.step_id,
    agent: task.agent_name,
    task: task.task,
    status: task.status,
    attempts: task.attempts,
    duration_ms: task.duration_ms,
    depends_on: task.depends_on,
    error: task.error,
  };
}

export default function AgentHistoryPage() {
  const [runs, setRuns] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [loadingRuns, setLoadingRuns] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [actionId, setActionId] = useState(null);
  const [error, setError] = useState("");

  const loadRuns = () =>
    listRuns({ limit: PAGE_SIZE })
      .then((data) => setRuns(data.runs || []))
      .catch((err) =>
        setError(
          err.response?.data?.message || "Could not load run history."
        )
      )
      .finally(() => setLoadingRuns(false));

  useEffect(() => {
    let active = true;
    listRuns({ limit: PAGE_SIZE })
      .then((data) => {
        if (active) setRuns(data.runs || []);
      })
      .catch((err) => {
        if (active) {
          setError(
            err.response?.data?.message || "Could not load run history."
          );
        }
      })
      .finally(() => {
        if (active) setLoadingRuns(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const openRun = (runId) => {
    setSelectedId(runId);
    setDetail(null);
    setLoadingDetail(true);
    setError("");
    getRun(runId, { includeDetails: true })
      .then((data) => setDetail(data.run))
      .catch((err) =>
        setError(
          err.response?.data?.message || "Could not load the run."
        )
      )
      .finally(() => setLoadingDetail(false));
  };

  const handleCancel = async (runId) => {
    setActionId(`cancel-${runId}`);
    setError("");
    try {
      await cancelRun(runId);
      await loadRuns();
      if (selectedId === runId) openRun(runId);
    } catch (err) {
      setError(
        err.response?.data?.message || "Could not cancel the run."
      );
    } finally {
      setActionId(null);
    }
  };

  const handleResume = async (runId) => {
    setActionId(`resume-${runId}`);
    setError("");
    try {
      const key =
        typeof crypto !== "undefined" && crypto.randomUUID
          ? crypto.randomUUID()
          : `resume-${Date.now()}`;
      await resumeRun(runId, key);
      await loadRuns();
      openRun(runId);
    } catch (err) {
      setError(
        err.response?.data?.message || "Could not resume the run."
      );
    } finally {
      setActionId(null);
    }
  };

  const handleRetry = async (taskId) => {
    setActionId(`retry-${taskId}`);
    setError("");
    try {
      await retryTask(taskId);
      await loadRuns();
      if (selectedId) openRun(selectedId);
    } catch (err) {
      setError(
        err.response?.data?.message || "Could not retry the task."
      );
    } finally {
      setActionId(null);
    }
  };

  return (
    <main className="min-h-screen bg-gray-950 px-4 py-8 text-white">
      <div className="mx-auto max-w-5xl space-y-5">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="flex items-center gap-2 text-2xl font-bold">
              <History size={22} className="text-violet-400" />
              Agent Run History
            </h1>
            <p className="mt-1 text-sm text-gray-400">
              Every multi-agent execution, its tasks and its stored events.
            </p>
          </div>

          <Link
            to="/agents"
            className="flex items-center gap-1.5 rounded-xl border border-gray-700 px-3 py-2 text-sm text-gray-300 hover:bg-gray-900"
          >
            <ArrowLeft size={15} />
            New run
          </Link>
        </header>

        {error && (
          <p
            role="alert"
            className="rounded-xl border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-300"
          >
            {error}
          </p>
        )}

        <div className="grid gap-5 lg:grid-cols-[280px_1fr]">
          <aside className="space-y-2">
            <h2 className="text-sm font-semibold text-gray-300">Runs</h2>

            {loadingRuns && (
              <p className="flex items-center gap-2 text-sm text-gray-400">
                <Loader2 size={14} className="animate-spin" />
                Loading…
              </p>
            )}

            {!loadingRuns && runs.length === 0 && (
              <p className="text-sm text-gray-500">No runs yet.</p>
            )}

            <ul className="max-h-[70vh] space-y-1.5 overflow-y-auto">
              {runs.map((run) => (
                <li key={run.id}>
                  <button
                    type="button"
                    onClick={() => openRun(run.id)}
                    className={`w-full rounded-xl border p-2.5 text-left transition ${
                      selectedId === run.id
                        ? "border-violet-500 bg-violet-500/10"
                        : "border-gray-800 bg-gray-900 hover:border-gray-600"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-gray-200">
                        Run #{run.id}
                      </span>
                      <AgentStatusBadge status={run.status} />
                    </div>
                    <p className="mt-1 line-clamp-2 text-[11px] text-gray-400">
                      {run.message}
                    </p>
                    <p className="mt-1 text-[10px] text-gray-500">
                      {run.agent_count} agent(s) ·{" "}
                      {run.duration_ms != null
                        ? `${run.duration_ms} ms`
                        : "running"}
                    </p>
                  </button>
                </li>
              ))}
            </ul>
          </aside>

          <section className="min-w-0 space-y-4">
            {!selectedId && (
              <p className="rounded-2xl border border-dashed border-gray-700 p-6 text-center text-sm text-gray-500">
                Select a run to inspect its tasks, results and events.
              </p>
            )}

            {loadingDetail && (
              <p className="flex items-center gap-2 text-sm text-gray-400">
                <Loader2 size={14} className="animate-spin" />
                Loading run…
              </p>
            )}

            {detail && !loadingDetail && (
              <>
                <div className="rounded-2xl border border-gray-700 bg-gray-900 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
                      Run #{detail.id}
                      <AgentStatusBadge status={detail.status} />
                    </h2>

                    {(detail.status === "running" ||
                      detail.status === "pending") && (
                      <button
                        type="button"
                        onClick={() => handleCancel(detail.id)}
                        disabled={actionId === `cancel-${detail.id}`}
                        className="flex items-center gap-1 rounded-lg border border-red-500/40 px-2.5 py-1 text-xs text-red-300 hover:bg-red-500/10 disabled:opacity-40"
                      >
                        <Ban size={12} />
                        Cancel
                      </button>
                    )}

                    {[
                      "cancelled",
                      "failed",
                      "partial",
                      "interrupted",
                    ].includes(detail.status) && (
                      <button
                        type="button"
                        onClick={() => handleResume(detail.id)}
                        disabled={actionId === `resume-${detail.id}`}
                        className="flex items-center gap-1 rounded-lg border border-emerald-500/40 px-2.5 py-1 text-xs text-emerald-300 hover:bg-emerald-500/10 disabled:opacity-40"
                      >
                        {actionId === `resume-${detail.id}` ? (
                          <Loader2 size={12} className="animate-spin" />
                        ) : (
                          <RotateCcw size={12} />
                        )}
                        Resume unfinished tasks
                      </button>
                    )}
                  </div>

                  <p className="mt-2 text-sm text-gray-300">
                    {detail.message}
                  </p>
                  <p className="mt-1 text-xs text-gray-500">
                    {detail.completed_count} completed ·{" "}
                    {detail.failed_count} failed · {detail.skipped_count}{" "}
                    skipped
                  </p>

                  {detail.result?.answer && (
                    <div className="mt-3 rounded-xl bg-gray-950/60 p-3">
                      <p className="mb-1 text-xs font-medium text-gray-400">
                        Combined result
                      </p>
                      <p className="whitespace-pre-wrap text-sm text-gray-200">
                        {detail.result.answer}
                      </p>
                    </div>
                  )}
                </div>

                <div className="rounded-2xl border border-gray-700 bg-gray-900 p-4">
                  <h3 className="mb-3 text-sm font-semibold text-white">
                    Tasks
                  </h3>
                  <AgentTaskTimeline
                    steps={(detail.tasks || []).map(toTimelineStep)}
                  />

                  {(detail.tasks || []).some(
                    (task) => task.status === "failed"
                  ) && (
                    <div className="mt-2 flex flex-wrap gap-2">
                      {detail.tasks
                        .filter((task) => task.status === "failed")
                        .map((task) => (
                          <button
                            key={task.id}
                            type="button"
                            onClick={() => handleRetry(task.id)}
                            disabled={actionId === `retry-${task.id}`}
                            className="flex items-center gap-1 rounded-lg border border-amber-500/40 px-2.5 py-1 text-xs text-amber-300 hover:bg-amber-500/10 disabled:opacity-40"
                          >
                            <RotateCcw size={11} />
                            Retry {task.agent_name}
                          </button>
                        ))}
                    </div>
                  )}
                </div>

                <div className="rounded-2xl border border-gray-700 bg-gray-900 p-4">
                  <AgentCommunicationLog
                    key={detail.id}
                    runId={detail.id}
                  />
                </div>
              </>
            )}
          </section>
        </div>
      </div>
    </main>
  );
}

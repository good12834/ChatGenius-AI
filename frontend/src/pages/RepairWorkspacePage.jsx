import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Ban,
  History,
  Loader2,
  Play,
  RotateCcw,
  Wrench,
} from "lucide-react";

import AgentStatusBadge from "../components/agents/AgentStatusBadge";
import ConfirmDialog from "../components/common/ConfirmDialog";
import {
  cancelRepair,
  getRepair,
  getRepairEvents,
  resumeRepair,
  startRepair,
} from "../services/repairService";

const ACTIVE_STATUSES = ["queued", "running", "cancel_requested"];
const RESUMABLE_STATUSES = ["interrupted", "failed"];

function splitList(value) {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

export default function RepairWorkspacePage() {
  const [errorText, setErrorText] = useState("");
  const [planId, setPlanId] = useState("");
  const [approvedScope, setApprovedScope] = useState("");
  const [testFiles, setTestFiles] = useState("");
  const [maxIterations, setMaxIterations] = useState(3);

  const [sessionId, setSessionId] = useState(null);
  const [session, setSession] = useState(null);
  const [events, setEvents] = useState([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [confirmCancel, setConfirmCancel] = useState(false);

  const active = ACTIVE_STATUSES.includes(session?.status);

  useEffect(() => {
    if (!sessionId || !active) return undefined;

    let mounted = true;
    const load = () => {
      Promise.all([getRepair(sessionId), getRepairEvents(sessionId)])
        .then(([detail, eventData]) => {
          if (!mounted) return;
          setSession(detail.session);
          setEvents(eventData.events || []);
        })
        .catch(() => {});
    };

    load();
    const timer = setInterval(load, 2500);

    return () => {
      mounted = false;
      clearInterval(timer);
    };
  }, [sessionId, active]);

  const start = async (event) => {
    event?.preventDefault();
    if (!errorText.trim() || submitting) return;

    setSubmitting(true);
    setError("");
    setEvents([]);
    try {
      const data = await startRepair({
        errorText: errorText.trim(),
        planId: planId.trim() || undefined,
        approvedScope: splitList(approvedScope),
        testFiles: splitList(testFiles),
        maxIterations,
      });
      setSession(data.session);
      setSessionId(data.session.session_id);
    } catch (err) {
      setError(
        err.response?.data?.message || "The repair could not be started."
      );
    } finally {
      setSubmitting(false);
    }
  };

  const requestCancel = async () => {
    setConfirmCancel(false);
    try {
      await cancelRepair(sessionId);
    } catch (err) {
      setError(
        err.response?.data?.message || "The repair could not be cancelled."
      );
    }
  };

  const resume = async () => {
    setError("");
    try {
      const key =
        typeof crypto !== "undefined" && crypto.randomUUID
          ? crypto.randomUUID()
          : `resume-${Date.now()}`;
      await resumeRepair(sessionId, key);
      setSession((previous) => ({ ...previous, status: "running" }));
    } catch (err) {
      setError(
        err.response?.data?.message || "The repair could not be resumed."
      );
    }
  };

  const result = session?.result || {};
  const proposalId = session?.proposal_id || result.proposal_id;

  return (
    <main className="min-h-screen bg-gray-950 px-4 py-8 text-white">
      <div className="mx-auto max-w-4xl space-y-5">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="flex items-center gap-2 text-2xl font-bold">
              <Wrench size={22} className="text-violet-400" />
              Iterative Repair Workspace
            </h1>
            <p className="mt-1 text-sm text-gray-400">
              Bounded test-driven repair with cancellation and recovery.
            </p>
          </div>

          <Link
            to="/agents/history"
            className="flex items-center gap-1.5 rounded-xl border border-gray-700 px-3 py-2 text-sm text-gray-300 hover:bg-gray-900"
          >
            <History size={15} />
            Run history
          </Link>

          <Link
            to="/repair/history"
            className="flex items-center gap-1.5 rounded-xl border border-gray-700 px-3 py-2 text-sm text-gray-300 hover:bg-gray-900"
          >
            <History size={15} />
            Repair history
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

        <form
          onSubmit={start}
          className="space-y-3 rounded-2xl border border-gray-700 bg-gray-900 p-4"
        >
          <label htmlFor="repair-error" className="text-sm font-semibold">
            Error to repair
          </label>
          <textarea
            id="repair-error"
            value={errorText}
            onChange={(event) => setErrorText(event.target.value)}
            rows={6}
            placeholder="Paste the traceback or error message…"
            className="w-full resize-y rounded-xl border border-gray-700 bg-gray-950 p-3 font-mono text-xs text-gray-200 outline-none focus:border-violet-500"
          />

          <div className="grid gap-3 text-xs text-gray-400 sm:grid-cols-2">
            <label className="space-y-1">
              Debugging plan id (optional)
              <input
                value={planId}
                onChange={(event) => setPlanId(event.target.value)}
                placeholder="e.g. 12"
                className="w-full rounded-lg border border-gray-700 bg-gray-950 px-2 py-1.5 text-xs text-gray-200"
              />
            </label>
            <label className="space-y-1">
              Max iterations
              <input
                type="number"
                min={1}
                max={5}
                value={maxIterations}
                onChange={(event) =>
                  setMaxIterations(Number(event.target.value) || 1)
                }
                className="w-full rounded-lg border border-gray-700 bg-gray-950 px-2 py-1.5 text-xs text-gray-200"
              />
            </label>
            <label className="space-y-1">
              Approved scope (comma separated)
              <input
                value={approvedScope}
                onChange={(event) => setApprovedScope(event.target.value)}
                placeholder="app/calc.py, app/helper.py"
                className="w-full rounded-lg border border-gray-700 bg-gray-950 px-2 py-1.5 text-xs text-gray-200"
              />
            </label>
            <label className="space-y-1">
              Test files (comma separated)
              <input
                value={testFiles}
                onChange={(event) => setTestFiles(event.target.value)}
                placeholder="tests/test_calc.py"
                className="w-full rounded-lg border border-gray-700 bg-gray-950 px-2 py-1.5 text-xs text-gray-200"
              />
            </label>
          </div>

          <button
            type="submit"
            disabled={submitting || !errorText.trim()}
            className="flex items-center gap-1.5 rounded-xl bg-violet-600 px-4 py-2 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-40"
          >
            {submitting ? (
              <Loader2 size={14} className="animate-spin" />
            ) : (
              <Play size={14} />
            )}
            Start repair
          </button>
        </form>

        {session && (
          <section className="space-y-4 rounded-2xl border border-gray-700 bg-gray-900 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-sm font-semibold">
                Repair session #{session.session_id}
                <AgentStatusBadge status={session.status} />
              </h2>
              <span className="text-xs text-gray-500">
                iteration {session.current_iteration} of{" "}
                {session.max_iterations}
              </span>
            </div>

            <div className="flex flex-wrap gap-2">
              {active && (
                <button
                  type="button"
                  onClick={() => setConfirmCancel(true)}
                  className="flex items-center gap-1 rounded-lg border border-red-500/40 px-2.5 py-1 text-xs text-red-300 hover:bg-red-500/10"
                >
                  <Ban size={12} />
                  Cancel
                </button>
              )}

              {RESUMABLE_STATUSES.includes(session.status) && (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={resume}
                    className="flex items-center gap-1 rounded-lg border border-emerald-500/40 px-2.5 py-1 text-xs text-emerald-300 hover:bg-emerald-500/10"
                  >
                    <RotateCcw size={12} />
                    Resume unfinished repair
                  </button>
                  <span className="text-[11px] text-gray-500">
                    {session.status === "interrupted"
                      ? "The session was interrupted (for example by a restart). Only unfinished iterations re-run."
                      : "The session failed. Resume re-runs from the next iteration."}
                  </span>
                </div>
              )}
            </div>

            <div>
              <h3 className="mb-2 text-xs font-semibold text-gray-300">
                Iteration activity
              </h3>
              {events.length === 0 ? (
                <p className="text-xs text-gray-500">
                  {active ? "Waiting for the first iteration…" : "No iterations were recorded."}
                </p>
              ) : (
                <ol className="space-y-1.5">
                  {events.map((event) => (
                    <li
                      key={event.id}
                      className="rounded-lg bg-gray-950/60 px-2.5 py-2 text-xs"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-gray-200">
                          Iteration {event.iteration}
                        </span>
                        <AgentStatusBadge status={event.status} />
                        {event.patch_count > 0 && (
                          <span className="text-[10px] text-gray-500">
                            {event.patch_count} file(s)
                          </span>
                        )}
                        {event.duration_ms != null && (
                          <span className="text-[10px] text-gray-500">
                            {event.duration_ms} ms
                          </span>
                        )}
                      </div>
                      {event.feedback && (
                        <p className="mt-1 text-[11px] text-gray-400">
                          {event.feedback}
                        </p>
                      )}
                      {event.new_failures?.length > 0 && (
                        <p className="mt-1 text-[11px] text-red-300">
                          New failures: {event.new_failures.join(", ")}
                        </p>
                      )}
                    </li>
                  ))}
                </ol>
              )}
            </div>

            {(session.status === "completed" ||
              session.status === "failed" ||
              session.status === "cancelled") && (
              <div className="space-y-2 border-t border-gray-700 pt-3 text-xs text-gray-300">
                <p>
                  Result: <span className="font-medium">{result.status || session.status}</span>
                  {result.reason ? ` — ${result.reason}` : ""}
                </p>
                {session.error_message && (
                  <p className="text-amber-300">{session.error_message}</p>
                )}
                {proposalId && (
                  <p className="flex flex-wrap items-center gap-2">
                    <span>Patch proposal:</span>
                    <Link
                      to={`/agents/patches/${proposalId}`}
                      className="text-violet-300 hover:underline"
                    >
                      {proposalId}
                    </Link>
                    <span className="text-[11px] text-gray-500">
                      Approval is still required before anything is applied.
                    </span>
                  </p>
                )}
              </div>
            )}
          </section>
        )}

        <ConfirmDialog
          open={confirmCancel}
          title="Cancel this repair?"
          message="No new iteration will start. The running test process finishes safely first."
          confirmLabel="Yes, cancel"
          danger
          onConfirm={requestCancel}
          onCancel={() => setConfirmCancel(false)}
        />
      </div>
    </main>
  );
}

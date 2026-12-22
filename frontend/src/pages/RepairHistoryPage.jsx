import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { BarChart3, Clock, History, Loader2, Wrench } from "lucide-react";

import AgentStatusBadge from "../components/agents/AgentStatusBadge";
import {
  getRepair,
  getRepairAnalytics,
  getRepairEvents,
  listRepairs,
} from "../services/repairService";

const STATUSES = [
  "",
  "queued",
  "running",
  "cancel_requested",
  "cancelled",
  "completed",
  "failed",
  "interrupted",
];

function MetricCard({ label, value }) {
  return (
    <div className="rounded-xl border border-gray-700 bg-gray-900 px-3 py-2.5">
      <p className="text-[11px] text-gray-500">{label}</p>
      <p className="mt-0.5 text-lg font-semibold text-gray-100">{value}</p>
    </div>
  );
}

export default function RepairHistoryPage() {
  const [analytics, setAnalytics] = useState(null);
  const [sessions, setSessions] = useState([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [selected, setSelected] = useState(null);
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;

    Promise.all([
      getRepairAnalytics(),
      listRepairs({ status: statusFilter || undefined }),
    ])
      .then(([analyticsData, listData]) => {
        if (!active) return;
        setAnalytics(analyticsData.analytics);
        setSessions(listData.sessions || []);
      })
      .catch(() => {
        if (active) setError("Could not load the repair history.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [statusFilter]);

  const openSession = (sessionId) => {
    setSelected(null);
    setEvents([]);
    setDetailLoading(true);
    setError("");

    Promise.all([getRepair(sessionId), getRepairEvents(sessionId)])
      .then(([detail, eventData]) => {
        setSelected(detail.session);
        setEvents(eventData.events || []);
      })
      .catch(() => setError("Could not load the repair detail."))
      .finally(() => setDetailLoading(false));
  };

  const proposalId =
    selected?.proposal_id || selected?.result?.proposal_id;

  return (
    <main className="min-h-screen bg-gray-950 px-4 py-8 text-white">
      <div className="mx-auto max-w-5xl space-y-5">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="flex items-center gap-2 text-2xl font-bold">
              <History size={22} className="text-violet-400" />
              Repair History
            </h1>
            <p className="mt-1 text-sm text-gray-400">
              Persisted iterative-repair sessions, outcomes and regressions.
            </p>
          </div>

          <Link
            to="/repair"
            className="flex items-center gap-1.5 rounded-xl border border-gray-700 px-3 py-2 text-sm text-gray-300 hover:bg-gray-900"
          >
            <Wrench size={15} />
            New repair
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

        {analytics && (
          <section className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
            <MetricCard label="Sessions" value={analytics.total_sessions} />
            <MetricCard
              label="Success rate"
              value={`${Math.round(analytics.success_rate * 100)}%`}
            />
            <MetricCard
              label="Completed"
              value={analytics.completed}
            />
            <MetricCard
              label="Failed / cancelled"
              value={`${analytics.failed} / ${analytics.cancelled}`}
            />
            <MetricCard
              label="Avg iterations"
              value={analytics.average_iterations}
            />
            <MetricCard
              label="Regressions"
              value={`${Math.round(
                analytics.regression_frequency * 100
              )}%`}
            />
          </section>
        )}

        {analytics && (
          <p className="flex items-center gap-1.5 text-xs text-gray-500">
            <Clock size={12} />
            Average duration: {analytics.average_duration_seconds}s ·
            interrupted: {analytics.interrupted} · active:{" "}
            {analytics.active}
          </p>
        )}

        <div className="grid gap-5 lg:grid-cols-[320px_1fr]">
          <section className="space-y-2">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-gray-300">
                Sessions
              </h2>
              <select
                value={statusFilter}
                onChange={(event) => setStatusFilter(event.target.value)}
                aria-label="Filter by status"
                className="rounded-lg border border-gray-700 bg-gray-900 px-2 py-1 text-xs text-gray-200"
              >
                {STATUSES.map((status) => (
                  <option key={status || "all"} value={status}>
                    {status ? status.replaceAll("_", " ") : "All statuses"}
                  </option>
                ))}
              </select>
            </div>

            {loading && (
              <p className="flex items-center gap-2 text-sm text-gray-400">
                <Loader2 size={14} className="animate-spin" />
                Loading…
              </p>
            )}

            {!loading && sessions.length === 0 && (
              <p className="text-sm text-gray-500">No repair sessions yet.</p>
            )}

            <ul className="max-h-[60vh] space-y-1.5 overflow-y-auto">
              {sessions.map((session) => (
                <li key={session.session_id}>
                  <button
                    type="button"
                    onClick={() => openSession(session.session_id)}
                    className={`w-full rounded-xl border p-2.5 text-left transition ${
                      selected?.id === session.session_id
                        ? "border-violet-500 bg-violet-500/10"
                        : "border-gray-800 bg-gray-900 hover:border-gray-600"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-gray-200">
                        Repair #{session.session_id}
                      </span>
                      <AgentStatusBadge status={session.status} />
                    </div>
                    <p className="mt-1 text-[11px] text-gray-500">
                      iteration {session.current_iteration} of{" "}
                      {session.max_iterations} ·{" "}
                      {session.created_at?.slice(0, 16).replace("T", " ")}
                    </p>
                  </button>
                </li>
              ))}
            </ul>
          </section>

          <section className="min-w-0">
            {!selected && !detailLoading && (
              <p className="rounded-2xl border border-dashed border-gray-700 p-6 text-center text-sm text-gray-500">
                Select a repair session to see its iteration timeline.
              </p>
            )}

            {detailLoading && (
              <p className="flex items-center gap-2 text-sm text-gray-400">
                <Loader2 size={14} className="animate-spin" />
                Loading session…
              </p>
            )}

            {selected && !detailLoading && (
              <div className="space-y-3 rounded-2xl border border-gray-700 bg-gray-900 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="flex items-center gap-2 text-sm font-semibold">
                    Repair #{selected.id}
                    <AgentStatusBadge status={selected.status} />
                  </h3>
                  <span className="text-xs text-gray-500">
                    iteration {selected.current_iteration} of{" "}
                    {selected.max_iterations}
                  </span>
                </div>

                {selected.error_message && (
                  <p className="text-xs text-amber-300">
                    {selected.error_message}
                  </p>
                )}

                {selected.result?.status && (
                  <p className="text-xs text-gray-400">
                    Result: {selected.result.status}
                    {selected.result.reason
                      ? ` — ${selected.result.reason}`
                      : ""}
                  </p>
                )}

                {proposalId && (
                  <p className="flex flex-wrap items-center gap-2 text-xs text-gray-400">
                    Patch proposal:
                    <Link
                      to={`/agents/patches/${proposalId}`}
                      className="text-violet-300 hover:underline"
                    >
                      {proposalId}
                    </Link>
                    <span className="text-[11px] text-gray-500">
                      Approval is required before applying.
                    </span>
                  </p>
                )}

                <div>
                  <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-gray-300">
                    <BarChart3 size={13} />
                    Iteration timeline
                  </h4>
                  {events.length === 0 ? (
                    <p className="text-xs text-gray-500">
                      No iterations were recorded.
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
                            <span className="text-[10px] text-gray-500">
                              {event.patch_count} file(s)
                              {event.duration_ms != null
                                ? ` · ${event.duration_ms} ms`
                                : ""}
                            </span>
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
              </div>
            )}
          </section>
        </div>
      </div>
    </main>
  );
}

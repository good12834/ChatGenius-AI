import { Link } from "react-router-dom";
import {
  Activity,
  Bot,
  CircleAlert,
  FileText,
  RefreshCw,
  Upload,
} from "lucide-react";
import WorkflowStatusBadge from "./WorkflowStatusBadge";
import EmptyState from "./EmptyState";
import {
  getActivityDestination,
  getNavTargetById,
  resolveDestination,
} from "../../data/dashboardNavigation";
import {
  formatDateTime,
  formatRelativeTime,
} from "../../utils/dashboardFormat";

const SOURCE_ICONS = {
  run: Bot,
  upload: Upload,
  report: FileText,
};

const ROW_GRID =
  "xl:grid-cols-[minmax(0,2.2fr)_minmax(0,0.9fr)_auto_minmax(0,0.9fr)_minmax(0,1.4fr)_auto]";

export default function RecentActivity({ state, onRetry }) {
  const status = state?.status || "loading";
  const items = Array.isArray(state?.items) ? state.items : [];
  const failedSources = Array.isArray(state?.failedSources)
    ? state.failedSources
    : [];
  const errorMessage = state?.error;

  const workflowHref =
    resolveDestination(getNavTargetById("workflows")) || "/agents/history";

  return (
    <section
      aria-labelledby="recent-activity-heading"
      className="overflow-hidden rounded-dash-card border border-dash-border bg-dash-card/80 shadow-dash-card"
    >
      <div className="flex flex-col gap-2 border-b border-dash-border px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2
            id="recent-activity-heading"
            className="text-base font-semibold tracking-tight text-dash-text"
          >
            Recent activity
          </h2>
          <p className="mt-0.5 text-sm text-dash-muted">
            Latest agent runs, document uploads, and generated reports.
          </p>
        </div>
        <Link
          to={workflowHref}
          className="shrink-0 text-xs font-medium text-dash-accent transition-colors duration-150 hover:text-dash-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-dash-accent focus-visible:ring-offset-2 focus-visible:ring-offset-dash-card motion-reduce:transition-none"
        >
          View workflow history
        </Link>
      </div>

      {status === "loading" && (
        <div
          aria-busy="true"
          className="space-y-3 p-5 motion-safe:animate-pulse motion-reduce:animate-none"
        >
          {[0, 1, 2, 3].map((index) => (
            <div
              key={index}
              className="flex items-center gap-4 rounded-xl border border-dash-border/60 bg-dash-elevated/40 p-4"
            >
              <div className="h-9 w-9 shrink-0 rounded-xl bg-dash-elevated" />
              <div className="min-w-0 flex-1 space-y-2">
                <div className="h-4 w-2/5 rounded bg-dash-elevated" />
                <div className="h-3 w-1/4 rounded bg-dash-elevated/70" />
              </div>
              <div className="hidden h-5 w-20 rounded-full bg-dash-elevated sm:block" />
            </div>
          ))}
        </div>
      )}

      {status === "error" && (
        <div className="flex flex-col items-start gap-3 p-5">
          <div className="flex items-start gap-3">
            <CircleAlert
              size={18}
              aria-hidden="true"
              className="mt-0.5 shrink-0 text-dash-danger"
            />
            <div>
              <p className="text-sm font-medium text-dash-text">
                Recent activity could not be loaded
              </p>
              <p className="mt-1 text-sm text-dash-muted">
                {errorMessage || "Try again in a moment."}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onRetry}
            aria-label="Retry loading recent activity"
            className="inline-flex items-center gap-1.5 rounded-lg border border-dash-border bg-dash-elevated px-2.5 py-1.5 text-xs font-medium text-dash-text transition-colors duration-150 hover:border-dash-accent/50 hover:bg-dash-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-dash-accent focus-visible:ring-offset-2 focus-visible:ring-offset-dash-card motion-reduce:transition-none"
          >
            <RefreshCw size={13} aria-hidden="true" />
            Retry
          </button>
        </div>
      )}

      {status === "ready" && (
        <>
          {failedSources.length > 0 && (
            <div
              role="status"
              className="mx-5 mt-4 flex items-start gap-2 rounded-xl border border-dash-warning/30 bg-dash-warning/10 px-3 py-2.5 text-xs text-dash-warning"
            >
              <CircleAlert
                size={15}
                aria-hidden="true"
                className="mt-0.5 shrink-0"
              />
              <p>
                Some activity sources could not be loaded:{" "}
                {failedSources.join(", ")}.
              </p>
            </div>
          )}

          {items.length === 0 ? (
            <EmptyState
              icon={Activity}
              title={failedSources.length > 0 ? "No activity available" : "No activity yet"}
              description={
                failedSources.length > 0
                  ? "The available activity sources have no records yet."
                  : "Agent runs, uploaded files, and generated reports will appear here."
              }
            />
          ) : (
            <div className="p-2">
              <div
                className={`hidden gap-4 px-3 py-2 text-[10px] font-semibold uppercase tracking-[0.14em] text-dash-muted xl:grid ${ROW_GRID}`}
              >
                <span>Activity</span>
                <span>Type</span>
                <span>Status</span>
                <span>Timestamp</span>
                <span>Artifact</span>
                <span className="sr-only">Action</span>
              </div>

              <ul className="divide-y divide-dash-border">
                {items.map((item) => {
                  const Icon = SOURCE_ICONS[item.source] || Activity;
                  const destination = getActivityDestination(item);
                  const timestampTitle = formatDateTime(item.timestamp);

                  return (
                    <li
                      key={item.id}
                      className={`flex flex-col gap-3 px-3 py-4 xl:grid xl:items-center xl:gap-4 ${ROW_GRID}`}
                    >
                      <div className="flex min-w-0 items-start gap-3">
                        <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-dash-elevated text-dash-muted">
                          <Icon size={17} aria-hidden="true" />
                        </span>
                        <div className="min-w-0 flex-1">
                          {destination.href ? (
                            <Link
                              to={destination.href}
                              title={item.name}
                              className="block truncate text-sm font-medium text-dash-text transition-colors duration-150 hover:text-dash-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-dash-accent focus-visible:ring-offset-2 focus-visible:ring-offset-dash-card motion-reduce:transition-none"
                            >
                              {item.name}
                            </Link>
                          ) : (
                            <span className="block truncate text-sm font-medium text-dash-text">
                              {item.name}
                            </span>
                          )}

                          <div className="mt-2 flex flex-wrap items-center gap-2 xl:hidden">
                            <span className="inline-flex items-center gap-1 text-xs text-dash-muted">
                              <Icon size={12} aria-hidden="true" />
                              {item.typeLabel}
                            </span>
                            <WorkflowStatusBadge status={item.status} />
                            <time
                              dateTime={item.timestamp || undefined}
                              title={timestampTitle}
                              className="text-xs text-dash-muted"
                            >
                              {formatRelativeTime(item.timestamp)}
                            </time>
                          </div>
                          <p
                            className="mt-1 truncate text-xs text-dash-muted xl:hidden"
                            title={item.artifactLabel}
                          >
                            Artifact: {item.artifactLabel}
                          </p>
                        </div>
                      </div>

                      <div className="hidden min-w-0 items-center gap-2 text-sm text-dash-muted xl:flex">
                        <Icon size={14} aria-hidden="true" className="shrink-0" />
                        <span className="truncate">{item.typeLabel}</span>
                      </div>

                      <div className="hidden xl:block">
                        <WorkflowStatusBadge status={item.status} />
                      </div>

                      <div className="hidden min-w-0 xl:block">
                        <time
                          dateTime={item.timestamp || undefined}
                          title={timestampTitle}
                          className="block truncate text-sm text-dash-muted"
                        >
                          {formatRelativeTime(item.timestamp)}
                        </time>
                      </div>

                      <div
                        className="hidden min-w-0 xl:block"
                        title={item.artifactLabel}
                      >
                        <p className="truncate text-sm text-dash-text">
                          {item.artifactLabel}
                        </p>
                        {item.artifactKind && (
                          <p className="mt-0.5 truncate text-xs text-dash-muted">
                            {item.artifactKind}
                          </p>
                        )}
                      </div>

                      <div className="xl:justify-self-end">
                        {destination.href ? (
                          <Link
                            to={destination.href}
                            aria-label={`${destination.label}: ${item.name}`}
                            className="inline-flex items-center rounded-lg border border-dash-border bg-dash-elevated px-2.5 py-1.5 text-xs font-medium text-dash-text transition-colors duration-150 hover:border-dash-accent/40 hover:bg-dash-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-dash-accent focus-visible:ring-offset-2 focus-visible:ring-offset-dash-card motion-reduce:transition-none"
                          >
                            {destination.label}
                          </Link>
                        ) : (
                          <span className="text-xs text-dash-muted">
                            Unavailable
                          </span>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </>
      )}
    </section>
  );
}

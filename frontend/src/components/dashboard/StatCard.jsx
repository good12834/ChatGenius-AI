import { Link } from "react-router-dom";
import { ArrowRight, RefreshCw } from "lucide-react";
import { formatCount } from "../../utils/dashboardFormat";

const TONE_STYLES = {
  neutral: {
    tile: "bg-dash-elevated text-dash-muted",
    value: "text-dash-text",
  },
  accent: {
    tile: "bg-dash-accent/15 text-dash-accent",
    value: "text-dash-text",
  },
  success: {
    tile: "bg-dash-success/10 text-dash-success",
    value: "text-dash-success",
  },
  "diagnostic-danger": {
    tile: "bg-dash-warning/10 text-dash-warning",
    value: "text-dash-warning",
  },
  danger: {
    tile: "bg-dash-danger/10 text-dash-danger",
    value: "text-dash-danger",
  },
};

export default function StatCard({
  label,
  icon: Icon,
  state,
  onRetry,
  tone = "neutral",
  hint,
  href,
  linkLabel = "View",
}) {
  const status = state?.status || "loading";
  const value = state?.value;
  const errorMessage = state?.error;
  const styles = TONE_STYLES[tone] || TONE_STYLES.neutral;
  const hasPositiveValue =
    status === "ready" && typeof value === "number" && value > 0;
  const valueTone = hasPositiveValue ? styles.value : "text-dash-text";
  const displayHint =
    status === "ready" && value === 0 && !hint ? "None yet" : hint;

  return (
    <div
      className="flex min-h-[152px] flex-col rounded-dash-card border border-dash-border bg-dash-card/80 p-5 shadow-dash-card"
      aria-busy={status === "loading" ? "true" : undefined}
    >
      <div className="flex items-center gap-3">
        <div
          className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${styles.tile}`}
        >
          <Icon size={18} aria-hidden="true" />
        </div>
        <h3 className="min-w-0 truncate text-sm font-medium text-dash-muted">
          {label}
        </h3>
      </div>

      <div className="mt-4">
        {status === "loading" && (
          <div className="space-y-2 motion-safe:animate-pulse motion-reduce:animate-none">
            <div className="h-8 w-20 rounded-lg bg-dash-elevated" />
            <div className="h-3 w-28 rounded bg-dash-elevated/70" />
          </div>
        )}

        {status === "error" && (
          <div>
            <p className="text-2xl font-semibold tracking-tight text-dash-muted">
              Unavailable
            </p>
            <p
              className="mt-1 line-clamp-2 text-xs text-dash-muted"
              title={errorMessage || "Unable to load this metric."}
            >
              {errorMessage || "Unable to load this metric."}
            </p>
          </div>
        )}

        {status === "ready" && (
          <div>
            <p
              className={`text-3xl font-semibold tracking-tight tabular-nums ${valueTone}`}
            >
              {formatCount(value)}
            </p>
            {displayHint && (
              <p className="mt-1 text-xs text-dash-muted">{displayHint}</p>
            )}
          </div>
        )}
      </div>

      <div className="mt-auto flex items-end justify-between gap-3 pt-4">
        {status === "error" ? (
          <button
            type="button"
            onClick={onRetry}
            aria-label={`Retry loading ${label}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-dash-border bg-dash-elevated px-2.5 py-1.5 text-xs font-medium text-dash-text transition-colors duration-150 hover:border-dash-accent/50 hover:bg-dash-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-dash-accent focus-visible:ring-offset-2 focus-visible:ring-offset-dash-bg motion-reduce:transition-none"
          >
            <RefreshCw size={13} aria-hidden="true" />
            Retry
          </button>
        ) : (
          <span />
        )}

        {status === "ready" && href && (
          <Link
            to={href}
            aria-label={`${linkLabel}: ${label}`}
            className="inline-flex items-center gap-1 text-xs font-medium text-dash-accent transition-colors duration-150 hover:text-dash-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-dash-accent focus-visible:ring-offset-2 focus-visible:ring-offset-dash-bg motion-reduce:transition-none"
          >
            {linkLabel}
            <ArrowRight size={13} aria-hidden="true" />
          </Link>
        )}
      </div>
    </div>
  );
}

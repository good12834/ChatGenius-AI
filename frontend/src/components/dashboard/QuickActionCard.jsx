import { ArrowUpRight } from "lucide-react";

export default function QuickActionCard({
  label,
  icon: Icon,
  onSelect,
  disabled = false,
  hint,
}) {
  if (disabled) {
    return (
      <div
        aria-disabled="true"
        className="rounded-dash-card border border-dash-border bg-dash-card/50 p-4 text-left opacity-70"
      >
        <div className="flex items-start justify-between gap-2">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-dash-elevated text-dash-muted">
            <Icon size={18} aria-hidden="true" />
          </div>
          <span className="rounded-full border border-dash-border bg-dash-elevated px-2 py-0.5 text-[10px] font-medium text-dash-muted">
            Soon
          </span>
        </div>
        <p className="mt-3 text-sm font-medium text-dash-muted">{label}</p>
        {hint && <p className="mt-1 text-xs text-dash-muted/80">{hint}</p>}
      </div>
    );
  }

  return (
    <button
      type="button"
      onClick={onSelect}
      title={hint || label}
      className="group rounded-dash-card border border-dash-border bg-dash-card/70 p-4 text-left transition-colors duration-150 hover:border-dash-accent/40 hover:bg-dash-elevated focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-dash-accent focus-visible:ring-offset-2 focus-visible:ring-offset-dash-bg motion-reduce:transition-none"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-dash-accent/15 text-dash-accent transition-colors duration-150 group-hover:bg-dash-accent/20 motion-reduce:transition-none">
          <Icon size={18} aria-hidden="true" />
        </div>
        <ArrowUpRight
          size={16}
          aria-hidden="true"
          className="text-dash-muted opacity-0 transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100 motion-reduce:transition-none"
        />
      </div>
      <p className="mt-3 text-sm font-medium text-dash-text">{label}</p>
      {hint && <p className="mt-1 text-xs text-dash-muted">{hint}</p>}
    </button>
  );
}

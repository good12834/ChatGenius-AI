const STATUS_PRESENTATION = {
  pending: {
    label: "Pending",
    tone: "border-dash-border bg-dash-elevated text-dash-muted",
  },
  running: {
    label: "Running",
    tone: "border-dash-blue/30 bg-dash-blue/10 text-blue-300",
  },
  completed: {
    label: "Completed",
    tone: "border-dash-success/30 bg-dash-success/10 text-dash-success",
  },
  partial: {
    label: "Partial",
    tone: "border-dash-warning/30 bg-dash-warning/10 text-dash-warning",
  },
  failed: {
    label: "Failed",
    tone: "border-dash-danger/30 bg-dash-danger/10 text-dash-danger",
  },
  cancelled: {
    label: "Cancelled",
    tone: "border-dash-border bg-dash-elevated text-dash-muted",
  },
  interrupted: {
    label: "Interrupted",
    tone: "border-dash-border bg-dash-elevated text-dash-muted",
  },
  uploaded: {
    label: "Uploaded",
    tone: "border-dash-border bg-dash-elevated text-dash-muted",
  },
  processing: {
    label: "Processing",
    tone: "border-dash-blue/30 bg-dash-blue/10 text-blue-300",
  },
  ready: {
    label: "Ready",
    tone: "border-dash-success/30 bg-dash-success/10 text-dash-success",
  },
};

function titleCase(value) {
  return value
    .split(" ")
    .filter(Boolean)
    .map((word) => `${word.charAt(0).toUpperCase()}${word.slice(1)}`)
    .join(" ");
}

export default function WorkflowStatusBadge({
  status,
  label,
  className = "",
}) {
  const normalized =
    typeof status === "string"
      ? status.trim().toLowerCase().replace(/[_-]+/g, " ")
      : "";

  const presentation = STATUS_PRESENTATION[normalized];
  const displayLabel =
    label || presentation?.label || (normalized ? titleCase(normalized) : "Unknown");
  const tone =
    presentation?.tone ||
    "border-dash-border bg-dash-elevated text-dash-muted";

  return (
    <span
      className={`inline-flex max-w-full items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium ${tone} ${className}`}
    >
      <span
        aria-hidden="true"
        className="h-1.5 w-1.5 shrink-0 rounded-full bg-current"
      />
      <span className="truncate">{displayLabel}</span>
    </span>
  );
}

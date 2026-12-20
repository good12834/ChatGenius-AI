const LABELS = {
  running: "Working…",
  success: "Completed",
  failed: "Failed",
  skipped: "Skipped",
};

const ICONS = {
  calculator: "∑",
  calculation: "∑",
  current_time: "⚙",
  file_read: "📄",
  default: "⚙",
};

export default function ToolCallBlock({ call }) {
  const status = call?.status || "running";
  const toolName = call?.name || "tool";
  const execution = call?.execution || {};
  const result =
    call?.result_summary ??
    execution.result ??
    execution.utc_time ??
    call?.error;

  const variant =
    status === "running"
      ? "border-blue-200 bg-blue-50 dark:border-blue-800 dark:bg-blue-900/30"
      : status === "success"
      ? "border-emerald-200 bg-emerald-50 dark:border-emerald-800 dark:bg-emerald-900/30"
      : "border-gray-200 bg-gray-50 dark:border-gray-700 dark:bg-gray-900";

  // Chained calls carry the original template arguments and the resolved
  // values that were actually executed.
  const resolvedArguments = call?.arguments || {};
  const chainEntries = Object.entries(call?.template_arguments || {}).filter(
    ([, value]) => typeof value === "string" && value.includes("{{")
  );
  const chainLinks = call?.chain?.links || [];
  const chainSources = [
    ...new Set(chainLinks.map((link) => link.from_step).filter(Boolean)),
  ];

  const iconVariant =
    status === "running"
      ? "bg-blue-100 text-blue-700 dark:bg-blue-800 dark:text-blue-300"
      : status === "success"
      ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-800 dark:text-emerald-300"
      : "bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-400";

  return (
    <div
      className={`my-2 flex items-center gap-3 rounded-xl border p-3 ${variant}`}
    >
      <div
        className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg font-mono text-sm font-bold ${iconVariant}`}
        aria-hidden="true"
      >
        {ICONS[toolName] || ICONS.default}
      </div>

      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-gray-900 dark:text-gray-100">
          {toolName}
        </p>
        <p className="text-xs text-gray-500 dark:text-gray-400">
          {LABELS[status] || "Waiting"}
          {result ? ` — ${String(result).slice(0, 120)}` : ""}
        </p>

        {chainEntries.length > 0 && (
          <div className="mt-1 space-y-0.5">
            {chainEntries.map(([key, template]) => (
              <p
                key={key}
                className="break-all font-mono text-[11px] text-gray-500 dark:text-gray-400"
              >
                <span className="opacity-70">{String(template)}</span>
                {" → "}
                <span className="text-gray-700 dark:text-gray-200">
                  {String(resolvedArguments[key] ?? "")}
                </span>
              </p>
            ))}
          </div>
        )}

        {chainSources.length > 0 && (
          <p className="mt-1 text-[11px] text-gray-500 dark:text-gray-400">
            chained from {chainSources.join(", ")}
          </p>
        )}
      </div>

      {status === "running" && (
        <span
          className="h-4 w-4 animate-spin rounded-full border-2 border-blue-500 border-t-transparent dark:border-blue-400"
          aria-hidden="true"
        />
      )}
    </div>
  );
}

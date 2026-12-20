export default function ToolActivity({ toolName, status }) {
  const labels = {
    running: "Working…",
    success: "Completed",
    failed: "Failed",
  };

  const icons = {
    calculator: "∑",
    current_time: "⚙",
  };

  const base =
    "my-3 flex items-center gap-3 rounded-xl border p-3";

  const variant =
    status === "running"
      ? "border-blue-200 bg-blue-50 dark:border-blue-800 dark:bg-blue-900/30"
      : status === "success"
      ? "border-emerald-200 bg-emerald-50 dark:border-emerald-800 dark:bg-emerald-900/30"
      : "border-gray-200 bg-gray-50 dark:border-gray-700 dark:bg-gray-900";

  const iconVariant =
    status === "running"
      ? "bg-blue-100 text-blue-700 dark:bg-blue-800 dark:text-blue-300"
      : status === "success"
      ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-800 dark:text-emerald-300"
      : "bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-400";

  return (
    <div className={`${base} ${variant}`}>
      <div
        className={`flex h-9 w-9 items-center justify-center rounded-lg text-sm font-mono font-bold ${iconVariant}`}
        aria-hidden="true"
      >
        {icons[toolName] || "⚙"}
      </div>

      <div className="flex-1">
        <p className="text-sm font-medium text-gray-900 dark:text-gray-100">
          {toolName}
        </p>
        <p className="text-xs text-gray-500 dark:text-gray-400">
          {labels[status] || "Waiting"}
        </p>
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

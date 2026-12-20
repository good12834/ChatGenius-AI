const STYLES = {
  pending: "bg-gray-700 text-gray-200",
  running: "bg-blue-500/20 text-blue-300 animate-pulse",
  completed: "bg-emerald-500/20 text-emerald-300",
  partial: "bg-amber-500/20 text-amber-300",
  failed: "bg-red-500/20 text-red-300",
  cancelled: "bg-gray-700 text-gray-300",
  skipped: "bg-gray-800 text-gray-400",
  retried: "bg-violet-500/20 text-violet-300",
};

export default function AgentStatusBadge({ status, className = "" }) {
  const value = String(status || "pending").toLowerCase();
  return (
    <span
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium capitalize ${
        STYLES[value] || "bg-gray-700 text-gray-200"
      } ${className}`}
    >
      {value.replaceAll("_", " ")}
    </span>
  );
}

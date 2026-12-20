export default function MemoryIndicator({
  enabled = true,
  className = "",
  label = "Memory",
}) {
  return (
    <span
      title={
        enabled
          ? "Memory on: saved memories are used as chat context."
          : "Memory off: no saved memories are used as chat context."
      }
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${enabled
        ? "border-emerald-500/50 bg-emerald-500/10 text-emerald-400"
        : "border-slate-500 bg-slate-200/60 text-slate-500 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-400"
      } ${className}`}
      aria-label={`${label}: ${enabled ? "on" : "off"}`}
    >
      <span
        className={`w-1.5 h-1.5 rounded-full ${enabled ? "bg-emerald-500 animate-pulse" : "bg-slate-400"}`}
        aria-hidden="true"
      />
      {label}: {enabled ? "on" : "off"}
    </span>
  );
}

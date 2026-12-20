import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  ListChecks,
  XCircle,
} from "lucide-react";

const STATUS_STYLES = {
  done: { icon: CheckCircle2, className: "text-emerald-400" },
  running: { icon: Loader2, className: "animate-spin text-blue-400" },
  warning: { icon: AlertTriangle, className: "text-amber-400" },
  error: { icon: XCircle, className: "text-red-400" },
};

export default function AgentProgress({ events = [], streaming = false }) {
  if (!events.length) return null;

  return (
    <div className="mt-4 overflow-hidden rounded-xl border border-gray-700 bg-gray-950/60">
      <div className="flex items-center justify-between border-b border-gray-700 px-3 py-2 text-xs font-medium text-gray-300">
        <span className="flex items-center gap-1.5">
          <ListChecks size={13} />
          Agent progress
        </span>

        {streaming ? (
          <span className="flex items-center gap-1.5 text-blue-300">
            <Loader2 size={12} className="animate-spin" />
            Working…
          </span>
        ) : (
          <span className="text-gray-500">
            {events.length} event{events.length === 1 ? "" : "s"}
          </span>
        )}
      </div>

      <ol className="max-h-64 space-y-2.5 overflow-y-auto p-3">
        {events.map((event, index) => {
          const style = STATUS_STYLES[event.status] || STATUS_STYLES.done;
          const Icon = style.icon;

          return (
            <li key={event.id || index} className="flex gap-2 text-xs">
              <Icon size={13} className={`mt-0.5 shrink-0 ${style.className}`} />

              <div className="min-w-0">
                <p className="text-gray-200">{event.label}</p>
                {event.detail && (
                  <p className="mt-0.5 whitespace-pre-wrap break-words text-gray-500">
                    {event.detail}
                  </p>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

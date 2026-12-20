import { useEffect, useRef, useState } from "react";
import { Loader2, MessagesSquare, RefreshCw } from "lucide-react";

import { streamRunEvents } from "../../services/agentService";

const MAX_EVENTS = 200;

export default function AgentCommunicationLog({ runId }) {
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(Boolean(runId));
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const sessionRef = useRef(0);

  useEffect(() => {
    if (!runId) return undefined;

    const session = sessionRef.current;
    const controller = new AbortController();

    streamRunEvents(
      runId,
      (eventName, payload) => {
        if (session !== sessionRef.current) return;
        if (eventName === "done") {
          setLoading(false);
          return;
        }
        setEvents((previous) =>
          [
            ...previous,
            {
              id: `${eventName}-${payload.id ?? previous.length}`,
              type: eventName,
              payload,
            },
          ].slice(-MAX_EVENTS)
        );
      },
      { signal: controller.signal }
    )
      .catch((err) => {
        if (session === sessionRef.current && err.name !== "AbortError") {
          setError(err.message || "Could not load events.");
        }
      })
      .finally(() => {
        if (session === sessionRef.current) setLoading(false);
      });

    return () => controller.abort();
  }, [runId, reloadKey]);

  const reload = () => {
    sessionRef.current += 1;
    setEvents([]);
    setError("");
    setLoading(true);
    setReloadKey((value) => value + 1);
  };

  if (!runId) {
    return (
      <p className="text-xs text-gray-500">
        Select a run to see its communication log.
      </p>
    );
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <h4 className="flex items-center gap-1.5 text-xs font-semibold text-gray-300">
          <MessagesSquare size={13} />
          Communication log
        </h4>
        <button
          type="button"
          onClick={reload}
          disabled={loading}
          className="flex items-center gap-1 text-[11px] text-gray-400 hover:text-white disabled:opacity-40"
        >
          <RefreshCw size={11} className={loading ? "animate-spin" : ""} />
          Reload
        </button>
      </div>

      {error && <p className="text-xs text-red-300">{error}</p>}

      <div className="max-h-64 space-y-1.5 overflow-y-auto rounded-xl border border-gray-700 bg-gray-950/60 p-2">
        {events.length === 0 && !loading && (
          <p className="text-[11px] text-gray-500">No stored events.</p>
        )}
        {loading && events.length === 0 && (
          <p className="flex items-center gap-1 text-[11px] text-gray-500">
            <Loader2 size={11} className="animate-spin" />
            Loading events…
          </p>
        )}

        {events.map((event) => (
          <div
            key={event.id}
            className="rounded-lg bg-gray-900/80 px-2 py-1.5 text-[11px]"
          >
            {event.type === "message" ? (
              <p className="text-gray-300">
                <span className="font-semibold text-violet-300">
                  {event.payload.sender} → {event.payload.recipient}
                </span>{" "}
                <span className="text-gray-500">
                  [{event.payload.message_type}]
                </span>{" "}
                {String(event.payload.content || "").slice(0, 160)}
              </p>
            ) : (
              <p className="text-gray-300">
                <span className="font-semibold text-blue-300">
                  {event.payload.agent_name}
                </span>{" "}
                <span className="text-gray-500">
                  attempt {event.payload.attempt} · {event.payload.status}
                </span>
                {event.payload.error
                  ? ` — ${String(event.payload.error).slice(0, 120)}`
                  : ""}
              </p>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

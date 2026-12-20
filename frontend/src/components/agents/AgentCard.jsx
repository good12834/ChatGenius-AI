import { Bot, Check } from "lucide-react";

export default function AgentCard({ agent, selected = false, onSelect }) {
  if (!agent) return null;

  const interactive = typeof onSelect === "function";

  return (
    <button
      type="button"
      onClick={() => onSelect?.(agent)}
      disabled={!interactive}
      aria-pressed={selected}
      className={`w-full rounded-xl border p-3 text-left transition ${
        selected
          ? "border-violet-500 bg-violet-500/10"
          : "border-gray-700 bg-gray-900 hover:border-gray-500"
      } ${interactive ? "" : "cursor-default"}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-2 text-sm font-semibold text-white">
          <Bot size={15} className="text-violet-400" />
          {agent.name || agent.agent}
        </span>
        {selected && <Check size={15} className="text-violet-400" />}
      </div>

      <p className="mt-1 line-clamp-2 text-xs text-gray-400">
        {agent.description}
      </p>

      <div className="mt-2 flex flex-wrap gap-1">
        {(agent.capabilities || []).slice(0, 4).map((capability) => (
          <span
            key={capability}
            className="rounded bg-gray-800 px-1.5 py-0.5 text-[10px] text-gray-300"
          >
            {capability.replaceAll("_", " ")}
          </span>
        ))}
      </div>

      {(agent.supported_tools?.length > 0 ||
        agent.permissions?.length > 0) && (
        <p className="mt-2 text-[10px] text-gray-500">
          {(agent.supported_tools || []).join(", ") || "no tools"}
          {" · "}
          {(agent.permissions || []).join(", ") || "no permissions"}
        </p>
      )}
    </button>
  );
}

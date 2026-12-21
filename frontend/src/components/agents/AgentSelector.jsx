import AgentCard from "./AgentCard";

export default function AgentSelector({
  agents = [],
  selected = [],
  onChange,
  disabled = false,
}) {
  const toggle = (agent) => {
    if (disabled) return;
    const name = agent.agent || agent.name;
    onChange?.(
      selected.includes(name)
        ? selected.filter((item) => item !== name)
        : [...selected, name]
    );
  };

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-white">Agents</h3>
        <button
          type="button"
          onClick={() => onChange?.([])}
          disabled={disabled || selected.length === 0}
          className="text-xs text-violet-300 hover:text-violet-200 disabled:opacity-40"
        >
          Automatic
        </button>
      </div>

      <p className="text-xs text-gray-500">
        {selected.length
          ? `Selected: ${selected.join(", ")}`
          : "Automatic: the supervisor picks the agents."}
      </p>

      <div className="grid gap-2 sm:grid-cols-2">
        {agents.map((agent) => (
          <AgentCard
            key={agent.agent || agent.name}
            agent={agent}
            selected={selected.includes(agent.agent || agent.name)}
            onSelect={disabled ? undefined : toggle}
          />
        ))}
      </div>
    </div>
  );
}

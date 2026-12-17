import { useEffect, useState } from "react";
import { toast } from "react-hot-toast";
import { toolService } from "../../services/toolService";

export default function ToolSelector({ onExecute }) {
  const [tools, setTools] = useState([]);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState(null);
  const [expression, setExpression] = useState("");
  const [running, setRunning] = useState(false);

  useEffect(() => {
    let active = true;
    toolService
      .getTools()
      .then((data) => {
        if (active) setTools(data.tools || []);
      })
      .catch(() => {
        if (active) toast.error("Could not load available tools.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const handleExecute = async (event) => {
    event.preventDefault();
    if (!selected || running) return;

    setRunning(true);
    try {
      const result = await toolService.executeTool(
        selected,
        selected === "calculator" ? { expression } : {}
      );
      onExecute?.(selected, result);
      toast.success(`Tool ${selected} executed.`);
    } catch (err) {
      toast.error(err.response?.data?.error || "Tool execution failed.");
    } finally {
      setRunning(false);
    }
  };

  if (loading) return null;

  return (
    <section className="mt-6 rounded-2xl border border-gray-200 p-4 dark:border-gray-700 dark:bg-gray-900/50">
      <h3 className="mb-3 text-sm font-semibold text-gray-900 dark:text-gray-100 uppercase tracking-wider">
        Available tools
      </h3>
      <form onSubmit={handleExecute} className="space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-end gap-3">
          <label className="text-xs font-medium text-gray-500 dark:text-gray-400">
            Tool
          </label>
          <select
            value={selected || ""}
            onChange={(event) => {
              setSelected(event.target.value || null);
              if (event.target.value === "calculator") setExpression("");
            }}
            disabled={running}
            className="flex-1 rounded-xl border border-gray-300 bg-white px-3 py-2 text-sm outline-none focus:border-blue-500 dark:border-gray-600 dark:bg-gray-800 dark:text-white disabled:opacity-50"
          >
            <option value="">Select a tool</option>
            {tools.map((tool) => (
              <option key={tool.name} value={tool.name}>
                {tool.name} — {tool.description}
              </option>
            ))}
          </select>
        </div>

        {selected === "calculator" && (
          <div className="flex flex-col sm:flex-row sm:items-end gap-3">
            <label className="text-xs font-medium text-gray-500 dark:text-gray-400">
              Expression
            </label>
            <input
              value={expression}
              onChange={(event) => setExpression(event.target.value)}
              placeholder="(12000 / 24)"
              disabled={running}
              className="flex-1 rounded-xl border border-gray-300 bg-white px-3 py-2 text-sm outline-none focus:border-blue-500 dark:border-gray-600 dark:bg-gray-800 dark:text-white disabled:opacity-50"
            />
          </div>
        )}

        <button
          type="submit"
          disabled={!selected || running}
          className="rounded-xl bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          {running ? "Executing…" : "Run tool"}
        </button>
      </form>
    </section>
  );
}

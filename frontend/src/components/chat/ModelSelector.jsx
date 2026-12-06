import { useEffect, useRef, useState } from "react";
import { ChevronDown, Cpu } from "lucide-react";
import api from "../../services/api";

export default function ModelSelector({ selectedModel, onModelChange }) {
  const [models, setModels] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const selectedRef = useRef(selectedModel);
  const onModelChangeRef = useRef(onModelChange);

  useEffect(() => {
    selectedRef.current = selectedModel;
    onModelChangeRef.current = onModelChange;
  }, [selectedModel, onModelChange]);

  useEffect(() => {
    let active = true;

    async function loadModels() {
      try {
        const response = await api.get("/chat/models");
        const available = response.data.models || [];
        if (!active) return;

        setModels(available);

        if (
          available.length &&
          !available.some((model) => model.model_key === selectedRef.current)
        ) {
          onModelChangeRef.current(available[0].model_key);
        }
      } catch {
        if (active) {
          setError("Could not load models");
        }
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    }

    loadModels();

    return () => {
      active = false;
    };
  }, []);

  return (
    <div className="relative flex items-center gap-2">
      <Cpu size={17} className="text-blue-500" />

      <select
        value={selectedModel}
        onChange={(event) => onModelChange(event.target.value)}
        disabled={loading || models.length === 0}
        aria-label="Select AI model"
        className="max-w-48 cursor-pointer bg-transparent text-sm font-medium text-slate-900 outline-none dark:text-white"
      >
        {loading && <option className="bg-slate-900">Loading models...</option>}
        {!loading && models.length === 0 && (
          <option value="" className="bg-slate-900">
            No models available
          </option>
        )}

        {models.map((model) => (
          <option
            key={model.id}
            value={model.model_key}
            className="bg-white text-slate-900 dark:bg-slate-900 dark:text-white"
          >
            {model.name}
          </option>
        ))}
      </select>

      <ChevronDown size={14} className="pointer-events-none text-slate-400" />

      {error && <span className="text-xs text-red-500">{error}</span>}
    </div>
  );
}

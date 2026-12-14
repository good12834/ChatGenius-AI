import { Sparkles, Laptop, Cloud, Globe, Microscope } from "lucide-react";

const MODES = [
  { value: "auto", label: "Automatic", icon: Sparkles },
  { value: "local", label: "Local AI", icon: Laptop },
  { value: "cloud", label: "Gemini", icon: Cloud },
  { value: "web", label: "Web Search", icon: Globe },
  { value: "research", label: "Deep Research", icon: Microscope },
];

export default function IntelligenceModeSelector({
  mode,
  setMode,
  disabled = false,
}) {
  return (
    <div className="flex flex-wrap gap-2">
      {MODES.map((item) => {
        const Icon = item.icon;
        const active = mode === item.value;

        return (
          <button
            key={item.value}
            type="button"
            onClick={() => setMode(item.value)}
            disabled={disabled}
            className={`flex items-center gap-1.5 rounded-xl px-3 py-2 text-sm font-medium transition disabled:opacity-50 ${
              active
                ? "bg-purple-600 text-white"
                : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
            }`}
          >
            <Icon size={14} />
            {item.label}
          </button>
        );
      })}
    </div>
  );
}

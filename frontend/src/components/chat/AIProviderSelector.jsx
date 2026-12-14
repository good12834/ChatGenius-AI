import { Sparkles, Cloud, HardDrive } from "lucide-react";

const PROVIDERS = [
  {
    value: "auto",
    label: "Automatic",
    icon: Sparkles,
    activeClass: "bg-purple-600 text-white",
  },
  {
    value: "gemini",
    label: "Gemini Flash",
    icon: Cloud,
    activeClass: "bg-blue-600 text-white",
  },
  {
    value: "ollama",
    label: "Ollama Local",
    icon: HardDrive,
    activeClass: "bg-green-700 text-white",
  },
];

export default function AIProviderSelector({
  provider,
  setProvider,
  disabled = false,
}) {
  return (
    <div className="flex flex-wrap gap-2">
      {PROVIDERS.map((option) => {
        const Icon = option.icon;
        const active = provider === option.value;

        return (
          <button
            key={option.value}
            type="button"
            onClick={() => setProvider(option.value)}
            disabled={disabled}
            className={`flex items-center gap-1.5 rounded-xl px-3 py-2 text-sm font-medium transition disabled:opacity-50 ${
              active
                ? option.activeClass
                : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
            }`}
          >
            <Icon size={14} />
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

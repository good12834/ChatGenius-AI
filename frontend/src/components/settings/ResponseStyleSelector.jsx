const STYLES = [
  {
    value: "concise",
    label: "Concise",
    description: "Short, to-the-point answers.",
  },
  {
    value: "detailed",
    label: "Detailed",
    description: "Thorough, in-depth answers with examples.",
  },
  {
    value: "friendly",
    label: "Friendly",
    description: "Warm, conversational tone.",
  },
  {
    value: "balanced",
    label: "Balanced",
    description: "Clear, moderately detailed answers.",
  },
  {
    value: "professional",
    label: "Professional",
    description: "Formal, professional tone.",
  },
];

export default function ResponseStyleSelector({ value, onChange }) {
  return (
    <div className="space-y-2">
      <p className="text-sm font-medium text-slate-900 dark:text-white">
        Response style
      </p>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
        {STYLES.map((style) => {
          const selected = value === style.value;
          return (
            <button
              key={style.value}
              type="button"
              onClick={() => onChange(style.value)}
              aria-pressed={selected}
              className={`flex flex-col items-center gap-1.5 rounded-xl border p-3 text-sm transition-colors ${selected
                ? "border-blue-500 bg-blue-500/10 text-blue-700 dark:bg-blue-900/20 dark:text-blue-400"
                : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
              }`}
            >
              <span className="font-semibold">{style.label}</span>
              <span className="text-[11px] opacity-80">{style.description}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

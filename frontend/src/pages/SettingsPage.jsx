import { useState } from "react";
import { Activity, Brain, User, ShieldCheck } from "lucide-react";
import PersonalizationSettings from "../components/settings/PersonalizationSettings";
import ProviderReliabilityPanel from "../components/settings/ProviderReliabilityPanel";
import MemoryPanel from "../components/memory/MemoryPanel";

const TABS = [
  { key: "personalization", label: "Personalization", icon: <User size={17} /> },
  { key: "memory", label: "Memory", icon: <Brain size={17} /> },
  {
    key: "reliability",
    label: "Provider Reliability",
    icon: <Activity size={17} />,
  },
];

export default function SettingsPage() {
  const [activeTab, setActiveTab] = useState("personalization");

  return (
    <div className="min-h-screen bg-white text-slate-900 dark:bg-slate-950 dark:text-white">
      <header className="flex items-center gap-3 border-b border-slate-200 px-4 py-4 dark:border-slate-800">
        <button
          type="button"
          className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 dark:text-slate-400"
          title="Back"
        >
          <ShieldCheck size={19} className="text-slate-500" />
        </button>
        <h1 className="flex items-center gap-2 text-lg font-semibold">
          <ShieldCheck size={19} className="text-blue-500" />
          Settings
        </h1>
      </header>

      <nav className="border-b border-slate-200 px-4 dark:border-slate-800">
        <div className="flex gap-1">
          {TABS.map((tab) => {
            const active = activeTab === tab.key;
            return (
              <button
                key={tab.key}
                onClick={() => setActiveTab(tab.key)}
                className={`flex items-center gap-2 border-b-2 px-3 py-4 text-sm font-medium transition-colors ${
                  active
                    ? "border-blue-500 text-blue-600 dark:text-blue-400"
                    : "border-transparent text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-300"
                }`}
              >
                {tab.icon} {tab.label}
              </button>
            );
          })}
        </div>
      </nav>

      <main className="mx-auto w-full max-w-3xl px-4 py-6 space-y-6">
        {activeTab === "personalization" ? (
          <PersonalizationSettings />
        ) : activeTab === "memory" ? (
          <MemoryPanel />
        ) : (
          <ProviderReliabilityPanel />
        )}
      </main>
    </div>
  );
}

import { Link } from "react-router-dom";
import { Bot, Bug, Menu, Sparkles, Wrench } from "lucide-react";
import ModelSelector from "./ModelSelector";

export default function ChatHeader({
  selectedModel,
  onModelChange,
  onOpenSidebar,
  showSidebarButton = true,
}) {
  return (
    <header className="flex h-16 items-center justify-between border-b border-slate-200 px-4 dark:border-slate-800">
      <div className="flex items-center gap-3">
        {showSidebarButton && (
          <button
            type="button"
            onClick={onOpenSidebar}
            className="rounded-lg p-2 hover:bg-slate-100 dark:hover:bg-slate-800"
            title="Open sidebar"
            aria-label="Open sidebar"
          >
            <Menu size={20} />
          </button>
        )}

        <div className="flex items-center gap-2">
          <Sparkles className="text-blue-600" size={19} />
          <span className="font-semibold">ChatGenius AI</span>
        </div>
      </div>

      <div className="flex items-center gap-3">
        <Link
          to="/agents"
          className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-sm text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
        >
          <Bot size={16} />
          Agents
        </Link>

        <Link
          to="/debugging"
          className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-sm text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
        >
          <Bug size={16} />
          Debug
        </Link>

        <Link
          to="/repair"
          className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-sm text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
        >
          <Wrench size={16} />
          Repair
        </Link>

        <ModelSelector
          selectedModel={selectedModel}
          onModelChange={onModelChange}
        />
      </div>
    </header>
  );
}

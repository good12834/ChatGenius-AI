import { Link } from "react-router-dom";
import { Bot, History } from "lucide-react";

import AgentExecutionPanel from "../components/agents/AgentExecutionPanel";

export default function AgentsPage() {
  return (
    <main className="min-h-screen bg-gray-950 px-4 py-8 text-white">
      <div className="mx-auto max-w-4xl space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="flex items-center gap-2 text-2xl font-bold">
              <Bot size={22} className="text-violet-400" />
              Multi-Agent Workspace
            </h1>
            <p className="mt-1 text-sm text-gray-400">
              Several specialized agents collaborate on one request and the
              supervisor verifies their combined answer.
            </p>
          </div>

          <Link
            to="/agents/history"
            className="flex items-center gap-1.5 rounded-xl border border-gray-700 px-3 py-2 text-sm text-gray-300 hover:bg-gray-900"
          >
            <History size={15} />
            Run history
          </Link>
        </header>

        <AgentExecutionPanel />
      </div>
    </main>
  );
}

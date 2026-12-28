import { Link } from "react-router-dom";
import {
  Bot,
  Brain,
  FileText,
  MessageSquare,
  Settings as SettingsIcon,
  Sparkles,
  Wrench,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";

const FEATURES = [
  {
    title: "AI Chat Workspace",
    description:
      "Stream responses across models with voice input, conversation memory, and hybrid modes.",
    to: "/dashboard",
    icon: MessageSquare,
  },
  {
    title: "Document Intelligence",
    description:
      "Upload PDFs, spreadsheets, and docs to ask questions, summarize, and extract insights.",
    to: "/documents",
    icon: FileText,
  },
  {
    title: "Knowledge Bases",
    description:
      "Organize sources and explore entities with knowledge graph reasoning and Q&A.",
    to: "/knowledge-bases",
    icon: Brain,
  },
  {
    title: "Autonomous Agents",
    description:
      "Run multi-step agent workflows with approval gates, timelines, and patch reviews.",
    to: "/agents",
    icon: Bot,
  },
  {
    title: "Debugging & Repair",
    description:
      "Inspect errors, run automated diagnostics, and review repair proposals.",
    to: "/debugging",
    icon: Wrench,
  },
  {
    title: "Personalization & Settings",
    description:
      "Configure memory preferences, model reliability, and account personalization.",
    to: "/settings",
    icon: SettingsIcon,
  },
];

export default function Home() {
  const { user } = useAuth();

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-white">
      <header className="border-b border-slate-200 bg-white/80 backdrop-blur dark:border-slate-800 dark:bg-slate-950/80">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-4">
          <Link to="/" className="flex items-center gap-2 text-lg font-semibold">
            <Sparkles size={20} className="text-blue-600 dark:text-blue-400" />
            <span>ChatGenius AI</span>
          </Link>

          <div className="flex items-center gap-3">
            {user ? (
              <Link
                to="/dashboard"
                className="rounded-xl bg-blue-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-blue-700"
              >
                Open Workspace
              </Link>
            ) : (
              <>
                <Link
                  to="/login"
                  className="rounded-xl px-4 py-2 text-sm font-medium text-slate-600 transition hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                >
                  Sign In
                </Link>
                <Link
                  to="/register"
                  className="rounded-xl bg-blue-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-blue-700"
                >
                  Get Started
                </Link>
              </>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-6 py-16">
        <section className="mx-auto max-w-3xl text-center">
          <h1 className="text-4xl font-bold tracking-tight sm:text-5xl">
            Your Unified AI Workspace
          </h1>
          <p className="mt-4 text-lg text-slate-600 dark:text-slate-400">
            Chat with multiple AI providers, analyze documents, query knowledge
            bases, and orchestrate autonomous agents in one place.
          </p>
          <div className="mt-8 flex flex-wrap justify-center gap-4">
            <Link
              to={user ? "/dashboard" : "/login"}
              className="rounded-xl bg-blue-600 px-6 py-3 text-sm font-semibold text-white transition hover:bg-blue-700"
            >
              {user ? "Go to Chat" : "Start Chatting"}
            </Link>
            <Link
              to="/settings"
              className="rounded-xl border border-slate-300 bg-white px-6 py-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              Configure Settings
            </Link>
          </div>
        </section>

        <section className="mt-16 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map((feature) => {
            const Icon = feature.icon;
            return (
              <Link
                key={feature.title}
                to={feature.to}
                className="group rounded-2xl border border-slate-200 bg-white p-6 transition hover:border-blue-500/50 hover:shadow-md dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="mb-4 inline-flex rounded-xl bg-blue-50 p-3 text-blue-600 dark:bg-blue-950/60 dark:text-blue-400">
                  <Icon size={20} />
                </div>
                <h2 className="text-base font-semibold group-hover:text-blue-600 dark:group-hover:text-blue-400">
                  {feature.title}
                </h2>
                <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
                  {feature.description}
                </p>
              </Link>
            );
          })}
        </section>
      </main>
    </div>
  );
}

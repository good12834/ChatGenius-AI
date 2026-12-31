

import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Link } from "react-router-dom";

const features = [
  {
    icon: "✦",
    title: "Intelligent AI Chat",
    description:
      "Have natural conversations with AI that understands context, remembers information, and helps you get things done.",
    color: "from-violet-500 to-indigo-500",
  },
  {
    icon: "⌕",
    title: "Real-Time Research",
    description:
      "Research topics, discover current information, and generate answers supported by relevant sources.",
    color: "from-blue-500 to-cyan-400",
  },
  {
    icon: "▤",
    title: "Document Intelligence",
    description:
      "Upload PDFs, Word documents, CSVs, and Excel files. Extract insights and understand your information.",
    color: "from-fuchsia-500 to-purple-500",
  },
  {
    icon: "⌘",
    title: "AI Coding Assistant",
    description:
      "Analyze code, investigate errors, suggest fixes, and support complex development workflows.",
    color: "from-cyan-500 to-blue-500",
  },
  {
    icon: "◈",
    title: "Knowledge Base",
    description:
      "Connect your documents to AI-powered retrieval and get answers grounded in your own knowledge.",
    color: "from-emerald-500 to-teal-400",
  },
  {
    icon: "◎",
    title: "Autonomous AI Agents",
    description:
      "Coordinate specialized agents to analyze, research, verify, and produce useful deliverables.",
    color: "from-orange-500 to-pink-500",
  },
];

const agents = [
  { name: "Research Agent", icon: "⌕", detail: "Finds and analyzes information." },
  { name: "Data Agent", icon: "▤", detail: "Turns data into useful insights." },
  { name: "Coding Agent", icon: "⌘", detail: "Investigates and improves code." },
  { name: "Document Agent", icon: "▧", detail: "Creates structured documents." },
];

const steps = [
  { number: "01", title: "Ask", description: "Describe your task in natural language." },
  { number: "02", title: "Analyze", description: "AI understands your request and context." },
  { number: "03", title: "Execute", description: "The right tools and agents work together." },
  { number: "04", title: "Deliver", description: "Receive useful answers and finished results." },
];

function ArrowIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true" className="h-4 w-4">
      <path
        d="M5 12h14m-7-7 7 7-7 7"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function Sparkle() {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true" className="h-5 w-5">
      <path
        d="m12 2 2.2 7.8L22 12l-7.8 2.2L12 22l-2.2-7.8L2 12l7.8-2.2L12 2Z"
        fill="currentColor"
      />
    </svg>
  );
}

function Logo() {
  return (
    <a href="/" className="flex items-center gap-2.5">
      <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-violet-500 to-blue-500 text-white shadow-lg shadow-violet-500/20">
        <Sparkle />
      </div>
      <span className="text-xl font-bold tracking-tight text-white">
        ChatGenius<span className="text-violet-400"> AI</span>
      </span>
    </a>
  );
}

export default function HomePage() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [prompt, setPrompt] = useState("");

  const navigate = useNavigate();

  const submitPrompt = (event) => {
    event.preventDefault();
    if (!prompt.trim()) return;

    navigate(`/chat?message=${encodeURIComponent(prompt.trim())}`, { replace: true });
  };

  const navLinks = [
    ["Features", "#features"],
    ["AI Agents", "#agents"],
    ["How it works", "#workflow"],
    ["About", "#about"],
  ];

  return (
    <main className="min-h-screen overflow-hidden bg-[#080b16] font-sans text-white selection:bg-violet-500/30">
      {/* Background decoration */}
      <div className="pointer-events-none fixed inset-0 -z-0 overflow-hidden">
        <div className="absolute -left-48 top-20 h-[500px] w-[500px] rounded-full bg-violet-600/10 blur-[150px]" />
        <div className="absolute -right-48 top-[600px] h-[500px] w-[500px] rounded-full bg-blue-600/10 blur-[150px]" />
      </div>

      {/* Navigation */}
      <header className="relative z-20 border-b border-white/[0.07] bg-[#080b16]/80 backdrop-blur-xl">
        <nav className="mx-auto flex max-w-7xl items-center justify-between px-5 py-4 lg:px-8">
          <Logo />

          <div className="hidden items-center gap-8 md:flex">
            {navLinks.map(([label, href]) => (
              <Link
                key={label}
                to={href}
                className="text-sm text-slate-400 transition hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:ring-2 focus-ring-violet-500"
              >
                {label}
              </Link>
            ))}
          </div>

          <div className="hidden items-center gap-4 md:flex">
            <Link
              to="/login"
              className="text-sm font-medium text-slate-300 transition hover:text-white"
            >
              Log in
            </Link>
            <Link
              to="/register"
              className="rounded-xl bg-white px-5 py-2.5 text-sm font-semibold text-[#080b16] transition hover:bg-violet-100"
            >
              Get started <span className="ml-1">↗</span>
            </Link>
          </div>

          <button
            type="button"
            aria-label="Toggle navigation"
            aria-expanded={mobileOpen}
            onClick={() => setMobileOpen(!mobileOpen)}
            className="rounded-lg border border-white/10 px-3 py-2 text-xl text-white md:hidden focus-visible:outline focus-visible:outline-2 focus-visible:ring-2 focus-ring-violet-500"
          >
            {mobileOpen ? "×" : "☰"}
          </button>
        </nav>

        {mobileOpen && (
          <div className="border-t border-white/10 bg-[#0c1020] px-5 py-5 md:hidden">
            {navLinks.map(([label, href]) => (
              <a
                key={label}
                href={href}
                onClick={() => setMobileOpen(false)}
                className="block py-3 text-sm text-slate-300"
              >
                {label}
              </a>
            ))}
            <a href="/login" className="mt-3 block py-3 text-sm text-white">
              Log in
            </a>
            <a
              href="/register"
              className="mt-2 block rounded-xl bg-violet-600 px-4 py-3 text-center text-sm font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:ring-2 focus-ring-violet-500"
            >
              Get started
            </a>
          </div>
        )}
      </header>

      {/* Hero */}
      <section className="relative z-10 mx-auto max-w-7xl px-5 pb-24 pt-20 lg:px-8 lg:pb-32 lg:pt-28">
        <div className="mx-auto max-w-4xl text-center">
          <div className="mb-8 inline-flex items-center gap-2 rounded-full border border-violet-400/20 bg-violet-500/10 px-4 py-2 text-xs font-medium text-violet-300">
            <span className="h-2 w-2 animate-pulse rounded-full bg-emerald-400" />
            Meet your intelligent AI workspace
          </div>

          <h1 className="text-5xl font-bold leading-[1.12] tracking-tight sm:text-6xl lg:text-7xl">
            Think bigger.
            <br />
            <span className="bg-gradient-to-r from-violet-400 via-purple-400 to-blue-400 bg-clip-text text-transparent">
              Achieve more with AI.
            </span>
          </h1>

          <p className="mx-auto mt-7 max-w-2xl text-base leading-8 text-slate-400 sm:text-lg">
            Meet ChatGenius AI — your intelligent workspace for conversations,
            research, documents, coding, and autonomous AI agents.
          </p>

          <div className="mt-10 flex flex-col justify-center gap-4 sm:flex-row">
            <a
              href="/register"
              className="group inline-flex items-center justify-center gap-3 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-7 py-4 font-semibold shadow-xl shadow-violet-600/20 transition hover:-translate-y-0.5 hover:shadow-violet-500/30 focus-visible:outline focus-visible:outline-2 focus-visible:ring-2 focus-ring-violet-500"
            >
              Start for free
              <ArrowIcon />
            </a>
            <Link
              to="#features"
              className="inline-flex items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] px-7 py-4 font-semibold text-slate-200 transition hover:bg-white/[0.08]"
            >
              Explore features
            </Link>
          </div>
        </div>

        {/* Chat interface preview */}
        <div className="relative mx-auto mt-20 max-w-4xl">
          <div className="absolute -inset-1 rounded-3xl bg-gradient-to-r from-violet-600/30 via-blue-500/20 to-purple-600/30 opacity-70 blur-xl" />

          <div className="relative overflow-hidden rounded-2xl border border-white/10 bg-[#101526]/95 shadow-2xl shadow-black/40">
            <div className="flex items-center justify-between border-b border-white/[0.07] px-5 py-4">
              <div className="flex items-center gap-3">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-violet-500 to-blue-500">
                  <Sparkle />
                </div>
                <div>
                  <p className="text-sm font-semibold">ChatGenius AI</p>
                  <p className="text-xs text-emerald-400">AI workspace</p>
                </div>
              </div>
              <span className="rounded-lg border border-white/10 px-3 py-1.5 text-xs text-slate-400">
                New conversation
              </span>
            </div>

            <div className="min-h-64 px-6 py-9 sm:px-12">
              <div className="mx-auto max-w-xl text-center">
                <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-violet-500/20 to-blue-500/20 text-violet-300">
                  <Sparkle />
                </div>
                <h3 className="mt-5 text-xl font-semibold">
                  What can I help you accomplish?
                </h3>
                <p className="mt-2 text-sm text-slate-400">
                  Ask a question, analyze a document, or start an AI workflow.
                </p>
              </div>

              <form
                onSubmit={submitPrompt}
                className="mx-auto mt-9 flex max-w-2xl items-center gap-3 rounded-2xl border border-white/10 bg-[#080d1b] p-2 shadow-inner"
              >
                <input
                  value={prompt}
                  onChange={(event) => setPrompt(event.target.value)}
                  placeholder="Ask ChatGenius anything..."
                  aria-label="Ask ChatGenius a question"
                  className="min-w-0 flex-1 bg-transparent px-3 py-3 text-sm text-white outline-none placeholder:text-slate-500"
                />
                <button
                  type="submit"
                  aria-label="Send prompt"
                  className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-violet-600 to-blue-600 text-lg transition hover:scale-105"
                >
                  ↑
                </button>
              </form>
              <p className="mt-3 text-center text-xs text-slate-500">
                Example interface preview · Connect to your real chat route during integration
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* Features */}
      <section id="features" className="relative z-10 border-t border-white/[0.06] bg-white/[0.03] py-24">
        <div className="mx-auto max-w-7xl px-5 lg:px-8">
          <div className="mx-auto mb-14 max-w-2xl text-center">
            <p className="text-sm font-semibold uppercase tracking-[0.2em] text-violet-400">
              Powerful capabilities
            </p>
            <h2 className="mt-4 text-3xl font-bold sm:text-4xl">
              Everything you need.
              <br />
              <span className="text-slate-400">One intelligent workspace.</span>
            </h2>
            <p className="mt-5 leading-7 text-slate-400">
              More than a chatbot. A complete AI environment designed to help
              you think, create, research, and work smarter.
            </p>
          </div>

          <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {features.map((feature) => (
              <article
                key={feature.title}
                className="group rounded-2xl border border-white/[0.08] bg-[#101526]/70 p-7 transition duration-300 hover:-translate-y-1 hover:border-violet-400/30 hover:bg-[#151b30]"
              >
                <div
                  className={`mb-6 flex h-12 w-12 items-center justify-center rounded-xl bg-gradient-to-br ${feature.color} text-xl font-bold text-white shadow-lg`}
                >
                  {feature.icon}
                </div>
                <h3 className="text-lg font-semibold">{feature.title}</h3>
                <p className="mt-3 text-sm leading-7 text-slate-400">
                  {feature.description}
                </p>
                <Link
                  to="/register"
                  className="mt-6 inline-flex items-center gap-2 text-sm font-semibold text-violet-400 transition group-hover:gap-3 focus-visible:outline focus-visible:outline-2 focus-visible:ring-2 focus-ring-violet-500"
                >
                  Explore <ArrowIcon />
                </Link>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* Hybrid AI */}
      <section id="about" className="relative z-10 py-24">
        <div className="mx-auto grid max-w-7xl items-center gap-14 px-5 lg:grid-cols-2 lg:px-8">
          <div>
            <p className="text-sm font-semibold uppercase tracking-[0.2em] text-blue-400">
              Hybrid intelligence
            </p>
            <h2 className="mt-5 text-4xl font-bold leading-tight sm:text-5xl">
              Powerful AI.
              <br />
              <span className="bg-gradient-to-r from-violet-400 to-blue-400 bg-clip-text text-transparent">
                Flexible by design.
              </span>
            </h2>
            <p className="mt-6 leading-8 text-slate-400">
              ChatGenius AI is designed around a hybrid AI architecture,
              combining local intelligence with cloud-powered capabilities.
              Choose the right provider for your workflow.
            </p>

            <div className="mt-9 space-y-5">
              {[
                ["Local AI with Ollama", "Run supported models locally."],
                ["Cloud AI with Gemini", "Access powerful cloud-based intelligence."],
                ["Intelligent routing", "Use provider-aware routing for different tasks."],
              ].map(([title, description]) => (
                <div key={title} className="flex gap-4">
                  <div className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-emerald-500/10 text-emerald-400">
                    ✓
                  </div>
                  <div>
                    <h3 className="font-semibold">{title}</h3>
                    <p className="mt-1 text-sm text-slate-400">{description}</p>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-3xl border border-white/10 bg-gradient-to-br from-[#15152d] to-[#0d1729] p-7 sm:p-10">
            <div className="mb-7 flex items-center justify-between">
              <p className="font-semibold">AI Provider Architecture</p>
              <span className="rounded-full bg-emerald-400/10 px-3 py-1 text-xs text-emerald-400">
                Hybrid design
              </span>
            </div>

            <div className="rounded-2xl border border-violet-400/20 bg-violet-500/[0.08] p-6 text-center">
              <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-violet-500 text-xl">
                ✦
              </div>
              <h3 className="mt-3 font-semibold">ChatGenius AI Router</h3>
              <p className="mt-1 text-xs text-slate-400">
                Provider selection and request orchestration
              </p>
            </div>

            <div className="mx-auto h-10 w-px bg-gradient-to-b from-violet-400 to-blue-400" />

            <div className="grid grid-cols-2 gap-4">
              <div className="rounded-2xl border border-white/10 bg-white/[0.04] p-5 text-center">
                <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-xl bg-blue-500/20 text-xl">
                  ◉
                </div>
                <h3 className="mt-3 font-semibold">Ollama</h3>
                <p className="mt-1 text-xs text-slate-400">Local AI</p>
              </div>
              <div className="rounded-2xl border border-white/10 bg-white/[0.04] p-5 text-center">
                <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-xl bg-violet-500/20 text-xl">
                  ✧
                </div>
                <h3 className="mt-3 font-semibold">Gemini</h3>
                <p className="mt-1 text-xs text-slate-400">Cloud AI</p>
              </div>
            </div>
            <p className="mt-6 text-center text-xs text-slate-500">
              Conceptual architecture illustration
            </p>
          </div>
        </div>
      </section>

      {/* Agents */}
      <section id="agents" className="relative z-10 border-y border-white/[0.06] bg-white/[0.03] py-24">
        <div className="mx-auto max-w-7xl px-5 lg:px-8">
          <div className="mx-auto mb-14 max-w-2xl text-center">
            <p className="text-sm font-semibold uppercase tracking-[0.2em] text-violet-400">
              Beyond conversations
            </p>
            <h2 className="mt-4 text-3xl font-bold sm:text-4xl">
              Meet your AI team.
            </h2>
            <p className="mt-5 leading-7 text-slate-400">
              Specialized agents can collaborate to handle complex tasks and
              turn your ideas into finished work.
            </p>
          </div>

          <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
            {agents.map((agent) => (
              <div
                key={agent.name}
                className="rounded-2xl border border-white/10 bg-[#101526] p-6 text-center transition hover:border-violet-400/30"
              >
                <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-violet-500/20 to-blue-500/20 text-2xl text-violet-300">
                  {agent.icon}
                </div>
                <h3 className="mt-5 font-semibold">{agent.name}</h3>
                <p className="mt-2 text-sm leading-6 text-slate-400">
                  {agent.detail}
                </p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Workflow */}
      <section id="workflow" className="relative z-10 py-24">
        <div className="mx-auto max-w-7xl px-5 lg:px-8">
          <div className="mx-auto mb-14 max-w-2xl text-center">
            <p className="text-sm font-semibold uppercase tracking-[0.2em] text-blue-400">
              Simple and intelligent
            </p>
            <h2 className="mt-4 text-3xl font-bold sm:text-4xl">
              From idea to result.
            </h2>
            <p className="mt-5 text-slate-400">
              A streamlined experience for turning complex requests into
              meaningful results.
            </p>
          </div>

          <div className="grid gap-8 md:grid-cols-4">
            {steps.map((step) => (
              <div key={step.number} className="relative">
                <p className="text-5xl font-bold text-violet-400/30">
                  {step.number}
                </p>
                <h3 className="mt-5 text-xl font-semibold">{step.title}</h3>
                <p className="mt-3 text-sm leading-7 text-slate-400">
                  {step.description}
                </p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* CTA */}
      <section className="relative z-10 px-5 pb-24">
        <div className="relative mx-auto max-w-7xl overflow-hidden rounded-3xl border border-violet-400/20 bg-gradient-to-br from-[#24154c] via-[#17234d] to-[#102b45] px-7 py-16 text-center sm:px-12">
          <div className="absolute -left-20 -top-32 h-72 w-72 rounded-full bg-violet-500/20 blur-[100px]" />
          <div className="absolute -bottom-40 -right-20 h-72 w-72 rounded-full bg-blue-500/20 blur-[100px]" />
          <div className="relative">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-white/10">
              <Sparkle />
            </div>
            <h2 className="mx-auto mt-6 max-w-2xl text-3xl font-bold leading-tight sm:text-5xl">
              Your next great idea starts here.
            </h2>
            <p className="mx-auto mt-5 max-w-xl leading-7 text-blue-100/70">
              Bring your questions, projects, and ideas. Let ChatGenius AI help
              you move forward.
            </p>
            <a
              href="/register"
              className="mt-9 inline-flex items-center gap-3 rounded-xl bg-white px-7 py-4 font-semibold text-[#11152a] transition hover:-translate-y-1 hover:bg-violet-100 focus-visible:outline focus-visible:outline-2 focus-visible:ring-2 focus-ring-violet-500"
            >
              Get started today <ArrowIcon />
            </a>
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="relative z-10 border-t border-white/[0.07] bg-[#060812]">
        <div className="mx-auto grid max-w-7xl gap-12 px-5 py-14 sm:grid-cols-2 lg:grid-cols-4 lg:px-8">
          <div>
            <Logo />
            <p className="mt-5 max-w-xs text-sm leading-7 text-slate-500">
              One intelligent workspace for conversations, research, creativity,
              and productivity.
            </p>
          </div>

          <div>
            <h3 className="font-semibold">Product</h3>
            <div className="mt-5 space-y-3 text-sm text-slate-400">
              <a href="#features" className="block hover:text-white">Features</a>
              <a href="#agents" className="block hover:text-white">AI Agents</a>
              <a href="#workflow" className="block hover:text-white">How it works</a>
              <a href="/pricing" className="block hover:text-white">Pricing</a>
            </div>
          </div>

          <div>
            <h3 className="font-semibold">Resources</h3>
            <div className="mt-5 space-y-3 text-sm text-slate-400">
              <a href="/docs" className="block hover:text-white">Documentation</a>
              <a href="/help" className="block hover:text-white">Help center</a>
              <a href="/contact" className="block hover:text-white">Contact</a>
            </div>
          </div>

          <div>
            <h3 className="font-semibold">Legal</h3>
            <div className="mt-5 space-y-3 text-sm text-slate-400">
              <a href="/privacy" className="block hover:text-white">Privacy policy</a>
              <a href="/terms" className="block hover:text-white">Terms of service</a>
            </div>
          </div>
        </div>

        <div className="border-t border-white/[0.06] px-5 py-6 text-center text-xs text-slate-500">
          © {new Date().getFullYear()} ChatGenius AI. All rights reserved.
        </div>
      </footer>
    </main>
  );
}

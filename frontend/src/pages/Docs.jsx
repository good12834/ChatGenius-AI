import { useState } from "react";

export default function Docs() {
  const [view, setView] = useState("overview");

  const sections = [
    {
      title: "Getting Started",
      id: "getting-started",
      description: "Quickstart guide and installation.",
    },
    {
      title: "API Reference",
      id: "api-reference",
      description: "Full API documentation and endpoints.",
    },
    {
      title: "Guides",
      id: "guides",
      description: "Tutorials and how-to articles.",
    },
    {
      title: "Concepts",
      id: "concepts",
      description: "Core concepts and architecture.",
    },
  ];

  return (
    <div className="min-h-screen bg-[080b16] text-slate-900 py-24">
      <div className="mx-auto max-w-7xl px-5 sm:px-6 lg:px-8">
        <div className="mx-auto text-center mb-12">
          <h1 className="text-4xl font-bold tracking-tight sm:text-5xl">
            documentation
          </h1>
          <p className="mt-4 text-lg text-slate-400">
            Find guides, API references, and conceptual docs.
          </p>
        </div>

        <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {sections.map((section) => (
            <div
              key={section.id}
              className="rounded-3xl border border-white/10 bg-gradient-to-br from-[#15152d] to-[#0d1729] p-6 sm:p-10 hover:bg-[#1a203d] transition-colors cursor-pointer"
              onClick={() => setView(section.id)}
            >
              <h3 className="text-xl font-semibold mb-2">
                {section.title}
              </h3>
              <p className="text-slate-400">{section.description}</p>
            </div>
          ))}
        </div>

        <div className="mt-16 border-t border-white/[0.06] bg-white/[0.015] py-12">
          <p className="text-center text-sm text-slate-400">
            © {new Date().getFullYear()} ChatGenius AI. All rights reserved.
          </p>
        </div>
      </div>
    </div>
  );
}
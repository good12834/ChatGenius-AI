import { useState } from "react";

export default function Help() {
  const [view, setView] = useState("support");

  const sections = [
    {
      title: "Support Center",
      id: "support",
      description: "Get help with common issues and questions.",
    },
    {
      title: "FAQ",
      id: "faq",
      description: "Frequently asked questions and answers.",
    },
    {
      title: "Contact",
      id: "contact",
      description: "Reach out to our support team directly.",
    },
  ];

  return (
    <div className="min-h-screen bg-[080b16] text-slate-900 py-24">
      <div className="mx-auto max-w-7xl px-5 sm:px-6 lg:px-8">
        <div className="mx-auto text-center mb-12">
          <h1 className="text-4xl font-bold tracking-tight sm:text-5xl">
            help center
          </h1>
          <p className="mt-4 text-lg text-slate-400">
            Find answers to common questions or contact our support team.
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
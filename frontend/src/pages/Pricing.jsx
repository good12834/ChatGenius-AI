import { useState } from "react";

export default function Pricing() {
  const [selected, setSelected] = useState("basic");

  const plans = [
    {
      name: "Basic",
      price: "Free",
      features: [
        "100 messages/month",
        "Standard AI models",
        "Community support",
      ],
    },
    {
      name: "Pro",
      price: "$29/month",
      features: [
        "Unlimited messages",
        "All AI models including Gemini",
        "Priority support",
        "Advanced analytics",
      ],
    },
    {
      name: "Enterprise",
      price: "Custom",
      features: [
        "Dedicated agent",
        "Custom integrations",
        "24/7 support",
        "SLA guarantee",
      ],
    },
  ];

  return (
    <div className="min-h-screen bg-[080b16] text-slate-900 py-24">
      <div className="mx-auto max-w-7xl px-5 sm:px-6 lg:px-8">
        <div className="mx-auto text-center mb-12">
          <h1 className="text-4xl font-bold tracking-tight sm:text-5xl">
            pricing
          </h1>
          <p className="mt-4 text-lg text-slate-400">
            Transparent pricing for every stage of your AI journey.
          </p>
        </div>

        <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {plans.map((plan) => (
            <div
              key={plan.name}
              className="rounded-3xl border border-white/10 bg-gradient-to-br from-[#15152d] to-[#0d1729] p-8 sm:p-10 hover:bg-[#1a203d] transition-colors"
            >
              <h3 className="text-2xl font-bold mb-4">
                {plan.name}
                <span className="text-violet-400 ml-2">{plan.price}</span>
              </h3>
              <ul className="space-y-3 text-sm text-slate-400">
                {plan.features.map((feature) => (
                  <li key={feature} className="flex items-start">
                    <svg
                      xmlns="http://www.w3.org/2000/svg"
                      className="h-4 w-4 flex-shrink-0 text-violet-400 mt-1.5"
                      viewBox="0 0 24 24"
                    >
                      <path
                        d="M12 5v14M5 12h14M12 12l8-8-8-8"
                        stroke="currentColor"
                        strokeWidth="1.5"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                    </svg>
                    <span>{feature}</span>
                  </li>
                ))}
              </ul>
              <a
                href="#contact"
                className="mt-6 inline-flex items-center gap-2 rounded-xl bg-violet-600 px-4 py-2.5 text-sm font-medium text-white transition hover:bg-violet-700"
              >
                Contact sales
                <svg
                  xmlns="http://www.w3.org/2000/svg"
                  className="h-4 w-4"
                  viewBox="0 0 24 24"
                >
                  <path
                    d="M5 12h14m-7-7 7 7-7 7"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              </a>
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
import { ArrowDown, Bot, Clock } from "lucide-react";

import AgentStatusBadge from "./AgentStatusBadge";

export default function AgentTaskTimeline({ steps = [] }) {
  if (!steps.length) {
    return (
      <p className="text-xs text-gray-500">No tasks were assigned.</p>
    );
  }

  return (
    <ol className="space-y-0">
      {steps.map((step, index) => (
        <li key={step.step_id || index} className="relative pl-6">
          {index < steps.length - 1 && (
            <span className="absolute left-[7px] top-4 h-full w-px bg-gray-700" />
          )}
          <span className="absolute left-0 top-1.5 flex h-3.5 w-3.5 items-center justify-center rounded-full border border-gray-600 bg-gray-900">
            <span className="h-1.5 w-1.5 rounded-full bg-violet-400" />
          </span>

          <div className="pb-4">
            <div className="flex flex-wrap items-center gap-2">
              <span className="flex items-center gap-1 text-xs font-semibold text-gray-200">
                <Bot size={12} className="text-violet-400" />
                {step.agent}
              </span>
              <AgentStatusBadge status={step.status} />
              {step.attempts > 1 && (
                <span className="text-[10px] text-amber-300">
                  {step.attempts} attempts
                </span>
              )}
              {step.duration_ms != null && (
                <span className="flex items-center gap-0.5 text-[10px] text-gray-500">
                  <Clock size={10} />
                  {step.duration_ms} ms
                </span>
              )}
            </div>

            <p className="mt-0.5 text-xs text-gray-400">{step.task}</p>

            {step.depends_on?.length > 0 && (
              <p className="mt-0.5 flex items-center gap-1 text-[10px] text-gray-500">
                <ArrowDown size={10} />
                after {step.depends_on.join(", ")}
              </p>
            )}

            {step.error && (
              <p className="mt-1 text-[11px] text-red-300">
                {step.error}
              </p>
            )}

            {step.answer_preview && (
              <p className="mt-1 line-clamp-2 text-[11px] text-gray-500">
                {step.answer_preview}
              </p>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}

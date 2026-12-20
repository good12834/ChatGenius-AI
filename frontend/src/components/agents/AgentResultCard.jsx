import { AlertTriangle, ExternalLink, Globe, ShieldCheck } from "lucide-react";

import AgentStatusBadge from "./AgentStatusBadge";

export default function AgentResultCard({ result, completeness }) {
  if (!result) return null;

  const sources = result.sources || [];
  const conflicts = result.conflicts || [];
  const citationIssues = result.citation_issues || [];

  return (
    <div className="space-y-3 rounded-2xl border border-gray-700 bg-gray-900 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-1.5 text-sm font-semibold text-white">
          <ShieldCheck size={15} className="text-emerald-400" />
          Combined result
        </h3>
        {completeness && <AgentStatusBadge status={completeness} />}
      </div>

      <p className="whitespace-pre-wrap text-sm leading-6 text-gray-200">
        {result.answer}
      </p>

      {result.agents?.length > 0 && (
        <p className="text-xs text-gray-500">
          Agents: {result.agents.join(", ")}
        </p>
      )}

      {sources.length > 0 && (
        <div>
          <p className="mb-1 flex items-center gap-1 text-xs font-medium text-gray-400">
            <Globe size={12} />
            Sources ({sources.length})
          </p>
          <ul className="space-y-1 text-xs">
            {sources.map((source, index) => (
              <li key={`${source.url || source.document_id}-${index}`}>
                {source.url ? (
                  <a
                    href={source.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-blue-400 hover:underline"
                  >
                    {source.title || source.url}
                    <ExternalLink size={10} />
                  </a>
                ) : (
                  <span className="text-gray-400">
                    {source.title || `Document ${source.document_id}`}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {conflicts.length > 0 && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-2">
          <p className="mb-1 flex items-center gap-1 text-xs font-medium text-amber-300">
            <AlertTriangle size={12} />
            Possible conflicting findings ({conflicts.length})
          </p>
          {conflicts.map((conflict, index) => (
            <p key={index} className="text-[11px] text-amber-100/80">
              {conflict.agents?.join(" vs ")}: "{conflict.left}" / "
              {conflict.right}"
            </p>
          ))}
        </div>
      )}

      {citationIssues.length > 0 && (
        <p className="text-[11px] text-amber-300">
          {citationIssues.length} citation issue(s) detected.
        </p>
      )}
    </div>
  );
}

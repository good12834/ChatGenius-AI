import { useState } from "react";
import { Check, Loader2, ShieldQuestion, X } from "lucide-react";

import { resolveApproval } from "../../services/approvalService";

function formatArguments(arguments_) {
  try {
    const text = JSON.stringify(arguments_, null, 2);
    return text.length > 600 ? `${text.slice(0, 597)}…` : text;
  } catch {
    return String(arguments_);
  }
}

export default function AgentApprovalCard({ approval }) {
  const [decision, setDecision] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  if (!approval?.approval_id) return null;

  const resolve = async (choice) => {
    if (submitting || decision) return;
    setSubmitting(true);
    setError("");
    try {
      await resolveApproval(approval.approval_id, choice);
      setDecision(choice);
    } catch (err) {
      setError(
        err.response?.data?.message ||
          "The approval could not be submitted."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="mt-3 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3">
      <p className="flex items-center gap-1.5 text-xs font-semibold text-amber-300">
        <ShieldQuestion size={14} />
        Approval required · {approval.tool_name}
      </p>

      <p className="mt-1 text-xs text-gray-400">
        This tool can make changes, so it only runs after you approve it.
        {approval.expires_in_seconds != null
          ? ` It expires in about ${approval.expires_in_seconds}s (expiry denies).`
          : ""}
      </p>

      <pre className="mt-2 max-h-40 overflow-auto rounded-lg bg-gray-950/70 p-2 text-[11px] text-gray-300">
        {formatArguments(approval.arguments)}
      </pre>

      {decision ? (
        <p
          className={`mt-2 text-xs ${
            decision === "approve" ? "text-emerald-400" : "text-red-400"
          }`}
        >
          {decision === "approve"
            ? "Approved. The agent is continuing…"
            : "Denied. The agent will continue without this tool."}
        </p>
      ) : (
        <div className="mt-2 flex gap-2">
          <button
            type="button"
            onClick={() => resolve("approve")}
            disabled={submitting}
            className="flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-40"
          >
            {submitting ? (
              <Loader2 size={12} className="animate-spin" />
            ) : (
              <Check size={12} />
            )}
            Approve
          </button>

          <button
            type="button"
            onClick={() => resolve("deny")}
            disabled={submitting}
            className="flex items-center gap-1 rounded-lg border border-red-500/40 px-2.5 py-1 text-xs text-red-300 hover:bg-red-500/10 disabled:opacity-40"
          >
            <X size={12} />
            Deny
          </button>
        </div>
      )}

      {error && (
        <p role="alert" className="mt-1 text-xs text-red-400">
          {error}
        </p>
      )}
    </div>
  );
}

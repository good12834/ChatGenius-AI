import { useState } from "react";
import { Check, Loader2, ShieldQuestion, X } from "lucide-react";

import { resolveApproval } from "../../services/approvalService";

export default function AgentApprovalModal({ approval, onClose, onResolved }) {
  const [resolved, setResolved] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  if (!approval) return null;

  const resolve = async (decision) => {
    if (submitting || resolved) return;
    setSubmitting(true);
    setError("");
    try {
      await resolveApproval(approval.approval_id, decision);
      setResolved(decision);
      onResolved?.(approval.approval_id, decision);
    } catch (err) {
      setError(
        err.response?.data?.message || "The approval could not be submitted."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
      role="dialog"
      aria-modal="true"
      aria-label="Agent approval"
    >
      <div className="w-full max-w-lg rounded-2xl border border-gray-700 bg-gray-900 p-5 text-white shadow-2xl">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-base font-semibold">
            <ShieldQuestion size={18} className="text-amber-400" />
            Approval required
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close approval"
            className="rounded-lg p-1.5 text-gray-400 hover:bg-gray-800 hover:text-white"
          >
            <X size={16} />
          </button>
        </div>

        <p className="text-sm text-gray-300">
          The agent wants to run{" "}
          <span className="font-semibold text-amber-300">
            {approval.tool_name}
          </span>
          . This action can make changes.
        </p>

        <pre className="mt-3 max-h-48 overflow-auto rounded-xl bg-gray-950 p-3 text-xs text-gray-300">
          {JSON.stringify(approval.arguments || {}, null, 2)}
        </pre>

        {approval.expires_in_seconds != null && (
          <p className="mt-2 text-xs text-gray-500">
            Expires in about {approval.expires_in_seconds}s. Expiry denies the
            action.
          </p>
        )}

        {resolved ? (
          <p
            className={`mt-4 text-sm ${
              resolved === "approve" ? "text-emerald-400" : "text-red-400"
            }`}
          >
            {resolved === "approve"
              ? "Approved. The agent is continuing…"
              : "Denied. The agent will continue without this tool."}
          </p>
        ) : (
          <div className="mt-4 flex gap-2">
            <button
              type="button"
              onClick={() => resolve("approve")}
              disabled={submitting}
              className="flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-40"
            >
              {submitting ? (
                <Loader2 size={14} className="animate-spin" />
              ) : (
                <Check size={14} />
              )}
              Approve
            </button>
            <button
              type="button"
              onClick={() => resolve("deny")}
              disabled={submitting}
              className="flex items-center gap-1.5 rounded-lg border border-red-500/40 px-3 py-2 text-sm text-red-300 hover:bg-red-500/10 disabled:opacity-40"
            >
              <X size={14} />
              Deny
            </button>
          </div>
        )}

        {error && (
          <p role="alert" className="mt-2 text-xs text-red-400">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}

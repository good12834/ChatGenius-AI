import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  FileCode2,
  Loader2,
  RotateCcw,
  ShieldCheck,
} from "lucide-react";

import AgentStatusBadge from "../components/agents/AgentStatusBadge";
import PatchDiffViewer from "../components/patches/PatchDiffViewer";
import {
  applyPatchProposal,
  getPatchProposal,
  rollbackPatchProposal,
} from "../services/patchService";

export default function PatchReviewPage() {
  const { proposalId } = useParams();

  const [proposal, setProposal] = useState(null);
  const [loading, setLoading] = useState(true);
  const [action, setAction] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [confirmApply, setConfirmApply] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let active = true;

    getPatchProposal(proposalId)
      .then((data) => {
        if (active) setProposal(data.proposal);
      })
      .catch((err) => {
        if (!active) return;
        setProposal(null);
        setError(
          err.response?.status === 404
            ? "This patch proposal was not found, expired, or belongs to another user."
            : err.response?.data?.message ||
              "Could not load the patch proposal."
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [proposalId, reloadKey]);

  const reload = () => setReloadKey((value) => value + 1);

  const apply = async () => {
    setAction("apply");
    setError("");
    setNotice("");
    try {
      const data = await applyPatchProposal(proposalId);
      setNotice(
        `Applied ${data.applied?.length || 0} file(s). You can roll back while the proposal is open.`
      );
      setConfirmApply(false);
        reload();
    } catch (err) {
      setError(
        err.response?.data?.message || "The patch could not be applied."
      );
    } finally {
      setAction("");
    }
  };

  const rollback = async () => {
    setAction("rollback");
    setError("");
    setNotice("");
    try {
      const data = await rollbackPatchProposal(proposalId);
      setNotice(`Rolled back (${data.restored} file(s) restored).`);
        reload();
    } catch (err) {
      setError(
        err.response?.data?.message || "The patch could not be rolled back."
      );
    } finally {
      setAction("");
    }
  };

  const status = proposal?.status || "pending";

  return (
    <main className="min-h-screen bg-gray-950 px-4 py-8 text-white">
      <div className="mx-auto max-w-4xl space-y-5">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="flex items-center gap-2 text-2xl font-bold">
              <FileCode2 size={22} className="text-violet-400" />
              Patch Review
            </h1>
            <p className="mt-1 text-sm text-gray-400">
              Review the diff before anything touches the project.
            </p>
          </div>

          <Link
            to="/agents"
            className="flex items-center gap-1.5 rounded-xl border border-gray-700 px-3 py-2 text-sm text-gray-300 hover:bg-gray-900"
          >
            <ArrowLeft size={15} />
            Back
          </Link>
        </header>

        {notice && (
          <p className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm text-emerald-300">
            {notice}
          </p>
        )}

        {error && (
          <p
            role="alert"
            className="rounded-xl border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-300"
          >
            {error}
          </p>
        )}

        {loading && (
          <p className="flex items-center gap-2 text-sm text-gray-400">
            <Loader2 size={14} className="animate-spin" />
            Loading proposal…
          </p>
        )}

        {proposal && !loading && (
          <>
            <section className="rounded-2xl border border-gray-700 bg-gray-900 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-white">
                  {proposal.proposal_id}
                  <AgentStatusBadge status={status} className="ml-2" />
                </h2>
                <span className="text-xs text-gray-500">
                  {proposal.file_count} file(s) changed
                </span>
              </div>

              <div className="mt-3 flex flex-wrap gap-1.5">
                {(proposal.files || []).map((file) => (
                  <span
                    key={file.path}
                    className="rounded-lg bg-gray-800 px-2 py-1 font-mono text-[11px] text-gray-300"
                  >
                    {file.path}
                    <span className="ml-1 text-gray-500">
                      ({file.operation})
                    </span>
                  </span>
                ))}
              </div>

              <div className="mt-3 space-y-1 text-xs text-gray-500">
                <p className="flex items-center gap-1.5">
                  <ShieldCheck size={12} className="text-emerald-400" />
                  Validation passed when the proposal was created (paths,
                  protected files, conflicts).
                </p>
                <p>
                  Only the proposal owner can apply or roll it back; the API
                  enforces this and re-validates files at apply time.
                </p>
              </div>

              <div className="mt-3 grid gap-2 text-xs sm:grid-cols-3">
                {[
                  ["Validation", proposal.validation?.status],
                  ["Tests", proposal.checks?.tests?.status],
                  ["Lint", proposal.checks?.lint?.status],
                ].map(([label, value]) => {
                  const status = value || "not_run";
                  const tone =
                    status === "passed"
                      ? "text-emerald-300"
                      : status === "failed" || status === "error"
                        ? "text-red-300"
                        : "text-amber-300";
                  return (
                    <div
                      key={label}
                      className="rounded-lg bg-gray-800 px-2.5 py-1.5"
                    >
                      <p className="text-gray-500">{label}</p>
                      <p className={`capitalize ${tone}`}>
                        {status.replaceAll("_", " ")}
                      </p>
                    </div>
                  );
                })}
              </div>

              {proposal.checks?.status === "not_run" && (
                <p className="mt-2 text-[11px] text-amber-300">
                  Checks were not executed for this proposal, so it is not
                  fully verified.
                </p>
              )}

              {proposal.checks?.tests?.output && (
                <pre className="mt-2 max-h-40 overflow-auto rounded-lg bg-gray-950 p-2 text-[11px] text-gray-400">
                  {proposal.checks.tests.output}
                </pre>
              )}
            </section>

            <section className="rounded-2xl border border-gray-700 bg-gray-900 p-4">
              <h3 className="mb-3 text-sm font-semibold text-white">Diff</h3>
              <PatchDiffViewer diff={proposal.diff} />
            </section>

            <section className="flex flex-wrap items-center gap-2">
              {status === "pending" && (
                <>
                  <button
                    type="button"
                    onClick={() => setConfirmApply(true)}
                    disabled={Boolean(action)}
                    className="flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-40"
                  >
                    <CheckCircle2 size={15} />
                    Approve and apply
                  </button>
                  <button
                    type="button"
                    onClick={() => setProposal(null)}
                    disabled={Boolean(action)}
                    className="rounded-xl border border-gray-700 px-4 py-2 text-sm text-gray-300 hover:bg-gray-900 disabled:opacity-40"
                  >
                    Reject
                  </button>
                </>
              )}

              {status === "applied" && (
                <button
                  type="button"
                  onClick={rollback}
                  disabled={Boolean(action)}
                  className="flex items-center gap-1.5 rounded-xl border border-amber-500/40 px-4 py-2 text-sm text-amber-300 hover:bg-amber-500/10 disabled:opacity-40"
                >
                  {action === "rollback" ? (
                    <Loader2 size={15} className="animate-spin" />
                  ) : (
                    <RotateCcw size={15} />
                  )}
                  Rollback
                </button>
              )}

              {status === "rolled_back" && (
                <p className="flex items-center gap-1.5 text-sm text-gray-400">
                  <AlertTriangle size={14} className="text-amber-400" />
                  This proposal was rolled back and cannot be re-applied.
                </p>
              )}
            </section>

            {confirmApply && (
              <div
                role="dialog"
                aria-modal="true"
                aria-label="Confirm patch application"
                className="rounded-2xl border border-amber-500/40 bg-amber-500/10 p-4"
              >
                <p className="text-sm text-amber-100">
                  Apply this patch to the real project? The files listed above
                  will be modified.
                </p>
                <div className="mt-3 flex gap-2">
                  <button
                    type="button"
                    onClick={apply}
                    disabled={action === "apply"}
                    className="flex items-center gap-1.5 rounded-xl bg-amber-500 px-3 py-1.5 text-sm font-medium text-gray-950 hover:bg-amber-400 disabled:opacity-40"
                  >
                    {action === "apply" ? (
                      <Loader2 size={14} className="animate-spin" />
                    ) : (
                      <CheckCircle2 size={14} />
                    )}
                    Yes, apply
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmApply(false)}
                    disabled={action === "apply"}
                    className="rounded-xl border border-gray-600 px-3 py-1.5 text-sm text-gray-300 hover:bg-gray-800 disabled:opacity-40"
                  >
                    Keep reviewing
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </main>
  );
}

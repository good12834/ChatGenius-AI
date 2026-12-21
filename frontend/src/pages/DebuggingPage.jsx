import { useState } from "react";
import {
  AlertTriangle,
  Bug,
  CheckCircle2,
  ChevronRight,
  Loader2,
  Play,
  RotateCcw,
  Search,
  ShieldCheck,
  Terminal,
  Wrench,
} from "lucide-react";

import AgentStatusBadge from "../components/agents/AgentStatusBadge";
import PatchDiffViewer from "../components/patches/PatchDiffViewer";
import {
  analyzeError,
  approveRepair,
  createDebuggingPlan,
  executeRepair,
  prepareRepair,
  reproduceError,
  verifyRepair,
} from "../services/debuggingService";

const PATCH_TEMPLATE = JSON.stringify(
  [
    {
      path: "app/example.py",
      operation: "update",
      content: "# replacement content\n",
    },
  ],
  null,
  2
);

function Section({ icon: Icon, title, children, tone = "violet" }) {
  const tones = {
    violet: "text-violet-400",
    blue: "text-blue-400",
    amber: "text-amber-400",
    emerald: "text-emerald-400",
  };
  return (
    <section className="rounded-2xl border border-gray-700 bg-gray-900 p-4">
      <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-white">
        <Icon size={15} className={tones[tone] || tones.violet} />
        {title}
      </h2>
      {children}
    </section>
  );
}

function ActionButton({
  children,
  onClick,
  busy = false,
  disabled = false,
  tone = "violet",
}) {
  const tones = {
    violet: "bg-violet-600 hover:bg-violet-500",
    emerald: "bg-emerald-600 hover:bg-emerald-500",
    amber: "border border-amber-500/40 text-amber-300 hover:bg-amber-500/10",
  };
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={busy || disabled}
      className={`flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-white disabled:opacity-40 ${
        tones[tone] || tones.violet
      }`}
    >
      {busy && <Loader2 size={12} className="animate-spin" />}
      {children}
    </button>
  );
}

export default function DebuggingPage() {
  const [errorText, setErrorText] = useState("");
  const [diagnosis, setDiagnosis] = useState(null);
  const [analysis, setAnalysis] = useState(null);
  const [reproduction, setReproduction] = useState(null);
  const [plan, setPlan] = useState(null);
  const [planId, setPlanId] = useState(null);
  const [patchesText, setPatchesText] = useState(PATCH_TEMPLATE);
  const [proposal, setProposal] = useState(null);
  const [execution, setExecution] = useState(null);
  const [verification, setVerification] = useState(null);
  const [testFiles, setTestFiles] = useState("");
  const [includeFullSuite, setIncludeFullSuite] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const run = async (label, action) => {
    setBusy(label);
    setError("");
    try {
      await action();
    } catch (err) {
      setError(
        err.response?.data?.message || err.message || "The request failed."
      );
    } finally {
      setBusy("");
    }
  };

  const analyze = () =>
    run("analyze", async () => {
      const data = await analyzeError(errorText.trim());
      setDiagnosis(data.error);
      setAnalysis(data.analysis);
      setReproduction(null);
      setPlan(null);
      setPlanId(null);
      setProposal(null);
      setExecution(null);
      setVerification(null);
    });

  const reproduce = () =>
    run("reproduce", async () => {
      const data = await reproduceError(errorText.trim());
      setReproduction(data.reproduction);
    });

  const generatePlan = () =>
    run("plan", async () => {
      const data = await createDebuggingPlan(errorText.trim(), true);
      setPlan(data.plan);
      setPlanId(data.plan_id);
    });

  const prepare = () =>
    run("prepare", async () => {
      let patches;
      try {
        patches = JSON.parse(patchesText);
      } catch {
        throw new Error("The patch JSON is invalid.");
      }
      const data = await prepareRepair(planId, {
        patches,
        approvedPaths: plan?.strategies?.[0]?.affected_files || [],
      });
      setProposal(data.proposal);
      setExecution(null);
    });

  const approve = () =>
    run("approve", async () => {
      await approveRepair(planId, proposal.proposal_id);
      setExecution({
        status: "approved",
        approved_paths: plan?.strategies?.[0]?.affected_files,
      });
    });

  const execute = () =>
    run("execute", async () => {
      const data = await executeRepair(planId);
      setExecution(data.execution);
    });

  const verify = () =>
    run("verify", async () => {
      const files = testFiles
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean);
      const data = await verifyRepair(planId, {
        errorText,
        proposalId: proposal?.proposal_id,
        testFiles: files,
        includeFullSuite,
      });
      setVerification(data.verification);
    });

  const canAnalyze = errorText.trim().length > 0;

  return (
    <main className="min-h-screen bg-gray-950 px-4 py-8 text-white">
      <div className="mx-auto max-w-4xl space-y-5">
        <header>
          <h1 className="flex items-center gap-2 text-2xl font-bold">
            <Bug size={22} className="text-violet-400" />
            Debugging Workspace
          </h1>
          <p className="mt-1 text-sm text-gray-400">
            Diagnose, reproduce, plan, approve, repair and verify in one flow.
          </p>
        </header>

        {error && (
          <p
            role="alert"
            className="rounded-xl border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-300"
          >
            {error}
          </p>
        )}

        <Section icon={Terminal} title="Error input">
          <textarea
            value={errorText}
            onChange={(event) => setErrorText(event.target.value)}
            rows={7}
            placeholder="Paste a traceback, stack trace or error message…"
            className="w-full resize-y rounded-xl border border-gray-700 bg-gray-950 p-3 font-mono text-xs text-gray-200 outline-none focus:border-violet-500"
          />
          <div className="mt-2 flex flex-wrap gap-2">
            <ActionButton onClick={analyze} busy={busy === "analyze"} disabled={!canAnalyze}>
              <Search size={12} />
              Analyze
            </ActionButton>
            <ActionButton
              onClick={reproduce}
              busy={busy === "reproduce"}
              disabled={!canAnalyze || !analysis}
              tone="amber"
            >
              <Play size={12} />
              Reproduce
            </ActionButton>
            <ActionButton
              onClick={generatePlan}
              busy={busy === "plan"}
              disabled={!canAnalyze || !analysis}
            >
              <Wrench size={12} />
              Generate debugging plan
            </ActionButton>
          </div>
        </Section>

        {diagnosis && (
          <Section icon={AlertTriangle} title="Error diagnosis" tone="amber">
            <div className="flex flex-wrap items-center gap-2 text-xs text-gray-400">
              <AgentStatusBadge status={diagnosis.language} />
              <span className="font-mono text-sm text-gray-200">
                {diagnosis.error_type}
              </span>
              {diagnosis.component && (
                <span className="rounded bg-gray-800 px-1.5 py-0.5">
                  component &lt;{diagnosis.component}&gt;
                </span>
              )}
            </div>
            <p className="mt-1 text-sm text-gray-300">{diagnosis.message}</p>

            {diagnosis.frames?.length > 0 && (
              <ol className="mt-3 space-y-1">
                {diagnosis.frames.slice(0, 10).map((frame, index) => (
                  <li
                    key={index}
                    className={`flex gap-2 rounded-lg px-2 py-1 font-mono text-[11px] ${
                      frame.internal
                        ? "text-gray-600"
                        : "bg-gray-950/60 text-gray-300"
                    }`}
                  >
                    <ChevronRight size={11} className="mt-0.5 shrink-0" />
                    <span className="break-all">
                      {frame.file}
                      {frame.line ? `:${frame.line}` : ""}
                      {frame.function ? ` · ${frame.function}` : ""}
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </Section>
        )}

        {analysis && (
          <Section icon={ShieldCheck} title="Root-cause analysis">
            <div className="flex flex-wrap gap-2 text-xs">
              <AgentStatusBadge status={analysis.severity} />
              <span className="text-gray-400">{analysis.framework}</span>
              <span className="text-gray-500">· {analysis.category}</span>
            </div>

            <div className="mt-3 space-y-2">
              {(analysis.root_causes || []).map((cause, index) => (
                <div
                  key={index}
                  className="rounded-xl border border-gray-700 bg-gray-950/50 p-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-sm text-gray-200">{cause.description}</p>
                    <AgentStatusBadge status={cause.status} />
                  </div>
                  <p className="mt-1 text-[11px] text-gray-500">
                    confidence {Math.round((cause.confidence || 0) * 100)}%
                    {cause.file ? ` · ${cause.file}` : ""}
                    {cause.line ? `:${cause.line}` : ""}
                  </p>
                  <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-gray-400">
                    {(cause.evidence || []).map((item, itemIndex) => (
                      <li key={itemIndex}>{item}</li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>

            {analysis.recommended_next_step && (
              <p className="mt-3 text-xs text-violet-300">
                Next: {analysis.recommended_next_step}
              </p>
            )}
          </Section>
        )}

        {reproduction && (
          <Section icon={RotateCcw} title="Reproduction" tone="blue">
            <div className="flex flex-wrap items-center gap-2 text-xs text-gray-400">
              <AgentStatusBadge status={reproduction.status} />
              <span>
                original error matched:{" "}
                {String(reproduction.original_error_matched)}
              </span>
              {reproduction.execution?.test_files?.length > 0 && (
                <span className="font-mono text-[11px]">
                  {reproduction.execution.test_files.join(", ")}
                </span>
              )}
            </div>
            <p className="mt-1 text-xs text-gray-500">{reproduction.reason}</p>
            {reproduction.evidence?.output_excerpt && (
              <pre className="mt-2 max-h-48 overflow-auto rounded-xl bg-gray-950 p-2 text-[11px] text-gray-400">
                {reproduction.evidence.output_excerpt}
              </pre>
            )}
          </Section>
        )}

        {plan && (
          <Section icon={Wrench} title="Debugging plan">
            <div className="flex flex-wrap items-center gap-2 text-xs text-gray-400">
              <AgentStatusBadge status={plan.status} />
              <span>plan #{planId}</span>
              {plan.recommended_strategy && (
                <span className="text-violet-300">
                  recommended: {plan.recommended_strategy}
                </span>
              )}
            </div>

            <div className="mt-3 space-y-3">
              {(plan.strategies || []).map((strategy, index) => (
                <div
                  key={index}
                  className="rounded-xl border border-gray-700 p-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-sm font-medium text-gray-200">
                      {strategy.title}
                    </p>
                    <div className="flex items-center gap-2">
                      <AgentStatusBadge status={strategy.risk} />
                      <span className="text-[11px] text-gray-500">
                        {Math.round((strategy.confidence || 0) * 100)}%
                      </span>
                    </div>
                  </div>

                  <ol className="mt-2 space-y-1">
                    {(strategy.steps || []).map((step) => (
                      <li
                        key={step.order}
                        className="flex flex-wrap items-center gap-2 text-xs text-gray-300"
                      >
                        <span className="flex h-5 w-5 items-center justify-center rounded-full bg-gray-800 text-[10px]">
                          {step.order}
                        </span>
                        {step.action}
                        {step.requires_approval ? (
                          <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-300">
                            approval
                          </span>
                        ) : (
                          <span className="rounded bg-gray-800 px-1.5 py-0.5 text-[10px] text-gray-400">
                            read-only
                          </span>
                        )}
                      </li>
                    ))}
                  </ol>

                  {strategy.verification?.length > 0 && (
                    <ul className="mt-2 list-disc space-y-0.5 pl-4 text-[11px] text-gray-500">
                      {strategy.verification.map((item, itemIndex) => (
                        <li key={itemIndex}>{item}</li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </div>
          </Section>
        )}

        {planId && (
          <Section icon={CheckCircle2} title="Repair: prepare → approve → execute">
            <label
              htmlFor="patch-json"
              className="text-xs text-gray-400"
            >
              Structured patch set (JSON)
            </label>
            <textarea
              id="patch-json"
              value={patchesText}
              onChange={(event) => setPatchesText(event.target.value)}
              rows={8}
              className="mt-1 w-full rounded-xl border border-gray-700 bg-gray-950 p-2 font-mono text-[11px] text-gray-300 outline-none focus:border-violet-500"
            />

            <div className="mt-2 flex flex-wrap gap-2">
              <ActionButton onClick={prepare} busy={busy === "prepare"}>
                Prepare patch
              </ActionButton>
              <ActionButton
                onClick={approve}
                busy={busy === "approve"}
                disabled={!proposal || Boolean(execution)}
                tone="amber"
              >
                Approve repair
              </ActionButton>
              <ActionButton
                onClick={execute}
                busy={busy === "execute"}
                disabled={!execution || execution.status !== "approved"}
                tone="emerald"
              >
                Execute repair
              </ActionButton>
            </div>

            {proposal && (
              <div className="mt-3 space-y-2">
                <p className="font-mono text-[11px] text-gray-500">
                  proposal {proposal.proposal_id} · {proposal.status}
                </p>
                <PatchDiffViewer diff={proposal.diff} />
              </div>
            )}

            {execution && (
              <p className="mt-2 flex items-center gap-2 text-xs text-gray-300">
                execution:
                <AgentStatusBadge status={execution.status} />
                {execution.applied?.length > 0 &&
                  `applied ${execution.applied.join(", ")}`}
                {execution.error && (
                  <span className="text-red-300">{execution.error}</span>
                )}
              </p>
            )}
          </Section>
        )}

        {planId && execution?.status === "success" && (
          <Section icon={ShieldCheck} title="Repair verification" tone="emerald">
            <div className="flex flex-wrap items-center gap-3 text-xs text-gray-400">
              <label className="flex items-center gap-1.5">
                Test files (comma separated)
                <input
                  value={testFiles}
                  onChange={(event) => setTestFiles(event.target.value)}
                  placeholder="tests/test_example.py"
                  className="rounded-lg border border-gray-700 bg-gray-950 px-2 py-1 text-xs text-gray-200"
                />
              </label>
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={includeFullSuite}
                  onChange={(event) =>
                    setIncludeFullSuite(event.target.checked)
                  }
                  className="accent-violet-500"
                />
                Full regression
              </label>
              <ActionButton
                onClick={verify}
                busy={busy === "verify"}
                disabled={!testFiles.trim()}
                tone="emerald"
              >
                Verify repair
              </ActionButton>
            </div>

            {verification && (
              <div className="mt-3 space-y-2 text-xs text-gray-300">
                <div className="flex flex-wrap items-center gap-2">
                  <AgentStatusBadge status={verification.status} />
                  <span className="text-gray-500">{verification.reason}</span>
                </div>
                <div className="grid gap-2 sm:grid-cols-3">
                  {[
                    ["Targeted tests", verification.targeted?.status],
                    ["Regression", verification.regression?.status],
                    [
                      "Original error",
                      verification.original_error_after
                        ? "still present"
                        : "resolved",
                    ],
                  ].map(([label, value]) => (
                    <div
                      key={label}
                      className="rounded-lg bg-gray-800 px-2.5 py-1.5"
                    >
                      <p className="text-gray-500">{label}</p>
                      <p className="capitalize text-gray-200">
                        {value || "not run"}
                      </p>
                    </div>
                  ))}
                </div>
                {verification.new_failures?.length > 0 && (
                  <p className="text-red-300">
                    New failures: {verification.new_failures.join(", ")}
                  </p>
                )}
              </div>
            )}
          </Section>
        )}
      </div>
    </main>
  );
}

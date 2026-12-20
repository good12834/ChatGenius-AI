import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Ban,
  Bot,
  Download,
  FileText,
  Loader2,
  Paperclip,
  Send,
  X,
} from "lucide-react";

import AgentApprovalModal from "./AgentApprovalModal";
import AgentResultCard from "./AgentResultCard";
import AgentSelector from "./AgentSelector";
import AgentStatusBadge from "./AgentStatusBadge";
import AgentTaskTimeline from "./AgentTaskTimeline";
import ConfirmDialog from "../common/ConfirmDialog";
import {
  cancelRunByTask,
  chatWithAgents,
  downloadReport,
  generateAgentReport,
  listAgents,
} from "../../services/agentService";
import { listPendingApprovals } from "../../services/approvalService";
import { createConversation } from "../../services/conversationApi";
import { getKnowledgeBases } from "../../services/knowledgeApi";
import { uploadFile } from "../../services/uploadApi";

export default function AgentExecutionPanel({ onRunCompleted }) {
  const [agents, setAgents] = useState([]);
  const [selected, setSelected] = useState([]);
  const [message, setMessage] = useState("");
  const [conversationId, setConversationId] = useState(null);
  const [loadingAgents, setLoadingAgents] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [response, setResponse] = useState(null);
  const [pendingApproval, setPendingApproval] = useState(null);
  const [reportEnabled, setReportEnabled] = useState(false);
  const [knowledgeBases, setKnowledgeBases] = useState([]);
  const [knowledgeBaseId, setKnowledgeBaseId] = useState("");
  const [downloading, setDownloading] = useState(false);
  const [file, setFile] = useState(null);
  const [fileId, setFileId] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [activeTaskId, setActiveTaskId] = useState(null);
  const [cancelRequested, setCancelRequested] = useState(false);
  const [confirmCancelOpen, setConfirmCancelOpen] = useState(false);
  const [partialResult, setPartialResult] = useState(null);

  useEffect(() => {
    let active = true;

    listAgents()
      .then((data) => {
        if (active) setAgents(data.agents || []);
      })
      .catch(() => {
        if (active) setError("Could not load agents.");
      })
      .finally(() => {
        if (active) setLoadingAgents(false);
      });

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!reportEnabled) return undefined;

    let active = true;
    getKnowledgeBases()
      .then((data) => {
        if (!active) return;
        const items = data.knowledge_bases || data.collections || data;
        setKnowledgeBases(Array.isArray(items) ? items : []);
      })
      .catch(() => {
        if (active) setKnowledgeBases([]);
      });

    return () => {
      active = false;
    };
  }, [reportEnabled]);

  // While a run is executing, surface any approval the backend is waiting on
  // (the run blocks in a worker thread until it is resolved).
  useEffect(() => {
    if (!running) return undefined;

    let active = true;
    const poll = () => {
      listPendingApprovals()
        .then((data) => {
          if (active) setPendingApproval((data.approvals || [])[0] || null);
        })
        .catch(() => {});
    };

    poll();
    const timer = setInterval(poll, 2000);

    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [running]);

  const download = async (report) => {
    if (!report?.id || downloading) return;
    setDownloading(true);
    setError("");
    try {
      const blob = await downloadReport(report.id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = report.file_name || "agent-report.pdf";
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(
        err.response?.data?.message ||
          "The report could not be downloaded."
      );
    } finally {
      setDownloading(false);
    }
  };

  const requestCancel = async () => {
    setConfirmCancelOpen(false);
    if (!activeTaskId) return;

    try {
      try {
        await cancelRunByTask(activeTaskId);
      } catch (err) {
        // The run may not be registered yet (the request just started).
        if (err.response?.status !== 404) throw err;
        await new Promise((resolve) => setTimeout(resolve, 600));
        await cancelRunByTask(activeTaskId);
      }
      setCancelRequested(true);
    } catch (err) {
      setError(
        err.response?.data?.message || "The run could not be cancelled."
      );
    }
  };

  const send = async (event) => {
    event?.preventDefault();

    const prompt = message.trim();
    if (!prompt || running) return;

    setRunning(true);
    setError("");
    setResponse(null);
    setPendingApproval(null);
    setPartialResult(null);

    try {
      let id = conversationId;
      if (!id) {
        const conversation = await createConversation(
          prompt.slice(0, 50)
        );
        id = conversation.id;
        setConversationId(id);
      }

      const clientTaskId =
        typeof crypto !== "undefined" && crypto.randomUUID
          ? crypto.randomUUID()
          : `task_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
      setActiveTaskId(clientTaskId);
      setCancelRequested(false);

      let attachedFileId = fileId;
      if (file && !attachedFileId) {
        setUploading(true);
        try {
          const uploaded = await uploadFile(file, id);
          attachedFileId = uploaded.id;
          setFileId(uploaded.id);
        } finally {
          setUploading(false);
        }
      }

      const data = reportEnabled
        ? await generateAgentReport({
            conversationId: id,
            message: prompt,
            agents: selected,
            knowledgeBaseId: knowledgeBaseId
              ? Number(knowledgeBaseId)
              : undefined,
            fileId: attachedFileId || undefined,
            taskId: clientTaskId,
            model: "auto",
          })
        : await chatWithAgents({
            conversationId: id,
            message: prompt,
            agents: selected,
            fileIds: attachedFileId ? [attachedFileId] : [],
            taskId: clientTaskId,
            model: "auto",
          });

      setResponse(data);
      onRunCompleted?.(data);
    } catch (err) {
      const failure = err.response?.data;
      if (failure?.answer) {
        // The run failed late (e.g. PDF generation) but kept its findings.
        setPartialResult(failure);
      }
      setError(
        failure?.message ||
          err.message ||
          "The multi-agent request failed."
      );
    } finally {
      setRunning(false);
      setActiveTaskId(null);
    }
  };

  return (
    <div className="space-y-5">
      {loadingAgents ? (
        <p className="flex items-center gap-2 text-sm text-gray-400">
          <Loader2 size={14} className="animate-spin" />
          Loading agents…
        </p>
      ) : (
        <AgentSelector
          agents={agents}
          selected={selected}
          onChange={setSelected}
          disabled={running}
        />
      )}

      <form onSubmit={send} className="space-y-2">
        <label
          htmlFor="agent-request"
          className="text-sm font-semibold text-white"
        >
          Request
        </label>
        <textarea
          id="agent-request"
          value={message}
          onChange={(event) => setMessage(event.target.value)}
          onKeyDown={(event) => {
            if (
              event.key === "Enter" &&
              !event.shiftKey &&
              !event.nativeEvent.isComposing
            ) {
              event.preventDefault();
              send(event);
            }
          }}
          rows={3}
          maxLength={50000}
          disabled={running}
          placeholder="Analyze this CSV, research the topic, compare the findings and write a report…"
          className="w-full resize-none rounded-xl border border-gray-700 bg-gray-900 p-3 text-sm text-white outline-none focus:border-violet-500 disabled:opacity-50"
        />

        <div className="flex flex-wrap items-center gap-3 text-xs text-gray-400">
          <label className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-gray-700 px-2.5 py-1.5 hover:bg-gray-900">
            <Paperclip size={12} />
            {file ? file.name : "Attach data file"}
            <input
              type="file"
              className="hidden"
              accept=".csv,.json,.xlsx,.pdf,.txt,.docx"
              disabled={running || uploading}
              onChange={(event) => {
                setFile(event.target.files?.[0] || null);
                setFileId(null);
              }}
            />
          </label>

          {file && (
            <button
              type="button"
              onClick={() => {
                setFile(null);
                setFileId(null);
              }}
              disabled={running}
              className="flex items-center gap-1 text-gray-500 hover:text-white disabled:opacity-40"
            >
              <X size={12} />
              Remove
            </button>
          )}

          {uploading && (
            <span className="flex items-center gap-1">
              <Loader2 size={11} className="animate-spin" />
              Uploading…
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-4 text-xs text-gray-400">
          <label className="flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={reportEnabled}
              onChange={(event) => setReportEnabled(event.target.checked)}
              disabled={running}
              className="accent-violet-500"
            />
            <FileText size={12} />
            Generate a PDF report
          </label>

          {reportEnabled && (
            <label className="flex items-center gap-1.5">
              Knowledge base
              <select
                value={knowledgeBaseId}
                onChange={(event) => setKnowledgeBaseId(event.target.value)}
                disabled={running}
                className="rounded-lg border border-gray-700 bg-gray-900 px-2 py-1 text-xs text-white"
              >
                <option value="">
                  None (skip knowledge comparison)
                </option>
                {knowledgeBases.map((knowledgeBase) => (
                  <option key={knowledgeBase.id} value={knowledgeBase.id}>
                    {knowledgeBase.name}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>

        <div className="flex items-center justify-between">
          <p className="text-xs text-gray-500">
            {selected.length
              ? `Manual agents: ${selected.join(", ")}`
              : "The supervisor chooses the agents."}
          </p>
          <button
            type="submit"
            disabled={running || uploading || !message.trim()}
            className="flex items-center gap-1.5 rounded-xl bg-violet-600 px-4 py-2 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-40"
          >
            {running ? (
              <Loader2 size={14} className="animate-spin" />
            ) : (
              <Send size={14} />
            )}
            {running ? "Agents working…" : "Run agents"}
          </button>
        </div>
      </form>

      {error && (
        <p
          role="alert"
          className="rounded-xl border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-300"
        >
          {error}
        </p>
      )}

      {running && (
        <div className="flex flex-wrap items-center gap-3 text-sm text-violet-300">
          <span className="flex items-center gap-2">
            <Bot size={15} className="animate-bounce" />
            The agents are working…
          </span>

          {cancelRequested ? (
            <span className="text-xs text-amber-300">
              Cancel requested…
            </span>
          ) : (
            <button
              type="button"
              onClick={() => setConfirmCancelOpen(true)}
              className="flex items-center gap-1 rounded-lg border border-red-500/40 px-2.5 py-1 text-xs text-red-300 hover:bg-red-500/10"
            >
              <Ban size={12} />
              Cancel run
            </button>
          )}
        </div>
      )}

      {partialResult && (
        <div className="space-y-3 rounded-2xl border border-red-500/30 bg-red-500/5 p-4">
          <p className="flex items-center gap-1.5 text-sm text-red-300">
            <AlertTriangle size={14} />
            {partialResult.message ||
              "The workflow failed after the agents finished."}
          </p>
          <p className="whitespace-pre-wrap text-sm text-gray-200">
            {partialResult.answer}
          </p>
          <p className="text-xs text-gray-500">
            The agent findings above were kept. Retrying re-runs the request.
          </p>
          <button
            type="button"
            onClick={() => send()}
            className="rounded-xl border border-gray-600 px-3 py-1.5 text-xs text-gray-200 hover:bg-gray-800"
          >
            Retry
          </button>
        </div>
      )}

      {response && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2 text-xs text-gray-400">
            <AgentStatusBadge
              status={response.cancelled ? "cancelled" : response.completeness}
            />
            <span>Run #{response.run_id}</span>
            <span>· {response.agents?.join(", ") || "no agents"}</span>
          </div>

          <AgentResultCard
            result={response}
            completeness={response.completeness}
          />

          {response.knowledge_comparison && (
            <p className="text-xs text-gray-500">
              Knowledge comparison: {response.knowledge_comparison}
            </p>
          )}

          {response.report && (
            <button
              type="button"
              onClick={() => download(response.report)}
              disabled={downloading}
              className="flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-40"
            >
              {downloading ? (
                <Loader2 size={14} className="animate-spin" />
              ) : (
                <Download size={14} />
              )}
              Download PDF report (
              {Math.round((response.report.size_bytes || 0) / 1024)} KB)
            </button>
          )}

          <div className="rounded-2xl border border-gray-700 bg-gray-900 p-4">
            <h3 className="mb-3 text-sm font-semibold text-white">
              Task timeline
            </h3>
            <AgentTaskTimeline steps={response.steps || []} />
          </div>
        </div>
      )}

      {pendingApproval && (
        <AgentApprovalModal
          approval={pendingApproval}
          onClose={() => setPendingApproval(null)}
          onResolved={() => setPendingApproval(null)}
        />
      )}

      <ConfirmDialog
        open={confirmCancelOpen}
        title="Cancel this run?"
        message="Pending tasks stop and running agents are cancelled. Partial results are kept."
        confirmLabel="Yes, cancel"
        danger
        onConfirm={requestCancel}
        onCancel={() => setConfirmCancelOpen(false)}
      />
    </div>
  );
}
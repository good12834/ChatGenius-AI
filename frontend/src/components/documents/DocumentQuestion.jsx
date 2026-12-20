import { useState } from "react";
import { Loader2, Sparkles } from "lucide-react";
import { askAboutFiles } from "../../services/fileIntelligenceService";
import DocumentSources from "./DocumentSources";

export default function DocumentQuestion({
  conversationId = null,
  attachmentIds = [],
}) {
  const [question, setQuestion] = useState("");
  const [provider, setProvider] = useState("local");
  const [answer, setAnswer] = useState("");
  const [usedProvider, setUsedProvider] = useState("");
  const [sources, setSources] = useState([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleAsk = async () => {
    if (!question.trim() || !attachmentIds.length || loading) return;
    setLoading(true);
    setAnswer("");
    setUsedProvider("");
    setSources([]);
    setError("");

    try {
      const payload = {
        attachment_ids: attachmentIds,
        question: question.trim(),
        provider,
      };
      if (conversationId != null) {
        payload.conversation_id = conversationId;
      }

      const result = await askAboutFiles(payload);
      setAnswer(result.answer || "");
      setUsedProvider(result.provider || provider);
      setSources(result.sources || []);
    } catch (err) {
      setError(
        err.response?.data?.message || "Unable to analyze your documents."
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs text-slate-500">
          {attachmentIds.length} file{attachmentIds.length === 1 ? "" : "s"}{" "}
          selected
        </span>
        <select
          value={provider}
          onChange={(e) => setProvider(e.target.value)}
          aria-label="AI provider"
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
        >
          <option value="local">Local (Ollama)</option>
          <option value="cloud">Cloud (Gemini Flash)</option>
          <option value="auto">Auto (Local + Fallback)</option>
        </select>
      </div>

      <textarea
        rows={3}
        value={question}
        onChange={(e) => setQuestion(e.target.value)}
        placeholder="Ask anything about your selected documents or images (e.g. compare two files, summarize, or describe an image)..."
        className="w-full rounded-xl border border-slate-200 bg-white p-3 text-sm focus:border-blue-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900"
      />

      <button
        type="button"
        onClick={handleAsk}
        disabled={loading || !question.trim() || !attachmentIds.length}
        className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-5 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
      >
        {loading ? (
          <Loader2 size={15} className="animate-spin" />
        ) : (
          <Sparkles size={15} />
        )}
        {loading ? "Analyzing..." : "Ask AI"}
      </button>

      {error && (
        <div
          role="alert"
          className="rounded-xl bg-red-100 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-200"
        >
          {error}
        </div>
      )}

      {answer && (
        <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-900">
          <div className="mb-2 flex items-center justify-between">
            <h3 className="text-sm font-semibold">AI Answer</h3>
            {usedProvider && (
              <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] uppercase text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                {usedProvider}
              </span>
            )}
          </div>
          <p className="whitespace-pre-wrap text-sm leading-relaxed">
            {answer}
          </p>
          <DocumentSources sources={sources} />
        </div>
      )}
    </div>
  );
}

import { useState } from "react";
import { FileText, Send, LoaderCircle, X } from "lucide-react";
import { askDocument, processDocument } from "../../services/documentApi";

export default function DocumentChat({
  uploadedFile,
  conversationId,
  model,
  onClose,
  onProcessed,
}) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState(null);
  const [sources, setSources] = useState([]);
  const [loading, setLoading] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [status, setStatus] = useState(uploadedFile.status || "uploaded");
  const [error, setError] = useState("");

  const handleProcess = async () => {
    try {
      setProcessing(true);
      setError("");
      const result = await processDocument(uploadedFile.id);
      setStatus(result.status || "ready");
      onProcessed?.(result.file);
    } catch (err) {
      setError(
        err.response?.data?.message || "Document processing failed."
      );
    } finally {
      setProcessing(false);
    }
  };

  const handleAsk = async (event) => {
    event.preventDefault();

    if (!question.trim() || !conversationId || loading) return;

    try {
      setLoading(true);
      setError("");
      setAnswer(null);
      setSources([]);

      const result = await askDocument({
        fileId: uploadedFile.id,
        conversationId,
        question,
        model,
      });

      setAnswer(result.answer);
      setSources(result.sources || []);
      setQuestion("");
    } catch (err) {
      setError(
        err.response?.data?.message || "Could not get an answer."
      );
    } finally {
      setLoading(false);
    }
  };

  const isReady = status === "ready";

  return (
    <div className="mx-4 mb-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-700 dark:bg-slate-900">
      <div className="flex items-center gap-3">
        <div className="rounded-xl bg-blue-100 p-2.5 text-blue-700 dark:bg-blue-900 dark:text-blue-200">
          <FileText size={22} />
        </div>

        <div className="min-w-0 flex-1">
          <h3 className="truncate text-sm font-semibold">
            {uploadedFile.original_filename}
          </h3>
          <p className="text-xs text-slate-500">
            Document status: {status}
          </p>
        </div>

        {onClose && (
          <button
            type="button"
            onClick={onClose}
            title="Close document chat"
            aria-label="Close document chat"
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            <X size={16} />
          </button>
        )}
      </div>

      {!isReady && (
        <button
          type="button"
          onClick={handleProcess}
          disabled={processing || status === "processing"}
          className="mt-3 flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          {processing || status === "processing" ? (
            <>
              <LoaderCircle size={15} className="animate-spin" />
              Processing...
            </>
          ) : (
            "Process document"
          )}
        </button>
      )}

      {isReady && (
        <form onSubmit={handleAsk} className="mt-3 flex gap-2">
          <input
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="Ask a question about this document..."
            className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-transparent px-3 py-2 text-sm outline-none focus:border-blue-500 dark:border-slate-700"
          />
          <button
            type="submit"
            disabled={loading || !question.trim()}
            className="flex items-center rounded-lg bg-blue-600 px-4 text-white hover:bg-blue-700 disabled:opacity-50"
            aria-label="Ask document question"
          >
            {loading ? (
              <LoaderCircle size={17} className="animate-spin" />
            ) : (
              <Send size={17} />
            )}
          </button>
        </form>
      )}

      {error && (
        <p role="alert" className="mt-2 text-sm text-red-600">
          {error}
        </p>
      )}

      {answer && (
        <div className="mt-3 space-y-3 rounded-xl bg-slate-50 p-4 dark:bg-slate-800">
          <h4 className="text-sm font-semibold">AI Answer</h4>
          <p className="whitespace-pre-wrap text-sm leading-6">{answer}</p>

          {sources.length > 0 && (
            <div className="border-t border-slate-200 pt-3 dark:border-slate-700">
              <h5 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
                Sources
              </h5>
              {sources.map((source, index) => (
                <div
                  key={`${source.chunk_index}-${index}`}
                  className="text-xs text-slate-500"
                >
                  {source.filename}
                  {source.page_number ? ` — Page ${source.page_number}` : ""}
                  {typeof source.relevance === "number"
                    ? ` · relevance ${source.relevance.toFixed(2)}`
                    : ""}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

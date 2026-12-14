import { useState } from "react";
import { Bot, RefreshCw, AlertCircle } from "lucide-react";

import { askGraphQuestion } from "../../services/knowledgeGraphApi";

export default function GraphReasoningPanel({ knowledgeBaseId }) {
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const handleAsk = async (event) => {
    event.preventDefault();

    if (!question.trim()) return;

    try {
      setLoading(true);
      setError("");
      setResult(null);

      const response = await askGraphQuestion(
        knowledgeBaseId,
        question.trim()
      );

      setResult(response.data);
    } catch (err) {
      setError(
        err.response?.data?.message ||
          "Could not answer your question."
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-5">
      <form onSubmit={handleAsk} className="space-y-3">
        <textarea
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          rows={3}
          maxLength={5000}
          placeholder="Ask a question that connects information across documents..."
          className="w-full rounded-xl border border-slate-300 bg-white p-4 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950"
        />

        <div className="flex items-center justify-between gap-3">
          <span className="text-xs text-slate-500">
            {question.length}/5000 characters
          </span>

          <button
            type="submit"
            disabled={loading || !question.trim()}
            className="flex items-center gap-2 rounded-lg bg-blue-600 px-5 py-3 font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {loading ? (
              <RefreshCw className="animate-spin" size={16} />
            ) : (
              <Bot size={16} />
            )}
            {loading ? "Researching..." : "Ask ChatGenius AI"}
          </button>
        </div>
      </form>

      {error && (
        <div
          role="alert"
          className="flex gap-2 rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300"
        >
          <AlertCircle size={18} className="shrink-0" />
          {error}
        </div>
      )}

      {result && (
        <div className="space-y-5">
          <section className="rounded-xl border border-slate-200 p-5 dark:border-slate-700">
            <div className="mb-3 flex items-center justify-between gap-2">
              <h3 className="font-semibold">AI answer</h3>
              <span className="rounded-full bg-blue-50 px-3 py-1 text-xs text-blue-700 dark:bg-blue-950 dark:text-blue-300">
                Graph + RAG
              </span>
            </div>

            <div className="whitespace-pre-wrap text-sm leading-7 text-slate-700 dark:text-slate-300">
              {result.answer}
            </div>

            {!result.has_evidence && (
              <p className="mt-3 text-sm text-amber-700 dark:text-amber-400">
                No supporting evidence was found.
              </p>
            )}
          </section>

          <section className="rounded-xl border border-slate-200 p-5 dark:border-slate-700">
            <h3 className="font-semibold">
              Graph paths ({result.graph_paths?.length || 0})
            </h3>

            {result.graph_paths?.map((path) => (
              <div
                key={path.path_number}
                className="mt-3 rounded-lg bg-slate-50 p-3 dark:bg-slate-800"
              >
                <p className="text-sm font-medium">
                  {path.entities.join(" → ")}
                </p>

                <p className="mt-1 text-xs text-blue-600">
                  {path.relationships.join(" → ")}
                </p>

                {path.evidence?.map((item, index) => (
                  <p
                    key={index}
                    className="mt-2 text-xs text-slate-600 dark:text-slate-300"
                  >
                    {item.evidence}
                    {" — "}
                    {item.document_name || "Document"}
                    {item.page_number ? `, page ${item.page_number}` : ""}
                  </p>
                ))}
              </div>
            ))}

            {!result.graph_paths?.length && (
              <p className="mt-2 text-sm text-slate-500">
                No matching graph paths were found. The answer may still
                use document passages from RAG.
              </p>
            )}
          </section>

          <section className="rounded-xl border border-slate-200 p-5 dark:border-slate-700">
            <h3 className="font-semibold">
              Document sources ({result.sources?.length || 0})
            </h3>

            {result.sources?.map((source) => (
              <div
                key={source.source_number}
                className="mt-3 rounded-lg border border-slate-200 p-3 dark:border-slate-700"
              >
                <p className="text-sm font-semibold">
                  [Source {source.source_number}]{" "}
                  {source.document_name || "Document"}
                </p>

                {source.page_number != null && (
                  <p className="mt-1 text-xs text-slate-500">
                    Page {source.page_number}
                  </p>
                )}

                <p className="mt-2 whitespace-pre-wrap text-sm text-slate-600 dark:text-slate-300">
                  {source.content}
                </p>
              </div>
            ))}
          </section>
        </div>
      )}
    </div>
  );
}

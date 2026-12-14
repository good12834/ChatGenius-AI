import { useEffect, useState } from "react";
import {
  FileText,
  ListChecks,
  CalendarDays,
  ClipboardList,
  RefreshCw,
  AlertCircle,
  X,
} from "lucide-react";

import {
  summarizeDocument,
  getDocumentAnalyses,
} from "../../services/intelligenceApi";

export default function DocumentSummary({ documentId, onClose }) {
  const [summaryType, setSummaryType] = useState("detailed");
  const [analysis, setAnalysis] = useState(null);
  const [loading, setLoading] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;

    getDocumentAnalyses(documentId)
      .then((response) => {
        if (!active) return;

        const previousSummary = (response.analyses || []).find(
          (item) =>
            item.analysis_type === "summary" &&
            item.status === "completed"
        );

        setAnalysis(previousSummary || null);
      })
      .catch((err) => {
        if (active) {
          setError(
            err.response?.data?.message ||
              "Could not load previous summaries."
          );
        }
      })
      .finally(() => {
        if (active) setHistoryLoading(false);
      });

    return () => {
      active = false;
    };
  }, [documentId]);

  const handleSummarize = async () => {
    try {
      setLoading(true);
      setError("");

      const response = await summarizeDocument(
        documentId,
        summaryType
      );

      setAnalysis(response.analysis);
    } catch (err) {
      setError(
        err.response?.data?.message ||
          "Unable to summarize this document."
      );
    } finally {
      setLoading(false);
    }
  };

  const result = analysis?.result;

  if (historyLoading) {
    return <p className="text-slate-500">Loading summaries...</p>;
  }

  return (
    <div className="space-y-5">
      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-700 dark:bg-slate-900">
        <div className="mb-5 flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <FileText className="text-blue-600" size={26} />

            <div>
              <h2 className="text-xl font-bold">AI Document Summary</h2>
              <p className="text-sm text-slate-500">
                Understand your document with Ollama AI.
              </p>
            </div>
          </div>

          {onClose && (
            <button
              type="button"
              onClick={onClose}
              aria-label="Close summary"
              title="Close summary"
              className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              <X size={18} />
            </button>
          )}
        </div>

        <label
          htmlFor="summary-type"
          className="mb-2 block text-sm font-medium"
        >
          Summary type
        </label>

        <select
          id="summary-type"
          value={summaryType}
          onChange={(event) => setSummaryType(event.target.value)}
          className="mb-4 w-full rounded-lg border border-slate-300 bg-white p-3 dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="short">Short summary</option>
          <option value="detailed">Detailed summary</option>
        </select>

        <button
          type="button"
          onClick={handleSummarize}
          disabled={loading}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-5 py-3 font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {loading ? (
            <>
              <RefreshCw className="animate-spin" size={18} />
              Generating summary...
            </>
          ) : (
            <>
              <FileText size={18} />
              Generate Summary
            </>
          )}
        </button>

        {error && (
          <div
            role="alert"
            className="mt-4 flex gap-2 rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300"
          >
            <AlertCircle size={18} className="shrink-0" />
            {error}
          </div>
        )}
      </div>

      {result && (
        <div className="space-y-5">
          <section className="rounded-2xl border border-slate-200 bg-white p-6 dark:border-slate-700 dark:bg-slate-900">
            <div className="mb-3 flex items-center justify-between gap-3">
              <h3 className="text-lg font-bold">Summary</h3>
              <span className="rounded-full bg-blue-100 px-2.5 py-1 text-xs font-medium text-blue-700 dark:bg-blue-900 dark:text-blue-200">
                {result.summary_type || "detailed"}
              </span>
            </div>

            <p className="whitespace-pre-wrap leading-7 text-slate-700 dark:text-slate-300">
              {result.summary}
            </p>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-6 dark:border-slate-700 dark:bg-slate-900">
            <h3 className="mb-4 flex items-center gap-2 text-lg font-bold">
              <ListChecks className="text-blue-600" />
              Key Points
            </h3>

            {result.key_points?.length ? (
              <ul className="list-disc space-y-2 pl-6">
                {result.key_points.map((point, index) => (
                  <li key={index}>{point}</li>
                ))}
              </ul>
            ) : (
              <p className="text-slate-500">No key points identified.</p>
            )}
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-6 dark:border-slate-700 dark:bg-slate-900">
            <h3 className="mb-4 flex items-center gap-2 text-lg font-bold">
              <CalendarDays className="text-purple-600" />
              Important Dates
            </h3>

            {result.important_dates?.length ? (
              <div className="space-y-3">
                {result.important_dates.map((item, index) => (
                  <div
                    key={index}
                    className="rounded-lg bg-slate-50 p-3 dark:bg-slate-800"
                  >
                    <p className="font-semibold">{item.date}</p>
                    <p className="text-sm text-slate-600 dark:text-slate-300">
                      {item.description}
                    </p>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-slate-500">
                No important dates identified.
              </p>
            )}
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-6 dark:border-slate-700 dark:bg-slate-900">
            <h3 className="mb-4 flex items-center gap-2 text-lg font-bold">
              <ClipboardList className="text-green-600" />
              Action Items
            </h3>

            {result.action_items?.length ? (
              <div className="space-y-3">
                {result.action_items.map((item, index) => (
                  <div
                    key={index}
                    className="rounded-lg bg-slate-50 p-3 dark:bg-slate-800"
                  >
                    <p className="font-medium">{item.task}</p>
                    <p className="mt-1 text-sm text-slate-500">
                      Responsible: {item.responsible_person || "Unknown"}
                    </p>
                    <p className="text-sm text-slate-500">
                      Deadline: {item.deadline || "Unknown"}
                    </p>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-slate-500">
                No action items identified.
              </p>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

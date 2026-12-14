import { useState } from "react";
import {
  GitCompareArrows,
  FileText,
  CheckCircle,
  AlertTriangle,
  Lightbulb,
  RefreshCw,
} from "lucide-react";

import { compareDocuments } from "../../services/intelligenceApi";

const importanceStyle = {
  low: "bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  medium:
    "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  high: "bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300",
};

export default function DocumentComparison({ documents = [] }) {
  const [selectedIds, setSelectedIds] = useState([]);
  const [comparison, setComparison] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const readyDocuments = documents.filter(
    (file) => file.status === "ready" || file.status === "processed"
  );

  const toggleDocument = (documentId) => {
    setError("");
    setComparison(null);

    setSelectedIds((previous) => {
      if (previous.includes(documentId)) {
        return previous.filter((id) => id !== documentId);
      }

      if (previous.length >= 5) {
        return previous;
      }

      return [...previous, documentId];
    });
  };

  const handleCompare = async () => {
    if (selectedIds.length < 2) {
      setError("Select at least two documents.");
      return;
    }

    try {
      setLoading(true);
      setError("");
      setComparison(null);

      const response = await compareDocuments(selectedIds);
      const result = response.analysis?.result;

      if (!result) {
        setError("The comparison response was empty.");
        return;
      }

      setComparison(result);
    } catch (err) {
      setError(
        err.response?.data?.message || "Document comparison failed."
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-3">
          <GitCompareArrows className="text-blue-600" size={28} />

          <div>
            <h2 className="text-xl font-bold">AI Document Comparison</h2>
            <p className="text-sm text-slate-500">
              Select 2-5 processed documents to compare.
            </p>
          </div>
        </div>

        <div className="mt-5 space-y-3">
          {readyDocuments.map((file) => {
            const checked = selectedIds.includes(file.id);

            return (
              <label
                key={file.id}
                className={`flex cursor-pointer items-center gap-3 rounded-xl border bg-white p-4 transition dark:bg-slate-950 ${
                  checked
                    ? "border-blue-500"
                    : "border-slate-200 dark:border-slate-700"
                }`}
              >
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={!checked && selectedIds.length >= 5}
                  onChange={() => toggleDocument(file.id)}
                  aria-label={`Compare ${file.original_filename}`}
                  className="h-4 w-4 accent-blue-600"
                />

                <FileText className="shrink-0 text-blue-600" size={22} />

                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium">
                    {file.original_filename}
                  </p>
                  <p className="text-xs text-slate-500">
                    Document #{file.id}
                  </p>
                </div>

                {checked && (
                  <CheckCircle className="text-blue-600" size={20} />
                )}
              </label>
            );
          })}

          {readyDocuments.length === 0 && (
            <p className="text-sm text-slate-500">
              No processed documents are available.
            </p>
          )}
        </div>

        <p className="mt-3 text-sm text-slate-500">
          Selected: {selectedIds.length} / 5
        </p>

        <button
          type="button"
          onClick={handleCompare}
          disabled={loading || selectedIds.length < 2}
          className="mt-5 flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-5 py-3 font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {loading ? (
            <>
              <RefreshCw className="animate-spin" size={18} />
              Comparing documents...
            </>
          ) : (
            <>
              <GitCompareArrows size={18} />
              Compare Selected Documents
            </>
          )}
        </button>

        {error && (
          <p
            role="alert"
            className="mt-4 rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300"
          >
            {error}
          </p>
        )}
      </section>

      {comparison && (
        <div className="space-y-5">
          <section className="rounded-2xl border border-slate-200 bg-white p-6 dark:border-slate-700 dark:bg-slate-900">
            <h3 className="mb-3 text-lg font-bold">
              Comparison Overview
            </h3>

            <p className="leading-7 text-slate-700 dark:text-slate-300">
              {comparison.overview}
            </p>

            <div className="mt-4 flex flex-wrap gap-2">
              {(comparison.compared_documents || []).map((file) => (
                <span
                  key={file.id}
                  className="rounded-full bg-slate-100 px-3 py-1 text-xs dark:bg-slate-800"
                >
                  {file.name}
                </span>
              ))}
            </div>
          </section>

          <ResultSection
            title="Similarities"
            icon={CheckCircle}
            items={comparison.similarities}
            render={(item) => (
              <>
                <p className="font-semibold">{item.topic}</p>
                <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
                  {item.details}
                </p>
              </>
            )}
          />

          <ResultSection
            title="Differences"
            icon={GitCompareArrows}
            items={comparison.differences}
            render={(item) => (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="font-semibold">{item.topic}</p>
                  <span
                    className={`rounded-full px-2 py-1 text-xs font-medium ${
                      importanceStyle[item.importance] ||
                      "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                    }`}
                  >
                    {item.importance || "unknown"} importance
                  </span>
                </div>

                <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
                  {item.details}
                </p>

                <div className="mt-3 space-y-2">
                  {(item.values || []).map((value, index) => (
                    <div
                      key={`${value.document_id}-${index}`}
                      className="rounded-lg bg-white p-3 text-sm dark:bg-slate-950"
                    >
                      <p className="font-medium">{value.document_name}</p>
                      <p>{value.value}</p>
                    </div>
                  ))}
                </div>
              </>
            )}
          />

          <ResultSection
            title="Conflicts"
            icon={AlertTriangle}
            items={comparison.conflicts}
            render={(item) => (
              <>
                <p className="font-semibold">{item.topic}</p>
                <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
                  {item.details}
                </p>
              </>
            )}
          />

          <ResultSection
            title="Missing Information"
            icon={FileText}
            items={comparison.missing_information}
            render={(item) => (
              <>
                <p className="font-semibold">{item.topic}</p>
                <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
                  {item.details}
                </p>
              </>
            )}
          />

          <ResultSection
            title="Recommendations"
            icon={Lightbulb}
            items={comparison.recommendations}
            render={(item) => (
              <p className="text-sm text-slate-700 dark:text-slate-300">
                {typeof item === "string" ? item : item.details}
              </p>
            )}
          />
        </div>
      )}
    </div>
  );
}

function ResultSection({ title, icon: Icon, items = [], render }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-6 dark:border-slate-700 dark:bg-slate-900">
      <h3 className="mb-4 flex items-center gap-2 text-lg font-bold">
        <Icon className="text-blue-600" size={21} />
        {title}
        <span className="ml-auto rounded-full bg-slate-100 px-2 py-1 text-xs dark:bg-slate-800">
          {items.length}
        </span>
      </h3>

      {items.length > 0 ? (
        <div className="space-y-3">
          {items.map((item, index) => (
            <div
              key={index}
              className="rounded-lg bg-slate-50 p-4 dark:bg-slate-800"
            >
              {render(item)}
            </div>
          ))}
        </div>
      ) : (
        <p className="text-sm text-slate-500">
          No information identified.
        </p>
      )}
    </section>
  );
}

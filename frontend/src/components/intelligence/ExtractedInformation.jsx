import { useEffect, useState } from "react";
import {
  Users,
  Building2,
  CalendarDays,
  Wallet,
  Mail,
  Lightbulb,
  RefreshCw,
  AlertCircle,
} from "lucide-react";

import {
  extractDocumentInformation,
  getDocumentAnalyses,
} from "../../services/intelligenceApi";

const sections = [
  {
    key: "people",
    title: "People",
    icon: Users,
    fields: [
      ["name", "Name"],
      ["role", "Role"],
      ["evidence", "Evidence"],
    ],
  },
  {
    key: "organizations",
    title: "Organizations",
    icon: Building2,
    fields: [
      ["name", "Name"],
      ["type", "Type"],
      ["evidence", "Evidence"],
    ],
  },
  {
    key: "dates",
    title: "Important Dates",
    icon: CalendarDays,
    fields: [
      ["date", "Date"],
      ["description", "Description"],
      ["type", "Type"],
    ],
  },
  {
    key: "amounts",
    title: "Amounts",
    icon: Wallet,
    fields: [
      ["value", "Amount"],
      ["currency", "Currency"],
      ["description", "Description"],
    ],
  },
  {
    key: "contacts",
    title: "Contact Information",
    icon: Mail,
    fields: [
      ["type", "Contact type"],
      ["value", "Value"],
      ["owner", "Owner"],
    ],
  },
  {
    key: "facts",
    title: "Important Facts",
    icon: Lightbulb,
    fields: [
      ["fact", "Fact"],
      ["evidence", "Evidence"],
    ],
  },
];

export default function ExtractedInformation({ documentId }) {
  const [analysis, setAnalysis] = useState(null);
  const [loading, setLoading] = useState(false);
  const [initialLoading, setInitialLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;

    getDocumentAnalyses(documentId)
      .then((response) => {
        if (!active) return;

        const previous = (response.analyses || []).find(
          (item) =>
            item.analysis_type === "extraction" &&
            item.status === "completed"
        );

        setAnalysis(previous || null);
      })
      .catch((err) => {
        if (active) {
          setError(
            err.response?.data?.message ||
              "Could not load previous extraction."
          );
        }
      })
      .finally(() => {
        if (active) setInitialLoading(false);
      });

    return () => {
      active = false;
    };
  }, [documentId]);

  const handleExtract = async () => {
    try {
      setLoading(true);
      setError("");

      const response = await extractDocumentInformation(documentId);

      setAnalysis(response.analysis);
    } catch (err) {
      setError(
        err.response?.data?.message ||
          "Unable to extract document information."
      );
    } finally {
      setLoading(false);
    }
  };

  if (initialLoading) {
    return <p className="text-slate-500">Loading extraction...</p>;
  }

  const result = analysis?.result;

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-700 dark:bg-slate-900">
        <div className="flex items-center gap-3">
          <Lightbulb className="text-amber-500" size={26} />

          <div>
            <h2 className="text-xl font-bold">
              Smart Information Extraction
            </h2>
            <p className="text-sm text-slate-500">
              Extract people, organizations, dates, amounts, contacts and
              important facts from your document.
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={handleExtract}
          disabled={loading}
          className="mt-5 flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-5 py-3 font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {loading ? (
            <>
              <RefreshCw className="animate-spin" size={18} />
              Extracting information...
            </>
          ) : (
            <>
              <Lightbulb size={18} />
              Extract Information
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
        <div className="grid gap-5 md:grid-cols-2">
          {sections.map((section) => {
            const Icon = section.icon;
            const items = result[section.key] || [];

            return (
              <section
                key={section.key}
                className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-900"
              >
                <h3 className="mb-4 flex items-center gap-2 text-lg font-bold">
                  <Icon size={20} className="text-blue-600" />
                  {section.title}
                  <span className="ml-auto rounded-full bg-slate-100 px-2 py-1 text-xs dark:bg-slate-800">
                    {items.length}
                  </span>
                </h3>

                {items.length > 0 ? (
                  <div className="space-y-3">
                    {items.map((item, index) => (
                      <div
                        key={index}
                        className="rounded-lg bg-slate-50 p-3 dark:bg-slate-800"
                      >
                        {section.fields.map(([field, label]) =>
                          item[field] ? (
                            <p
                              key={field}
                              className="mb-1 text-sm text-slate-700 dark:text-slate-300"
                            >
                              <span className="font-semibold">
                                {label}:
                              </span>{" "}
                              {item[field]}
                            </p>
                          ) : null
                        )}
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-sm text-slate-500">
                    No information found.
                  </p>
                )}
              </section>
            );
          })}
        </div>
      )}

      {analysis && (
        <p className="text-xs text-slate-500">
          Analysis ID: {analysis.id} · Model: {analysis.model_name}
        </p>
      )}
    </div>
  );
}

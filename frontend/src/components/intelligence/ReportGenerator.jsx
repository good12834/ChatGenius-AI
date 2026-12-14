import { useEffect, useState } from "react";
import {
  FileText,
  Download,
  RefreshCw,
  AlertCircle,
  CheckCircle,
} from "lucide-react";

import {
  createPDFReport,
  getPDFReports,
  getAllDocumentAnalyses,
  downloadPDFReport,
} from "../../services/reportApi";

const ANALYSIS_LABELS = {
  summary: "summary",
  classification: "classification",
  extraction: "extraction",
  comparison: "comparison",
};

function friendlyAnalysisType(analysisType) {
  const label = ANALYSIS_LABELS[analysisType];
  return label || (analysisType || "analysis").replaceAll("_", " ");
}

function reportDownloadName(report) {
  const slug = (report.title || "chatgenius-report")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");

  return `${slug || "chatgenius-report"}-${report.id}.pdf`;
}

async function downloadErrorMessage(error, fallback) {
  const data = error.response?.data;

  if (data && typeof data.text === "function") {
    try {
      const parsed = JSON.parse(await data.text());
      return parsed.message || fallback;
    } catch {
      return fallback;
    }
  }

  return data?.message || fallback;
}

export default function ReportGenerator({ analyses: providedAnalyses = [] }) {
  const [analyses, setAnalyses] = useState(providedAnalyses);
  const [selectedIds, setSelectedIds] = useState([]);
  const [title, setTitle] = useState("Document Intelligence Report");
  const [reports, setReports] = useState([]);
  const [loading, setLoading] = useState(false);
  const [downloadingId, setDownloadingId] = useState(null);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  const completedAnalyses = analyses.filter(
    (item) => item.status === "completed"
  );

  const loadAnalyses = async () => {
    try {
      const items = await getAllDocumentAnalyses();
      setAnalyses(items);
    } catch (err) {
      setError(
        err.response?.data?.message || "Could not load your analyses."
      );
    }
  };

  const loadReports = async () => {
    try {
      const data = await getPDFReports();
      setReports(data.reports || []);
    } catch (err) {
      setError(
        err.response?.data?.message || "Could not load report history."
      );
    }
  };

  useEffect(() => {
    let active = true;

    getAllDocumentAnalyses()
      .then((items) => {
        if (active) setAnalyses(items);
      })
      .catch((err) => {
        if (active) {
          setError(
            err.response?.data?.message || "Could not load your analyses."
          );
        }
      });

    getPDFReports()
      .then((data) => {
        if (active) setReports(data.reports || []);
      })
      .catch((err) => {
        if (active) {
          setError(
            err.response?.data?.message ||
              "Could not load report history."
          );
        }
      });

    return () => {
      active = false;
    };
  }, []);

  const toggleAnalysis = (id) => {
    setSelectedIds((current) =>
      current.includes(id)
        ? current.filter((item) => item !== id)
        : [...current, id]
    );
  };

  const handleGenerate = async () => {
    setError("");
    setSuccess("");

    if (!title.trim()) {
      setError("Please enter a report title.");
      return;
    }

    if (selectedIds.length === 0) {
      setError("Select at least one completed analysis.");
      return;
    }

    setLoading(true);

    try {
      await createPDFReport(title.trim(), selectedIds);
      setSuccess("Your PDF report has been generated.");
      setSelectedIds([]);
      await loadReports();
    } catch (err) {
      setError(
        err.response?.data?.message || "PDF generation failed."
      );
    } finally {
      setLoading(false);
    }
  };

  const handleDownload = async (report) => {
    setError("");
    setDownloadingId(report.id);

    try {
      await downloadPDFReport(report.id, reportDownloadName(report));
    } catch (err) {
      setError(
        await downloadErrorMessage(
          err,
          "Could not download this report."
        )
      );
    } finally {
      setDownloadingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="mb-5 flex items-center gap-3">
          <div className="rounded-xl bg-blue-100 p-3 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300">
            <FileText size={24} />
          </div>

          <div>
            <h2 className="text-xl font-bold">AI PDF Report Generator</h2>
            <p className="text-sm text-slate-500">
              Combine your saved AI analyses into one PDF.
            </p>
          </div>
        </div>

        <label
          htmlFor="report-title"
          className="mb-2 block text-sm font-medium"
        >
          Report title
        </label>

        <input
          id="report-title"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          maxLength={255}
          className="mb-5 w-full rounded-lg border border-slate-300 bg-white px-4 py-3 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950"
          placeholder="Enter report title"
        />

        <div className="mb-3 flex items-center justify-between gap-3">
          <h3 className="font-semibold">Select completed analyses</h3>

          <button
            type="button"
            onClick={loadAnalyses}
            title="Refresh analyses"
            aria-label="Refresh analyses"
            className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            <RefreshCw size={16} />
          </button>
        </div>

        {completedAnalyses.length === 0 ? (
          <p className="rounded-lg bg-white p-4 text-sm text-slate-500 dark:bg-slate-950">
            No completed analyses are available. Classify, summarize,
            extract information, or compare documents first.
          </p>
        ) : (
          <div className="max-h-72 space-y-2 overflow-y-auto">
            {completedAnalyses.map((analysis) => (
              <label
                key={analysis.id}
                className="flex cursor-pointer items-center gap-3 rounded-lg border border-slate-200 bg-white p-3 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950 dark:hover:bg-slate-800"
              >
                <input
                  type="checkbox"
                  checked={selectedIds.includes(analysis.id)}
                  onChange={() => toggleAnalysis(analysis.id)}
                  aria-label={`Include analysis ${analysis.id}`}
                  className="h-4 w-4 accent-blue-600"
                />

                <div className="min-w-0 flex-1">
                  <p className="font-medium capitalize">
                    {friendlyAnalysisType(analysis.analysis_type)}
                  </p>
                  <p className="truncate text-xs text-slate-500">
                    Analysis #{analysis.id}
                    {analysis.document_name
                      ? ` · ${analysis.document_name}`
                      : ""}
                  </p>
                </div>

                <CheckCircle size={17} className="text-green-500" />
              </label>
            ))}
          </div>
        )}

        <p className="mt-3 text-sm text-slate-500">
          {selectedIds.length} analysis(es) selected
        </p>

        {error && (
          <div
            role="alert"
            className="mt-4 flex gap-2 rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300"
          >
            <AlertCircle size={18} className="shrink-0" />
            {error}
          </div>
        )}

        {success && (
          <p className="mt-4 rounded-lg bg-green-50 p-3 text-sm text-green-700 dark:bg-green-900/20 dark:text-green-300">
            {success}
          </p>
        )}

        <button
          type="button"
          onClick={handleGenerate}
          disabled={loading || completedAnalyses.length === 0}
          className="mt-5 flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-5 py-3 font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {loading ? (
            <>
              <RefreshCw className="animate-spin" size={18} />
              Generating PDF...
            </>
          ) : (
            <>
              <FileText size={18} />
              Generate PDF Report
            </>
          )}
        </button>
      </section>

      <section className="rounded-2xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="mb-4 flex items-center justify-between">
          <h3 className="text-lg font-bold">Report History</h3>

          <button
            type="button"
            onClick={loadReports}
            className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
            title="Refresh reports"
            aria-label="Refresh reports"
          >
            <RefreshCw size={18} />
          </button>
        </div>

        {reports.length === 0 ? (
          <p className="text-sm text-slate-500">
            Your generated reports will appear here.
          </p>
        ) : (
          <div className="space-y-3">
            {reports.map((report) => (
              <div
                key={report.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-950"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <FileText className="shrink-0 text-blue-500" />

                  <div className="min-w-0">
                    <p className="truncate font-medium">{report.title}</p>
                    <p className="text-xs text-slate-500">
                      {report.created_at
                        ? new Date(report.created_at).toLocaleString()
                        : "Date unavailable"}
                    </p>
                  </div>
                </div>

                <button
                  type="button"
                  onClick={() => handleDownload(report)}
                  disabled={
                    downloadingId === report.id ||
                    report.status !== "completed"
                  }
                  className="flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-sm hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
                >
                  {downloadingId === report.id ? (
                    <RefreshCw className="animate-spin" size={16} />
                  ) : (
                    <Download size={16} />
                  )}
                  Download
                </button>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

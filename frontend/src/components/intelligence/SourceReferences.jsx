import { FileText } from "lucide-react";

function normalizeSource(source) {
  return {
    documentId: source.document_id ?? source.file_id,
    documentName:
      source.document_name || source.filename || "Uploaded document",
    pageNumber: source.page_number,
    score:
      typeof source.score === "number" ? source.score : source.relevance,
    rerankScore:
      typeof source.rerank_score === "number"
        ? source.rerank_score
        : undefined,
    foundBy: Array.isArray(source.found_by) ? source.found_by : [],
    rerankMethod: source.rerank_method || "",
    excerpt: source.excerpt,
  };
}

const RERANK_BADGES = {
  cross_encoder: {
    label: "Cross-Encoder",
    className:
      "bg-purple-50 text-purple-700 dark:bg-purple-900/30 dark:text-purple-300",
  },
  lexical_fallback: {
    label: "Lexical fallback",
    className:
      "bg-amber-50 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300",
  },
  lexical: {
    label: "Lexical search",
    className:
      "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
  },
};

export default function SourceReferences({ sources = [] }) {
  if (!sources.length) {
    return (
      <p className="mt-3 text-sm text-slate-500">
        No document sources were found for this answer.
      </p>
    );
  }

  return (
    <div className="mt-4 border-t border-slate-200 pt-3 dark:border-slate-700">
      <h4 className="mb-3 flex items-center gap-2 text-sm font-semibold">
        <FileText size={16} />
        Sources ({sources.length})
      </h4>

      <div className="space-y-2">
        {sources.map((source, index) => {
          const item = normalizeSource(source);

          return (
            <div
              key={`${item.documentId}-${index}`}
              className="rounded-lg border border-slate-200 p-3 dark:border-slate-700"
            >
              <div className="flex items-center gap-2">
                <FileText size={16} className="text-blue-500" />

                <span className="font-medium">{item.documentName}</span>
              </div>

              <div className="mt-1 text-xs text-slate-500">
                {item.pageNumber
                  ? `Page ${item.pageNumber}`
                  : "Page not available"}

                {typeof item.score === "number" &&
                  ` · Similarity: ${(item.score * 100).toFixed(0)}%`}
              </div>

              {(item.foundBy.length > 0 || item.rerankMethod) && (
                <div className="mt-2 flex flex-wrap gap-2">
                  {item.foundBy.map((method) => (
                    <span
                      key={method}
                      className="rounded-full bg-blue-50 px-2 py-1 text-xs text-blue-700 dark:bg-blue-900/30 dark:text-blue-300"
                    >
                      {method === "semantic"
                        ? "Semantic search"
                        : "Keyword search"}
                    </span>
                  ))}

                  {RERANK_BADGES[item.rerankMethod] && (
                    <span
                      className={`rounded-full px-2 py-1 text-xs ${RERANK_BADGES[item.rerankMethod].className}`}
                    >
                      {RERANK_BADGES[item.rerankMethod].label}
                    </span>
                  )}
                </div>
              )}

              {typeof item.rerankScore === "number" && (
                <p className="mt-1 text-xs text-slate-500">
                  {item.rerankMethod === "cross_encoder"
                    ? `Cross-Encoder score: ${item.rerankScore.toFixed(2)}`
                    : `Relevance ranking: ${(
                        item.rerankScore * 100
                      ).toFixed(0)}%`}
                </p>
              )}

              {item.excerpt && (
                <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
                  {item.excerpt}
                </p>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

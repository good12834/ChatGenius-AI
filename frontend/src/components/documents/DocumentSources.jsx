import { FileText } from "lucide-react";

export default function DocumentSources({ sources = [] }) {
  if (!sources.length) return null;

  return (
    <div className="mt-4 border-t border-slate-200 pt-3 dark:border-slate-700">
      <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
        Sources
      </h4>
      <ul className="flex flex-wrap gap-2">
        {sources.map((source, index) => (
          <li
            key={`${source.attachment_id}-${source.page_number ?? "none"}-${index}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
          >
            <FileText size={12} className="text-blue-500" />
            <span className="font-medium">{source.filename}</span>
            {source.page_number != null && (
              <span className="rounded bg-blue-100 px-1.5 py-0.5 text-[10px] font-semibold text-blue-700 dark:bg-blue-950 dark:text-blue-300">
                p. {source.page_number}
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

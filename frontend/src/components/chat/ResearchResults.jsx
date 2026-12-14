const qualityLabel = (value) =>
  typeof value === "string" ? value.replaceAll("_", " ") : "";

export default function ResearchResults({ result }) {
  if (!result) return null;

  const {
    answer,
    sources = [],
    citations = [],
    search_queries: searchQueries = [],
    search_suggestions: searchSuggestions = [],
    evidence_level: evidenceLevel,
  } = result;

  return (
    <div className="space-y-5 rounded-2xl border border-slate-200 bg-slate-50 p-5 text-slate-800 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100">
      <div>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold">Research Report</h2>

          {evidenceLevel && (
            <span className="rounded-full bg-blue-100 px-3 py-1 text-xs text-blue-700 dark:bg-blue-900/50 dark:text-blue-300">
              {qualityLabel(evidenceLevel)}
            </span>
          )}
        </div>

        <div className="whitespace-pre-wrap leading-7">{answer}</div>
      </div>

      {citations.length > 0 && (
        <section className="border-t border-slate-200 pt-4 dark:border-slate-700">
          <h3 className="mb-3 font-semibold">
            Evidence and inline references
          </h3>

          <div className="space-y-3">
            {citations.map((citation, index) => (
              <div
                key={`${citation.url}-${index}`}
                className="rounded-xl bg-white p-3 dark:bg-slate-800"
              >
                <p className="mb-2 text-sm text-slate-600 dark:text-slate-300">
                  {citation.cited_text || "Supporting citation"}
                </p>

                <a
                  href={citation.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="break-all text-sm text-blue-600 hover:underline dark:text-blue-400"
                >
                  {citation.title}
                </a>
              </div>
            ))}
          </div>
        </section>
      )}

      <section className="border-t border-slate-200 pt-4 dark:border-slate-700">
        <h3 className="mb-3 font-semibold">
          Research sources ({sources.length})
        </h3>

        {sources.length === 0 ? (
          <p className="text-sm text-amber-600 dark:text-amber-400">
            No source citations were returned. Treat this report as
            unverified.
          </p>
        ) : (
          <div className="space-y-3">
            {sources.map((source, index) => (
              <div
                key={`${source.url}-${index}`}
                className="rounded-xl border border-slate-200 p-3 dark:border-slate-700"
              >
                <a
                  href={source.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="break-all font-medium text-blue-600 hover:underline dark:text-blue-400"
                >
                  {index + 1}. {source.title}
                </a>

                <div className="mt-2 flex flex-wrap gap-2 text-xs text-slate-500 dark:text-slate-400">
                  <span>{source.domain}</span>
                  <span>{source.https ? "HTTPS" : "Non-HTTPS"}</span>
                  <span>{qualityLabel(source.quality_label)}</span>
                  <span>{source.publication_date || "Date unavailable"}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {searchQueries.length > 0 && (
        <section className="border-t border-slate-200 pt-4 dark:border-slate-700">
          <h3 className="mb-2 font-semibold">Search queries</h3>

          <ul className="list-disc space-y-1 pl-5 text-sm text-slate-600 dark:text-slate-400">
            {searchQueries.map((query, index) => (
              <li key={index}>{query}</li>
            ))}
          </ul>
        </section>
      )}

      {searchSuggestions.length > 0 && (
        <section className="border-t border-slate-200 pt-4 dark:border-slate-700">
          <h3 className="mb-2 font-semibold">Google Search Suggestions</h3>

          {searchSuggestions.map((html, index) => (
            <iframe
              key={index}
              title={`Google Search Suggestions ${index + 1}`}
              srcDoc={html}
              sandbox=""
              referrerPolicy="no-referrer"
              className="min-h-16 w-full border-0"
            />
          ))}
        </section>
      )}

      <p className="text-xs text-slate-500 dark:text-slate-400">
        Source indicators are automated hints, not guarantees that the linked
        pages are accurate or independent.
      </p>
    </div>
  );
}

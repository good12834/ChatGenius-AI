import { useEffect, useState } from "react";
import {
  Network,
  RefreshCw,
  Search,
  Sparkles,
  AlertCircle,
  CheckCircle,
} from "lucide-react";

import KnowledgeGraph from "../components/knowledge/KnowledgeGraph";

import {
  extractDocumentGraph,
  getKnowledgeGraph,
} from "../services/knowledgeGraphApi";

const EMPTY_GRAPH = {
  nodes: [],
  edges: [],
  total_entities: 0,
  total_relationships: 0,
  entity_types: [],
};

export default function KnowledgeGraphPage({
  knowledgeBaseId,
  documents = [],
}) {
  const [graphData, setGraphData] = useState(EMPTY_GRAPH);
  const [loading, setLoading] = useState(true);
  const [extractingId, setExtractingId] = useState(null);
  const [filterType, setFilterType] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [searchTerm, setSearchTerm] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    if (!knowledgeBaseId) return undefined;

    let active = true;

    getKnowledgeGraph(knowledgeBaseId, {
      entityType: filterType,
      q: searchTerm,
    })
      .then((response) => {
        if (active) setGraphData(response || EMPTY_GRAPH);
      })
      .catch((err) => {
        if (active) {
          setError(
            err.response?.data?.message ||
              "Could not load the knowledge graph."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [knowledgeBaseId, filterType, searchTerm, refreshKey]);

  const refreshGraph = () => {
    setLoading(true);
    setError("");
    setRefreshKey((value) => value + 1);
  };

  const handleExtract = async (fileId) => {
    try {
      setExtractingId(fileId);
      setError("");
      setSuccess("");

      const response = await extractDocumentGraph(
        knowledgeBaseId,
        fileId
      );
      const data = response.data || {};

      setSuccess(
        `Extraction complete. New entities: ${
          data.entities_saved ?? 0
        }, matched: ${data.entities_matched ?? 0}, relationships: ${
          data.relationships_saved ?? 0
        }.`
      );

      refreshGraph();
    } catch (err) {
      setError(
        err.response?.data?.message || "Document extraction failed."
      );
    } finally {
      setExtractingId(null);
    }
  };

  const handleSearch = (event) => {
    event.preventDefault();
    setLoading(true);
    setSearchTerm(searchInput.trim());
  };

  const handleFilter = (entityType) => {
    setLoading(true);
    setFilterType((current) =>
      current === entityType ? "" : entityType
    );
  };

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <Network className="text-blue-600" size={28} />

            <div>
              <h2 className="text-xl font-bold">Knowledge Graph</h2>
              <p className="text-sm text-slate-500">
                Explore entities and relationships across your documents.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={refreshGraph}
            className="flex items-center gap-2 rounded-lg border border-slate-300 px-4 py-2 text-sm hover:bg-white dark:border-slate-700 dark:hover:bg-slate-800"
          >
            <RefreshCw size={15} />
            Refresh graph
          </button>
        </div>

        <div className="mt-5 grid grid-cols-2 gap-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-950">
            <p className="text-sm text-slate-500">Entities</p>
            <p className="mt-1 text-2xl font-bold">
              {graphData.total_entities}
            </p>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-950">
            <p className="text-sm text-slate-500">Relationships</p>
            <p className="mt-1 text-2xl font-bold">
              {graphData.total_relationships}
            </p>
          </div>
        </div>

        <div className="mt-5 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => handleFilter("")}
            className={`rounded-full border px-3 py-1.5 text-xs font-medium ${
              filterType === ""
                ? "border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300"
                : "border-slate-300 text-slate-600 hover:bg-white dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
            }`}
          >
            All types
          </button>

          {(graphData.entity_types || []).map((entityType) => (
            <button
              key={entityType}
              type="button"
              onClick={() => handleFilter(entityType)}
              className={`rounded-full border px-3 py-1.5 text-xs font-medium ${
                filterType === entityType
                  ? "border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300"
                  : "border-slate-300 text-slate-600 hover:bg-white dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              {entityType}
            </button>
          ))}
        </div>

        <form onSubmit={handleSearch} className="mt-3 flex gap-2">
          <input
            value={searchInput}
            onChange={(event) => setSearchInput(event.target.value)}
            placeholder="Search entities by name..."
            className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
          />

          <button
            type="submit"
            className="flex items-center gap-2 rounded-lg border border-slate-300 px-4 py-2 text-sm hover:bg-white dark:border-slate-700 dark:hover:bg-slate-800"
          >
            <Search size={15} />
            Search
          </button>
        </form>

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
          <div className="mt-4 flex gap-2 rounded-lg bg-green-50 p-3 text-sm text-green-700 dark:bg-green-900/20 dark:text-green-300">
            <CheckCircle size={18} className="shrink-0" />
            {success}
          </div>
        )}
      </section>

      <section className="rounded-2xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-900">
        <h3 className="text-lg font-semibold">Extract from documents</h3>

        {documents.length === 0 ? (
          <p className="mt-2 text-sm text-slate-500">
            No documents are in this knowledge base yet.
          </p>
        ) : (
          <div className="mt-3 space-y-2">
            {documents.map((document) => (
              <div
                key={document.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-950"
              >
                <div className="min-w-0">
                  <p className="truncate font-medium">
                    {document.original_filename}
                  </p>
                  <p className="text-xs text-slate-500">
                    {document.status}
                  </p>
                </div>

                <button
                  type="button"
                  onClick={() => handleExtract(document.id)}
                  disabled={
                    extractingId !== null ||
                    !["ready", "processed"].includes(document.status)
                  }
                  className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm text-white hover:bg-blue-700 disabled:opacity-50"
                >
                  {extractingId === document.id ? (
                    <>
                      <RefreshCw className="animate-spin" size={15} />
                      Extracting...
                    </>
                  ) : (
                    <>
                      <Sparkles size={15} />
                      Extract graph
                    </>
                  )}
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3">
        <h3 className="text-lg font-semibold">Graph visualization</h3>

        <KnowledgeGraph graphData={graphData} loading={loading} />
      </section>
    </div>
  );
}

import { useState } from "react";
import { Search, Network, AlertCircle } from "lucide-react";

import {
  searchGraphEntities,
  getEntityConnections,
  getEntityPaths,
} from "../../services/knowledgeGraphApi";

const TYPE_OPTIONS = [
  ["", "All entity types"],
  ["PERSON", "People"],
  ["ORGANIZATION", "Organizations"],
  ["LOCATION", "Locations"],
  ["PRODUCT", "Products"],
  ["TECHNOLOGY", "Technologies"],
  ["EVENT", "Events"],
  ["CONCEPT", "Concepts"],
];

export default function GraphSearchPanel({ knowledgeBaseId }) {
  const [query, setQuery] = useState("");
  const [entityType, setEntityType] = useState("");
  const [results, setResults] = useState([]);
  const [selected, setSelected] = useState(null);
  const [details, setDetails] = useState(null);
  const [paths, setPaths] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const handleSearch = async (event) => {
    event.preventDefault();

    if (!query.trim()) return;

    try {
      setLoading(true);
      setError("");
      setSelected(null);
      setDetails(null);
      setPaths([]);

      const response = await searchGraphEntities(
        knowledgeBaseId,
        query,
        entityType
      );

      setResults(response.data.entities || []);
    } catch (err) {
      setError(
        err.response?.data?.message || "Entity search failed."
      );
    } finally {
      setLoading(false);
    }
  };

  const handleSelect = async (entity) => {
    try {
      setLoading(true);
      setError("");
      setSelected(entity);

      const [connectionResponse, pathResponse] = await Promise.all([
        getEntityConnections(knowledgeBaseId, entity.id),
        getEntityPaths(knowledgeBaseId, entity.id, 3),
      ]);

      setDetails(connectionResponse.data);
      setPaths(pathResponse.data.paths || []);
    } catch (err) {
      setError(
        err.response?.data?.message ||
          "Could not load entity details."
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-5">
      <form
        onSubmit={handleSearch}
        className="flex flex-col gap-3 sm:flex-row"
      >
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search people, companies, technologies..."
          className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-4 py-3 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950"
        />

        <select
          value={entityType}
          onChange={(event) => setEntityType(event.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-3 dark:border-slate-700 dark:bg-slate-950"
        >
          {TYPE_OPTIONS.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>

        <button
          type="submit"
          disabled={loading || !query.trim()}
          className="flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-5 py-3 font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          <Search size={16} />
          {loading ? "Searching..." : "Search"}
        </button>
      </form>

      {error && (
        <p
          role="alert"
          className="flex gap-2 rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300"
        >
          <AlertCircle size={18} className="shrink-0" />
          {error}
        </p>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        <section className="space-y-3">
          <h3 className="font-semibold">
            Search results ({results.length})
          </h3>

          {results.map((entity) => (
            <button
              type="button"
              key={entity.id}
              onClick={() => handleSelect(entity)}
              className={`block w-full rounded-xl border p-4 text-left transition hover:border-blue-400 ${
                selected?.id === entity.id
                  ? "border-blue-500 bg-blue-50 dark:bg-blue-950"
                  : "border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-950"
              }`}
            >
              <div className="font-semibold">{entity.name}</div>
              <div className="mt-1 text-xs text-slate-500">
                {entity.entity_type}
              </div>

              {entity.description && (
                <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
                  {entity.description}
                </p>
              )}
            </button>
          ))}

          {!results.length && !loading && (
            <p className="text-sm text-slate-500">
              Search for an entity to see its connections.
            </p>
          )}
        </section>

        <section className="space-y-4">
          <h3 className="font-semibold">Entity details</h3>

          {details ? (
            <>
              <div className="rounded-xl border border-slate-200 p-4 dark:border-slate-700">
                <h4 className="flex items-center gap-2 font-semibold">
                  <Network size={16} className="text-blue-600" />
                  {details.entity.name}
                </h4>

                <p className="mt-1 text-xs text-slate-500">
                  {details.entity.entity_type}
                </p>

                <h5 className="mt-4 text-sm font-semibold">
                  Direct connections
                </h5>

                {details.connections.map((connection) => (
                  <div
                    key={connection.relationship_id}
                    className="mt-3 rounded-lg bg-slate-50 p-3 dark:bg-slate-800"
                  >
                    <p className="font-medium">
                      {connection.entity?.name}
                    </p>

                    <p className="text-xs text-blue-600">
                      {connection.relationship_type}
                      {" · "}
                      {connection.direction}
                    </p>

                    {connection.description && (
                      <p className="mt-1 text-xs text-slate-500">
                        {connection.description}
                      </p>
                    )}

                    {connection.evidence.map((item, index) => (
                      <p
                        key={index}
                        className="mt-2 text-xs text-slate-600 dark:text-slate-300"
                      >
                        Evidence: {item.evidence}
                        {" — "}
                        {item.document_name || "Document"}
                        {item.page_number
                          ? `, page ${item.page_number}`
                          : ""}
                      </p>
                    ))}
                  </div>
                ))}

                {!details.connections.length && (
                  <p className="mt-2 text-sm text-slate-500">
                    No direct connections found.
                  </p>
                )}
              </div>

              <div className="rounded-xl border border-slate-200 p-4 dark:border-slate-700">
                <h5 className="font-semibold">
                  Multi-hop paths ({paths.length})
                </h5>

                {paths.map((path, index) => (
                  <div
                    key={index}
                    className="mt-3 rounded-lg bg-slate-50 p-3 dark:bg-slate-800"
                  >
                    <p className="text-xs text-slate-500">
                      {path.hops} relationship steps
                    </p>

                    <p className="mt-1 text-sm font-medium">
                      {path.entities
                        .map((entity) => entity.name)
                        .join(" → ")}
                    </p>

                    <p className="mt-1 text-xs text-blue-600">
                      {path.relationships
                        .map((item) => item.relationship_type)
                        .join(" → ")}
                    </p>
                  </div>
                ))}

                {!paths.length && (
                  <p className="mt-2 text-sm text-slate-500">
                    No multi-hop paths found.
                  </p>
                )}
              </div>
            </>
          ) : (
            <p className="text-sm text-slate-500">
              Select an entity to explore its relationships.
            </p>
          )}
        </section>
      </div>
    </div>
  );
}

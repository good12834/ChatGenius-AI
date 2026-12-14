import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowLeft,
  Database,
  Plus,
  Trash2,
  FolderOpen,
  FileText,
  LoaderCircle,
} from "lucide-react";
import ConfirmDialog from "../components/common/ConfirmDialog";
import {
  getKnowledgeBases,
  createKnowledgeBase,
  deleteKnowledgeBase,
} from "../services/knowledgeApi";

export default function KnowledgeBase() {
  const [collections, setCollections] = useState([]);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [pendingDelete, setPendingDelete] = useState(null);

  const loadCollections = async () => {
    try {
      const result = await getKnowledgeBases();
      setError("");
      setCollections(result.knowledge_bases || []);
    } catch (err) {
      setError(
        err.response?.data?.message || "Could not load knowledge bases."
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    let active = true;

    getKnowledgeBases()
      .then((result) => {
        if (!active) return;
        setCollections(result.knowledge_bases || []);
      })
      .catch((err) => {
        if (active) {
          setError(
            err.response?.data?.message ||
              "Could not load knowledge bases."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const handleCreate = async (event) => {
    event.preventDefault();

    if (!name.trim() || creating) return;

    try {
      setCreating(true);
      setError("");

      await createKnowledgeBase({
        name: name.trim(),
        description: description.trim(),
      });

      setName("");
      setDescription("");

      await loadCollections();
    } catch (err) {
      setError(
        err.response?.data?.message || "Could not create knowledge base."
      );
    } finally {
      setCreating(false);
    }
  };

  const confirmDelete = async () => {
    if (!pendingDelete) return;
    const collection = pendingDelete;
    setPendingDelete(null);

    try {
      await deleteKnowledgeBase(collection.id);
      setCollections((previous) =>
        previous.filter((item) => item.id !== collection.id)
      );
    } catch (err) {
      setError(
        err.response?.data?.message || "Could not delete knowledge base."
      );
    }
  };

  return (
    <main className="min-h-screen bg-white p-4 text-slate-900 dark:bg-slate-950 dark:text-white md:p-8">
      <div className="mx-auto max-w-6xl space-y-8">
        <header className="flex items-center gap-3">
          <Link
            to="/dashboard"
            className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
            title="Back to chat"
            aria-label="Back to chat"
          >
            <ArrowLeft size={19} />
          </Link>

          <div className="rounded-xl bg-blue-100 p-3 text-blue-700 dark:bg-blue-900 dark:text-blue-200">
            <Database size={26} />
          </div>

          <div>
            <h1 className="text-2xl font-bold">Knowledge Base</h1>
            <p className="text-sm text-slate-500">
              Organize documents and chat with your information.
            </p>
          </div>
        </header>

        <section className="rounded-2xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-900">
          <h2 className="mb-4 font-semibold">Create a knowledge base</h2>

          <form onSubmit={handleCreate} className="space-y-3">
            <input
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="Knowledge base name"
              maxLength={150}
              className="w-full rounded-lg border border-slate-300 bg-white px-4 py-3 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950"
            />

            <textarea
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="Description (optional)"
              maxLength={500}
              rows={3}
              className="w-full rounded-lg border border-slate-300 bg-white px-4 py-3 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950"
            />

            <button
              type="submit"
              disabled={creating || !name.trim()}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-5 py-3 text-white hover:bg-blue-700 disabled:opacity-50"
            >
              {creating ? (
                <LoaderCircle className="animate-spin" size={18} />
              ) : (
                <Plus size={18} />
              )}
              Create knowledge base
            </button>
          </form>
        </section>

        {error && (
          <p
            role="alert"
            className="rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300"
          >
            {error}
          </p>
        )}

        <section>
          <h2 className="mb-4 text-lg font-semibold">Your collections</h2>

          {loading ? (
            <div className="flex justify-center p-10">
              <LoaderCircle className="animate-spin" />
            </div>
          ) : collections.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 p-10 text-center dark:border-slate-700">
              <FolderOpen className="mx-auto mb-3 text-slate-400" size={36} />
              <p className="font-medium">No knowledge bases yet</p>
              <p className="mt-1 text-sm text-slate-500">
                Create your first collection above.
              </p>
            </div>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {collections.map((collection) => (
                <article
                  key={collection.id}
                  className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm transition hover:-translate-y-1 hover:shadow-md dark:border-slate-800 dark:bg-slate-900"
                >
                  <div className="mb-4 flex items-start justify-between">
                    <div className="rounded-xl bg-blue-100 p-3 text-blue-700 dark:bg-blue-900 dark:text-blue-200">
                      <Database size={23} />
                    </div>

                    <button
                      type="button"
                      onClick={() => setPendingDelete(collection)}
                      aria-label={`Delete ${collection.name}`}
                      title="Delete knowledge base"
                      className="rounded-lg p-2 text-slate-500 hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-950"
                    >
                      <Trash2 size={18} />
                    </button>
                  </div>

                  <h3 className="font-semibold">{collection.name}</h3>

                  <p className="mt-2 min-h-10 text-sm text-slate-500">
                    {collection.description || "No description"}
                  </p>

                  <div className="mt-4 flex items-center justify-between text-sm text-slate-500">
                    <span className="flex items-center gap-2">
                      <FileText size={16} />
                      {collection.document_count} documents
                    </span>

                    <Link
                      to={`/knowledge-bases/${collection.id}`}
                      className="font-medium text-blue-600 hover:underline"
                    >
                      Open collection
                    </Link>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      </div>

      <ConfirmDialog
        open={Boolean(pendingDelete)}
        title="Delete knowledge base"
        message={`Delete "${pendingDelete?.name || "this collection"}"? Uploaded documents will be kept.`}
        confirmLabel="Delete"
        danger
        onConfirm={confirmDelete}
        onCancel={() => setPendingDelete(null)}
      />
    </main>
  );
}

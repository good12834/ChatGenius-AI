import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Brain, Trash2, Plus } from "lucide-react";
import ConfirmDialog from "../components/common/ConfirmDialog";
import LoadingSpinner from "../components/common/LoadingSpinner";
import {
  getMemories,
  saveMemory,
  deleteMemory,
} from "../services/memoryService";

export default function MemorySettings() {
  const [memories, setMemories] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [content, setContent] = useState("");
  const [category, setCategory] = useState("general");
  const [saving, setSaving] = useState(false);

  const [pendingDelete, setPendingDelete] = useState(null);

  useEffect(() => {
    let active = true;

    getMemories()
      .then((data) => {
        if (active) setMemories(data);
      })
      .catch((err) => {
        if (active) {
          setError(err.response?.data?.message || "Could not load memories");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (!content.trim() || saving) return;

    setSaving(true);
    setError("");

    try {
      const memory = await saveMemory({
        content: content.trim(),
        category: category.trim() || "general",
      });
      setMemories((previous) => [memory, ...previous]);
      setContent("");
      setCategory("general");
    } catch (err) {
      setError(err.response?.data?.message || "Could not save memory");
    } finally {
      setSaving(false);
    }
  };

  const confirmDelete = async () => {
    if (!pendingDelete) return;
    const memoryId = pendingDelete.id;
    setPendingDelete(null);

    try {
      await deleteMemory(memoryId);
      setMemories((previous) =>
        previous.filter((memory) => memory.id !== memoryId)
      );
    } catch (err) {
      setError(err.response?.data?.message || "Could not delete memory");
    }
  };

  return (
    <div className="min-h-screen bg-white text-slate-900 dark:bg-slate-950 dark:text-white">
      <header className="flex items-center gap-3 border-b border-slate-200 px-4 py-4 dark:border-slate-800">
        <Link
          to="/dashboard"
          className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
          title="Back to chat"
          aria-label="Back to chat"
        >
          <ArrowLeft size={19} />
        </Link>
        <h1 className="flex items-center gap-2 text-lg font-semibold">
          <Brain size={19} className="text-blue-500" />
          AI Memory
        </h1>
      </header>

      <main className="mx-auto w-full max-w-3xl px-4 py-6">
        <p className="mb-4 text-sm text-slate-500">
          Saved memories are added to the AI context in future chats, so it
          remembers your preferences and important facts. You can also save a
          message as a memory from the chat view.
        </p>

        {error && (
          <div
            role="alert"
            className="mb-4 rounded-lg bg-red-100 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-200"
          >
            {error}
          </div>
        )}

        <form
          onSubmit={handleSubmit}
          className="mb-6 rounded-2xl border border-slate-200 p-4 dark:border-slate-800"
        >
          <label
            htmlFor="memory-content"
            className="mb-1 block text-sm font-medium"
          >
            New memory
          </label>
          <textarea
            id="memory-content"
            value={content}
            onChange={(event) => setContent(event.target.value)}
            rows={3}
            maxLength={2000}
            placeholder="e.g. I prefer concise answers with code examples in Python."
            className="w-full resize-y rounded-xl border border-slate-300 bg-white p-3 text-sm outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-900"
          />

          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input
              value={category}
              onChange={(event) => setCategory(event.target.value)}
              maxLength={50}
              placeholder="category"
              className="w-40 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-900"
            />
            <button
              type="submit"
              disabled={!content.trim() || saving}
              className="flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-40"
            >
              <Plus size={15} />
              {saving ? "Saving..." : "Save memory"}
            </button>
          </div>
        </form>

        {loading ? (
          <LoadingSpinner label="Loading memories..." />
        ) : memories.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-300 p-10 text-center text-sm text-slate-500 dark:border-slate-700">
            No memories saved yet.
          </div>
        ) : (
          <ul className="space-y-2">
            {memories.map((memory) => (
              <li
                key={memory.id}
                className="flex items-start gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="min-w-0 flex-1">
                  <p className="whitespace-pre-wrap text-sm">
                    {memory.content}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    {memory.category} ·{" "}
                    {memory.created_at
                      ? new Date(memory.created_at).toLocaleDateString()
                      : ""}
                  </p>
                </div>

                <button
                  type="button"
                  onClick={() => setPendingDelete(memory)}
                  title="Delete memory"
                  aria-label="Delete memory"
                  className="rounded-lg p-1.5 text-slate-500 hover:bg-red-500/10 hover:text-red-500"
                >
                  <Trash2 size={15} />
                </button>
              </li>
            ))}
          </ul>
        )}
      </main>

      <ConfirmDialog
        open={Boolean(pendingDelete)}
        title="Delete memory"
        message="Delete this memory? The AI will no longer use it as context."
        confirmLabel="Delete"
        danger
        onConfirm={confirmDelete}
        onCancel={() => setPendingDelete(null)}
      />
    </div>
  );
}

import { useEffect, useState } from "react";
import { Plus, Brain } from "lucide-react";
import { toast } from "react-hot-toast";
import { getMemories, saveMemory } from "../../services/memoryService";
import MemoryCard from "./MemoryCard";

export default function MemoryPanel() {
  const [memories, setMemories] = useState([]);
  const [loading, setLoading] = useState(true);
  const [content, setContent] = useState("");
  const [category, setCategory] = useState("general");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let active = true;

    getMemories()
      .then((fetched) => {
        if (active) setMemories(fetched);
      })
      .catch((err) => {
        if (active)
          toast.error(
            err.response?.data?.message || "Could not load memories."
          );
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
    try {
      const memory = await saveMemory({
        content: content.trim(),
        category: category.trim() || "general",
      });
      toast.success("Memory saved.");
      setMemories((previous) => [memory, ...previous]);
      setContent("");
      setCategory("general");
    } catch (err) {
      toast.error(err.response?.data?.message || "Could not save memory.");
    } finally {
      setSaving(false);
    }
  };

  const handleUpdate = (updated) => {
    setMemories((previous) =>
      previous.map((memory) =>
        memory.id === updated.id ? updated : memory
      )
    );
  };

  const handleDelete = (id) => {
    setMemories((previous) => previous.filter((memory) => memory.id !== id));
  };

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center py-10 text-sm text-slate-500 dark:text-slate-400">
        Loading memories…
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <Brain size={19} className="text-blue-500" />
          Saved memories
        </h2>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Active memories are added to the AI context in future chats.
        </p>
      </div>

      <form
        onSubmit={handleSubmit}
        className="rounded-2xl border border-slate-200 p-4 dark:border-slate-700 dark:bg-slate-800/40"
      >
        <label
          htmlFor="panel-memory-content"
          className="mb-1 block text-sm font-medium"
        >
          New memory
        </label>
        <textarea
          id="panel-memory-content"
          value={content}
          onChange={(event) => setContent(event.target.value)}
          rows={3}
          maxLength={2000}
          placeholder="e.g. I prefer concise answers with code examples in Python."
          className="w-full mb-2 resize-y rounded-xl border border-slate-300 bg-white p-3 text-sm outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-900"
        />
        <div className="flex flex-wrap items-center gap-2">
          <input
            value={category}
            onChange={(event) => setCategory(event.target.value)}
            maxLength={50}
            placeholder="category"
            className="w-48 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-900"
          />
          <button
            type="submit"
            disabled={!content.trim() || saving}
            className="flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-40"
          >
            <Plus size={15} />
            {saving ? "Saving…" : "Save memory"}
          </button>
        </div>
      </form>

      {memories.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 p-10 text-center text-sm text-slate-500 dark:border-slate-700">
          No memories saved yet. Memories you save from chat appear here.
        </div>
      ) : (
        <ul className="space-y-2">
          {memories.map((memory) => (
            <li key={memory.id}>
              <MemoryCard
                memory={memory}
                onUpdate={handleUpdate}
                onDelete={handleDelete}
              />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

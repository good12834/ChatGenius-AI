import { useState } from "react";
import { Loader2, Check } from "lucide-react";
import { toast } from "react-hot-toast";
import { updateMemory } from "../../services/memoryService";

export default function MemoryEditor({ memory, onSave, onCancel }) {
  const [content, setContent] = useState(memory.content);
  const [category, setCategory] = useState(memory.category || "general");
  const [isActive, setIsActive] = useState(Boolean(memory.is_active));
  const [saving, setSaving] = useState(false);

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (!content.trim() || saving) return;

    setSaving(true);
    try {
      const updated = await updateMemory(memory.id, {
        content: content.trim(),
        category: (category.trim() || "general"),
        is_active: isActive,
      });
      toast.success("Memory updated.");
      onSave(updated);
    } catch (err) {
      toast.error(err.response?.data?.message || "Could not update memory.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form
      onSubmit={handleSubmit}
      className="rounded-2xl border border-slate-200 p-4 dark:border-slate-700 dark:bg-slate-800/60"
    >
      <label className="mb-1 block text-xs font-medium text-slate-500 dark:text-slate-400 uppercase tracking-wider">
        Content
      </label>
      <textarea
        value={content}
        onChange={(event) => setContent(event.target.value)}
        rows={3}
        maxLength={2000}
        className="w-full mb-2 rounded-xl border border-slate-300 bg-white p-2 text-sm outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-900"
      />
      <div className="grid grid-cols-3 gap-3">
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-500 dark:text-slate-400 uppercase tracking-wider">
            Category
          </label>
          <input
            value={category}
            onChange={(event) => setCategory(event.target.value)}
            maxLength={50}
            className="w-full rounded-xl border border-slate-300 bg-white px-2 py-2 text-sm outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-900"
          />
        </div>
        <div className="flex items-end">
          <label className="flex items-center gap-2 cursor-pointer text-sm text-slate-700 dark:text-slate-300 select-none">
            <input
              type="checkbox"
              checked={isActive}
              onChange={(event) => setIsActive(event.target.checked)}
              className="rounded bg-slate-900 border-slate-600 text-blue-600 focus:ring-0"
            />
            Active
          </label>
        </div>
      </div>
      <div className="mt-3 flex justify-end gap-2">
        <button
          type="button"
          onClick={onCancel}
          disabled={saving}
          className="px-3 py-1.5 rounded-lg text-sm text-slate-600 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800 disabled:opacity-50"
        >
          Cancel
        </button>
        <button
          type="submit"
          disabled={saving || !content.trim()}
          className="px-4 py-1.5 rounded-lg bg-blue-600 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 flex items-center gap-1.5"
        >
          {saving ? <Loader2 size={16} /> : <Check size={16} />}
          {saving ? "Saving..." : "Save"}
        </button>
      </div>
    </form>
  );
}

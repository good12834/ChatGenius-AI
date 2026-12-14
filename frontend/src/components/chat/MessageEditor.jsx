import { useState } from "react";
import { Check, X } from "lucide-react";

export default function MessageEditor({
  message,
  onSave,
  onCancel,
  saving = false,
}) {
  const [content, setContent] = useState(message.content);

  async function handleSubmit(event) {
    event.preventDefault();

    if (!content.trim() || saving) return;

    const success = await onSave(message.id, content.trim());

    if (success) {
      onCancel();
    }
  }

  return (
    <form onSubmit={handleSubmit} className="w-full space-y-3">
      <textarea
        value={content}
        onChange={(event) => setContent(event.target.value)}
        disabled={saving}
        rows={4}
        maxLength={20000}
        className="w-full resize-y rounded-xl border border-slate-300 bg-white p-3 text-sm text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
        autoFocus
      />

      <div className="flex flex-wrap items-center justify-end gap-2">
        <button
          type="button"
          onClick={onCancel}
          disabled={saving}
          className="flex items-center gap-2 rounded-lg border px-3 py-2 text-sm hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          <X size={16} />
          Cancel
        </button>

        <button
          type="submit"
          disabled={saving || !content.trim()}
          className="flex items-center gap-2 rounded-lg bg-blue-600 px-3 py-2 text-sm text-white hover:bg-blue-700 disabled:opacity-50"
        >
          <Check size={16} />
          {saving ? "Sending..." : "Save & Resend"}
        </button>
      </div>
    </form>
  );
}

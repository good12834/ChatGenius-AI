import { useState } from "react";
import { Trash2, Pencil, CheckCircle2, CircleOff } from "lucide-react";
import ConfirmDialog from "../common/ConfirmDialog";
import MemoryEditor from "./MemoryEditor";
import { updateMemory, deleteMemory } from "../../services/memoryService";
import { toast } from "react-hot-toast";

export default function MemoryCard({ memory, onUpdate, onDelete }) {
  const [editing, setEditing] = useState(false);
  const [pendingDelete, setPendingDelete] = useState(null);

  const handleToggleActive = async () => {
    try {
      const updated = await updateMemory(memory.id, {
        is_active: !memory.is_active,
      });
      toast.success(
        updated.is_active ? "Memory activated." : "Memory deactivated."
      );
      onUpdate(updated);
    } catch (err) {
      toast.error(err.response?.data?.message || "Could not update memory.");
    }
  };

  const confirmDelete = async () => {
    if (!pendingDelete) return;
    setPendingDelete(null);
    try {
      await deleteMemory(memory.id);
      toast.success("Memory deleted.");
      onDelete(memory.id);
    } catch (err) {
      toast.error(err.response?.data?.message || "Could not delete memory.");
    }
  };

  const formattedDate = memory.created_at
    ? new Date(memory.created_at).toLocaleDateString()
    : "";

  return (
    <div
      className={`group flex items-start gap-3 rounded-xl border p-3 transition-colors ${
        memory.is_active
          ? "border-slate-200 bg-slate-50 dark:border-slate-700 dark:bg-slate-800/50"
          : "border-slate-200/50 bg-white/50 dark:border-slate-800/30 dark:bg-slate-900/30 opacity-70"
      }`}
    >
      <div className="min-w-0 flex-1">
        {editing ? (
          <MemoryEditor
            memory={memory}
            onSave={(updated) => {
              setEditing(false);
              onUpdate(updated);
            }}
            onCancel={() => setEditing(false)}
          />
        ) : (
          <>
            <p className="whitespace-pre-wrap text-sm">{memory.content}</p>
            <p className="mt-1 flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
              <span
                className="rounded-md border border-slate-300 px-1.5 py-0.5 text-[10px] text-slate-600 dark:border-slate-700 dark:text-slate-300"
              >
                {memory.category || "general"}
              </span>
              {formattedDate && <span>· {formattedDate}</span>}
            </p>
          </>
        )}
      </div>

      <div className="flex items-center gap-1.5 ml-2 shrink-0">
        <button
          type="button"
          onClick={handleToggleActive}
          title={
            memory.is_active
              ? "Deactivate memory"
              : "Activate memory"
          }
          aria-label={
            memory.is_active ? "Deactivate memory" : "Activate memory"
          }
          className={`rounded-lg p-1.5 transition-colors ${
            memory.is_active
              ? "text-emerald-500 hover:bg-emerald-500/10"
              : "text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"
          }`}
        >
          {memory.is_active ? (
            <CheckCircle2 size={15} />
          ) : (
            <CircleOff size={15} />
          )}
        </button>

        <button
          type="button"
          onClick={() => setEditing(true)}
          title="Edit memory"
          aria-label="Edit memory"
          className="rounded-lg p-1.5 text-slate-500 hover:bg-blue-500/10 hover:text-blue-500"
        >
          <Pencil size={15} />
        </button>

        <button
          type="button"
          onClick={() => setPendingDelete(memory)}
          title="Delete memory"
          aria-label="Delete memory"
          className="rounded-lg p-1.5 text-slate-500 hover:bg-red-500/10 hover:text-red-500"
        >
          <Trash2 size={15} />
        </button>
      </div>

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

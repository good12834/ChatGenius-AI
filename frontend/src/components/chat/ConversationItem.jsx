import { useState } from "react";
import {
  MessageSquare,
  Pencil,
  Archive,
  ArchiveRestore,
  Trash2,
  Check,
  X,
} from "lucide-react";

export default function ConversationItem({
  conversation,
  active,
  isArchived = false,
  onSelect,
  onRename,
  onArchive,
  onRestore,
  onRequestDelete,
}) {
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(conversation.title);

  const startEditing = () => {
    setTitle(conversation.title);
    setEditing(true);
  };

  const saveTitle = () => {
    const cleanTitle = title.trim();

    if (cleanTitle && cleanTitle !== conversation.title) {
      onRename(conversation.id, cleanTitle);
    }

    setEditing(false);
  };

  return (
    <div
      className={`group flex items-center gap-2 rounded-xl p-2 ${
        active
          ? "bg-blue-100 text-slate-900 dark:bg-blue-950 dark:text-white"
          : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
      }`}
    >
      <MessageSquare size={16} className="shrink-0" />

      {editing ? (
        <input
          autoFocus
          value={title}
          maxLength={200}
          onChange={(event) => setTitle(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") saveTitle();
            if (event.key === "Escape") setEditing(false);
          }}
          className="min-w-0 flex-1 rounded bg-white px-2 py-1 text-sm text-slate-900 outline-none dark:bg-slate-700 dark:text-white"
        />
      ) : (
        <button
          type="button"
          onClick={() => onSelect(conversation.id)}
          className="min-w-0 flex-1 truncate text-left text-sm"
          title={conversation.title}
        >
          {conversation.title}
        </button>
      )}

      <div className="flex shrink-0 items-center opacity-100 sm:opacity-0 sm:group-hover:opacity-100">
        {editing ? (
          <>
            <button type="button" onClick={saveTitle} title="Save" className="p-1">
              <Check size={15} />
            </button>
            <button
              type="button"
              onClick={() => setEditing(false)}
              title="Cancel"
              className="p-1"
            >
              <X size={15} />
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              onClick={startEditing}
              title="Rename"
              className="p-1 hover:text-blue-500"
            >
              <Pencil size={14} />
            </button>

            {isArchived ? (
              <button
                type="button"
                onClick={() => onRestore(conversation.id)}
                title="Restore conversation"
                className="p-1 hover:text-blue-500"
              >
                <ArchiveRestore size={14} />
              </button>
            ) : (
              <button
                type="button"
                onClick={() => onArchive(conversation.id)}
                title="Archive"
                className="p-1 hover:text-blue-500"
              >
                <Archive size={14} />
              </button>
            )}

            <button
              type="button"
              onClick={() => onRequestDelete(conversation)}
              title="Delete"
              className="p-1 text-red-500 hover:text-red-400"
            >
              <Trash2 size={14} />
            </button>
          </>
        )}
      </div>
    </div>
  );
}

import { useState } from "react";
import { Copy, Check, RotateCcw, Pencil, BookmarkPlus, ExternalLink } from "lucide-react";
import AudioPlayer from "./AudioPlayer";

export default function MessageActions({
  message,
  isAssistant,
  isLastAssistant,
  canRegenerate,
  canEdit,
  isRegenerating = false,
  onCopy,
  onRegenerate,
  onStartEdit,
  onSaveMemory,
}) {
  const [copied, setCopied] = useState(false);
  const [savedMemory, setSavedMemory] = useState(false);

  const handleCopy = async () => {
    await onCopy();
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const handleSaveMemory = async () => {
    if (!onSaveMemory) return;
    await onSaveMemory(message.content);
    setSavedMemory(true);
    setTimeout(() => setSavedMemory(false), 2000);
  };

  if (message.isStreaming || !message.content) return null;

  return (
    <div className="mt-3 flex flex-wrap items-center gap-1.5">
      {isAssistant ? (
        <>
          <button
            type="button"
            onClick={handleCopy}
            className="flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            {copied ? <Check size={14} /> : <Copy size={14} />}
            {copied ? "Copied" : "Copy"}
          </button>

          <AudioPlayer text={message.content} />

          {isLastAssistant && canRegenerate && onRegenerate && (
            <button
              type="button"
              onClick={() => onRegenerate(message)}
              disabled={isRegenerating}
              title="Regenerate response"
              className="flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs text-slate-500 hover:bg-slate-100 disabled:opacity-50 dark:hover:bg-slate-800"
            >
              <RotateCcw
                size={14}
                className={isRegenerating ? "animate-spin" : ""}
              />
              {isRegenerating ? "Regenerating..." : "Regenerate"}
            </button>
          )}

        </>
      ) : (
        <>
          {canEdit && onStartEdit && (
            <button
              type="button"
              onClick={onStartEdit}
              className="flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs text-slate-500 opacity-0 transition hover:bg-slate-100 group-hover:opacity-100 dark:hover:bg-slate-800"
            >
              <Pencil size={13} />
              Edit
            </button>
          )}

          {onSaveMemory && (
            <button
              type="button"
              onClick={handleSaveMemory}
              title="Save as AI memory"
              className="flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs text-slate-500 opacity-0 transition hover:bg-slate-100 group-hover:opacity-100 dark:hover:bg-slate-800"
            >
              {savedMemory ? <Check size={13} /> : <BookmarkPlus size={13} />}
              {savedMemory ? "Saved" : "Remember"}
            </button>
          )}

        </>
      )}
    </div>
  );
}

import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Prism as SyntaxHighlighter } from "react-syntax-highlighter";
import { oneDark } from "react-syntax-highlighter/dist/esm/styles/prism";
import { Bot, User } from "lucide-react";
import MessageActions from "./MessageActions";

export default function ChatMessage({
  message,
  isLastAssistant = false,
  canRegenerate = false,
  canEdit = false,
  onRegenerate,
  onEditAndResend,
  onSaveMemory,
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(message.content);

  const isAssistant = message.role === "assistant";

  const copyMessage = async () => {
    try {
      await navigator.clipboard.writeText(message.content);
    } catch {
      console.error("Could not copy message");
    }
  };

  const startEdit = () => {
    setDraft(message.content);
    setEditing(true);
  };

  const cancelEdit = () => {
    setEditing(false);
    setDraft(message.content);
  };

  const saveEdit = async () => {
    const trimmed = draft.trim();
    if (!trimmed || trimmed === message.content) {
      cancelEdit();
      return;
    }

    setEditing(false);
    await onEditAndResend?.(message.id, trimmed);
  };

  return (
    <div className="group flex gap-3 py-5">
      <div
        className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full ${
          isAssistant
            ? "bg-blue-600 text-white"
            : "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-white"
        }`}
      >
        {isAssistant ? <Bot size={19} /> : <User size={19} />}
      </div>

      <div className="min-w-0 flex-1">
        <div className="mb-2 flex items-center gap-2 text-sm font-semibold">
          <span>{isAssistant ? "ChatGenius AI" : "You"}</span>
          {isAssistant && message.model_name && (
            <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-normal text-slate-500 dark:bg-slate-800 dark:text-slate-400">
              {message.model_name}
            </span>
          )}
        </div>

        {editing ? (
          <div>
            <textarea
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              rows={3}
              autoFocus
              className="w-full resize-y rounded-xl border border-slate-300 bg-white p-3 text-sm text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
            />
            <div className="mt-2 flex gap-2">
              <button
                type="button"
                onClick={saveEdit}
                disabled={!draft.trim()}
                className="rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-40"
              >
                Save & resend
              </button>
              <button
                type="button"
                onClick={cancelEdit}
                className="rounded-lg px-3 py-1.5 text-xs text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                Cancel
              </button>
            </div>
          </div>
        ) : (
          <div className="prose prose-sm dark:prose-invert max-w-none break-words">
            {isAssistant ? (
              <ReactMarkdown
                remarkPlugins={[remarkGfm]}
                components={{
                  code({ children, className, ...props }) {
                    const match = /language-(\w+)/.exec(className || "");

                    if (match) {
                      return (
                        <SyntaxHighlighter
                          language={match[1]}
                          style={oneDark}
                          PreTag="div"
                        >
                          {String(children).replace(/\n$/, "")}
                        </SyntaxHighlighter>
                      );
                    }

                    return (
                      <code className={className} {...props}>
                        {children}
                      </code>
                    );
                  },
                }}
              >
                {message.content || "Thinking..."}
              </ReactMarkdown>
            ) : (
              <p className="whitespace-pre-wrap">{message.content}</p>
            )}
          </div>
        )}

        {!editing && (
          <MessageActions
            message={message}
            isAssistant={isAssistant}
            isLastAssistant={isLastAssistant}
            canRegenerate={canRegenerate}
            canEdit={canEdit && typeof message.id === "number"}
            onCopy={copyMessage}
            onRegenerate={onRegenerate}
            onStartEdit={startEdit}
            onSaveMemory={isAssistant ? undefined : onSaveMemory}
          />
        )}
      </div>
    </div>
  );
}
